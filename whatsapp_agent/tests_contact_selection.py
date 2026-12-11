from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from business.models import BusinessProfile

from .models import Campagne, ContactWhatsApp
from .public_opt_in import CONFIRMED_SOURCE
from .tests_templates import TEMPLATE


class CampaignContactSelectionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = get_user_model().objects.create_user(username="campaign-staff", is_staff=True)
        cls.website = ContactWhatsApp.objects.create(
            nom="Inscrit sur le site", numero="+237699000010", ville="Douala",
            consentement_source=CONFIRMED_SOURCE, consent_marketing=True,
        )
        cls.marketing = ContactWhatsApp.objects.create(
            nom="Marketing", numero="+237699000011", ville="Yaoundé", consent_marketing=True,
        )
        cls.service_only = ContactWhatsApp.objects.create(
            nom="Service uniquement", numero="+237699000012", ville="Douala",
            consentement_confirme=True, consent_service=True,
        )
        cls.unsubscribed = ContactWhatsApp.objects.create(
            nom="Contact désinscrit", numero="+237699000013", ville="Douala",
            consentement_source=CONFIRMED_SOURCE, consent_marketing=True, desinscrit=True,
        )

    def setUp(self):
        self.client.force_login(self.staff)
        self.contacts_url = reverse("whatsapp_agent:wa_contacts")
        self.campaign_url = reverse("whatsapp_agent:wa_contacts_campagne")

    def test_campaign_picker_lists_only_active_marketing_contacts(self):
        response = self.client.get(self.contacts_url)
        self.assertEqual(set(response.context["page_obj"]), {self.website, self.marketing})
        self.assertEqual(response.context["total_autorises"], 2)
        self.assertEqual(response.context["total_filtres"], 2)
        self.assertNotContains(response, self.service_only.numero)
        self.assertNotContains(response, self.unsubscribed.numero)

        directory = self.client.get(self.contacts_url, {"scope": "all"})
        self.assertContains(directory, self.service_only.numero)
        self.assertContains(directory, self.unsubscribed.numero)
        self.assertNotContains(directory, 'name="contacts"')

    def test_posted_contact_ids_are_checked_again(self):
        response = self.client.post(self.campaign_url, {
            "contacts": [self.website.pk, self.service_only.pk, self.unsubscribed.pk],
            "message_template": "Test de sélection",
        })
        campaign = Campagne.objects.get()
        self.assertRedirects(response, reverse("whatsapp_agent:wa_detail", args=[campaign.pk]), fetch_redirect_response=False)
        self.assertEqual(list(campaign.destinataires_contacts.all()), [self.website])
        self.assertEqual(list(campaign.messages.values_list("numero_whatsapp", flat=True)), [self.website.numero])

    def test_select_all_respects_filters_and_active_opt_ins(self):
        page = self.client.get(self.contacts_url, {"source": "website", "ville": "Douala"})
        self.assertEqual(list(page.context["page_obj"]), [self.website])
        self.assertEqual(page.context["website_subscriptions"], 1)

        self.client.post(self.campaign_url, {
            "select_all_filtered": "1", "filter_source": "website", "filter_ville": "Douala",
            "message_template": "Test de sélection",
        })
        campaign = Campagne.objects.get()
        self.assertEqual(list(campaign.destinataires_contacts.all()), [self.website])
        self.assertEqual(list(campaign.messages.values_list("numero_whatsapp", flat=True)), [self.website.numero])

    def test_bulk_selection_count_matches_eligible_contacts_across_pages(self):
        ContactWhatsApp.objects.bulk_create([
            ContactWhatsApp(numero=f"+237688001{index:03d}", consent_marketing=True)
            for index in range(50)
        ])
        response = self.client.get(self.contacts_url)
        self.assertContains(response, "Sélectionner les 52 contacts autorisés correspondant aux filtres")
        self.assertEqual(len(response.context["page_obj"]), 50)
        self.assertEqual(len(self.client.get(self.contacts_url, {"page": 2}).context["page_obj"]), 2)

    def test_selection_with_no_eligible_contact_does_not_create_campaign(self):
        response = self.client.post(self.campaign_url, {
            "contacts": [self.unsubscribed.pk], "message_template": "Test de sélection",
        })
        self.assertRedirects(response, self.contacts_url, fetch_redirect_response=False)
        self.assertFalse(Campagne.objects.exists())

    def test_official_campaign_search_is_staff_only_and_filters_opt_ins(self):
        url = reverse("whatsapp_agent:wa_api_official_campaign_contacts")
        self.assertEqual(self.client.get(url, {"source": "website"}).json()["contacts"], [
            {"id": self.website.pk, "nom": self.website.nom, "numero": self.website.numero},
        ])
        self.assertEqual(self.client.get(url, {"q": self.service_only.numero}).json()["total"], 0)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    @patch("whatsapp_agent.forms.validate_selection", return_value=TEMPLATE)
    def test_official_campaign_can_be_prepared_on_the_same_screen(self, catalog):
        url = reverse("whatsapp_agent:wa_creer")
        page = self.client.get(url)
        self.assertContains(page, self.website.numero)
        self.assertNotContains(page, self.unsubscribed.numero)

        response = self.client.post(url, {
            "nom": "Depuis l’écran de création", "action": "validate",
            "official_audience": "1", "official_contact_ids": [self.website.pk, self.unsubscribed.pk],
            "meta_template": "intro|fr", "meta_params": '["{{prenom}}"]',
        })

        campaign = Campagne.objects.get()
        self.assertRedirects(response, reverse("whatsapp_agent:wa_detail", args=[campaign.pk]), fetch_redirect_response=False)
        self.assertEqual(campaign.statut, Campagne.STATUT_VALIDEE)
        self.assertEqual(campaign.template_meta_name, "intro")
        self.assertEqual(list(campaign.messages.values_list("numero_whatsapp", flat=True)), [self.website.numero])
        catalog.assert_called_once()

    def test_inline_validation_requires_a_contact_and_approved_template(self):
        response = self.client.post(reverse("whatsapp_agent:wa_creer"), {
            "nom": "Sans destinataire", "action": "validate", "message_template": "Bonjour",
            "official_audience": "1", "official_contact_ids": [self.unsubscribed.pk],
        })
        self.assertContains(response, "Sélectionne au moins un contact")
        self.assertContains(response, "Choisis un modèle Meta approuvé")
        self.assertFalse(Campagne.objects.exists())

    @patch("whatsapp_commerce.business_campaigns.whatsapp_entitlements", return_value={"plan": "business", "can_use_crm": True})
    def test_disconnected_provider_sees_connection_as_the_primary_action(self, entitlement):
        provider = get_user_model().objects.create_user(username="agency-owner")
        business = BusinessProfile.objects.create(owner=provider, name="Agence test", module="immobilier")
        self.client.force_login(provider)

        page = self.client.get(reverse("whatsapp_commerce:campaigns_home"))

        self.assertContains(page, reverse("whatsapp_commerce:business_connect", args=[business.pk]))
        self.assertContains(page, "Connecter WhatsApp")
        self.assertContains(page, reverse("whatsapp_commerce:managed_campaigns", args=[business.pk]))
