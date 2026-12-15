from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from boutique.models import Commande
from whatsapp_commerce.models import (
    BusinessWhatsAppConnection,
    BusinessWhatsAppContact,
    BusinessWhatsAppMessage,
    BusinessWhatsAppReplyJob,
    WhatsAppDraftOrder,
)

from .models import BusinessProfile


@override_settings(WHATSAPP_COMMERCE_AI_ENABLED=True)
class ProviderPortfolioTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="portfolio-owner")
        self.other = get_user_model().objects.create_user(username="portfolio-outsider")
        self.client.force_login(self.owner)
        self.url = reverse("dashboard:index", query={"espace": "prestataire", "vue": "fiches"})

    def case(self, owner, name, phone_id, *, follow_up_closed_at=None, trial=False, opted_out=False):
        profile = BusinessProfile.objects.create(
            owner=owner, name=name, city="Douala", module=BusinessProfile.Module.SERVICES,
            plan=BusinessProfile.Plan.BUSINESS, is_trial=trial,
            activation_status=BusinessProfile.ActivationStatus.ACTIVE,
            subscription_expires_at=timezone.now() + timedelta(days=7),
        )
        connection = BusinessWhatsAppConnection.objects.create(
            business=profile, waba_id=f"account-{phone_id}", phone_number_id=phone_id,
            status=BusinessWhatsAppConnection.Status.ACTIVE, agent_enabled=True,
        )
        contact = BusinessWhatsAppContact.objects.create(
            business=profile, phone="+237699010199", opted_out_at=timezone.now() if opted_out else None,
        )
        message = BusinessWhatsAppMessage.objects.create(
            contact=contact, wa_message_id=f"wamid-{phone_id}", direction="inbound", body="Texte privé du client",
        )
        BusinessWhatsAppReplyJob.objects.create(
            connection=connection, message=message, phone_number_id=phone_id,
            status=BusinessWhatsAppReplyJob.Status.REVIEW, follow_up_closed_at=follow_up_closed_at,
        )
        return profile

    def test_priorities_share_only_owner_totals_and_link_to_the_right_business(self):
        priority = self.case(self.owner, "Atelier Central", "1001")
        self.case(self.owner, "Dossier fermé", "1002", follow_up_closed_at=timezone.now())
        self.case(self.owner, "Fiche en essai", "1003", trial=True)
        self.case(self.owner, "Contact désinscrit", "1004", opted_out=True)
        self.case(self.other, "Entreprise extérieure", "1005")
        url = self.url + "&suivi=priorites"
        response = self.client.get(url)
        self.assertEqual([profile.pk for profile in response.context["page"]], [priority.pk])
        self.assertContains(response, "1 conversation à reprendre")
        self.assertContains(response, reverse("whatsapp_commerce:follow_up_list", args=[priority.pk]) + "?type=conversations")
        self.assertContains(response, "Brief pour Muse, Dot ou mon équipe")
        for private_value in ("Entreprise extérieure", "Texte privé du client", "+237699010199"):
            self.assertNotContains(response, private_value)

    def test_search_by_city_or_business_name_keeps_owner_scope(self):
        local = self.case(self.owner, "Atelier Central", "2001")
        self.case(self.other, "Atelier extérieur", "2002")
        BusinessProfile.objects.create(owner=self.owner, name="Boulangerie", city="Yaoundé", module="boutique")
        for query in ("central", "Douala"):
            with self.subTest(query=query):
                response = self.client.get(self.url + "&q=" + query)
                self.assertEqual([profile.pk for profile in response.context["page"]], [local.pk])
                self.assertContains(response, 'name="q"')
        self.assertContains(self.client.get(self.url + "&q=inconnu"), "Aucune activité ne correspond")

    def test_booking_and_payment_counts_follow_the_existing_queues(self):
        profile = self.case(self.owner, "Studio", "3001")
        case = BusinessWhatsAppReplyJob.objects.get(connection__business=profile)
        case.booking_help = BusinessWhatsAppReplyJob.BookingHelp.NO_AGENDA
        case.save(update_fields=["booking_help"])
        item = profile.catalog_items.create(title="Séance")
        draft = WhatsAppDraftOrder.objects.create(
            business=profile, connection=case.connection, contact=case.message.contact,
            catalog_item=item, status=WhatsAppDraftOrder.Status.CONFIRMED,
            unit_price=5000, total_price=5000,
        )
        order = Commande.objects.create(whatsapp_draft_order=draft, montant_total=5000)
        response = self.client.get(self.url + "&suivi=priorites")
        row = list(response.context["page"])[0]
        self.assertEqual((row.conversation_count, row.booking_count, row.payment_count), (0, 1, 1))
        case.follow_up_closed_at = timezone.now()
        case.save(update_fields=["follow_up_closed_at"])
        order.statut = "annulee"
        order.save(update_fields=["statut"])
        self.assertEqual(list(self.client.get(self.url + "&suivi=priorites").context["page"]), [])
