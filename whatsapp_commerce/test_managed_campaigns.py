from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from business.models import BusinessCatalogItem, BusinessProfile
from whatsapp_agent.models import Campagne

from .business_campaigns import _import_contacts
from .models import BusinessWhatsAppConnection, BusinessWhatsAppContact, ManagedCampaignRequest


@override_settings(LANGUAGES=[("fr", "Français"), ("en", "English")])
class ManagedCampaignTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user(username="owner")
        cls.other_owner = users.create_user(username="other")
        cls.staff = users.create_superuser(username="staff")
        cls.business = BusinessProfile.objects.create(owner=cls.owner, name="Maison Dakar")
        cls.other_business = BusinessProfile.objects.create(owner=cls.other_owner, name="Autre maison")
        cls.offer = BusinessCatalogItem.objects.create(business=cls.business, title="Offre Dakar")

    def setUp(self):
        self.client.force_login(self.owner)
        self.url = reverse("whatsapp_commerce:managed_campaigns", args=[self.business.pk])
        self.data = {
            "catalogue_item": self.offer.pk, "country": "CI", "language": "fr",
            "objective": "order", "daily_target": "2000", "submission_key": uuid4(), "brief": "Livraison Abidjan",
        }

    def contact(self, phone, *, business=None, country="CI", language="fr", opted_out=False, dated=True):
        return BusinessWhatsAppContact.objects.create(
            business=business or self.business, phone=phone, marketing_opt_in=True, consent_marketing=True,
            consented_at=timezone.now() if dated else None,
            opted_out_at=timezone.now() if opted_out else None,
            custom_fields={"campaign_country": country, "campaign_language": language},
        )

    def connect(self):
        return BusinessWhatsAppConnection.objects.create(
            business=self.business, waba_id="101", phone_number_id="102", phone_registered=True,
            webhook_subscribed=True, status=BusinessWhatsAppConnection.Status.ACTIVE,
            meta_messaging_limit="TIER_2K", last_meta_sync_at=timezone.now(),
        )

    @override_settings(WHATSAPP_COMMERCE_ENABLED=True, WHATSAPP_DRY_RUN=False)
    def test_refresh_approved_template_preview_and_confirm_launch_once(self):
        from django.core.cache import cache
        connection = self.connect()
        contact = self.contact("+14165550100")
        url = reverse("whatsapp_commerce:business_campaigns", args=[self.business.pk])
        item = {"name": "immigration97_tcf_decouverte_fr", "category": "MARKETING", "language": "fr",
                "status": "APPROVED", "components": [{"type": "BODY", "text": "Préparez le TCF"},
                {"type": "FOOTER", "text": "Répondez STOP"},
                {"type": "BUTTONS", "buttons": [{"type": "URL", "text": "Voir la séance"}]}]}
        key = f"wa-business-campaign-templates:v2:{connection.waba_id}"
        cache.delete(key)
        self.addCleanup(cache.delete, key)
        with (
            patch("whatsapp_commerce.business_campaigns.whatsapp_entitlements", return_value={"can_use_crm": True}),
            patch("whatsapp_commerce.campaigns.require_whatsapp_entitlement", return_value=True),
            patch.object(BusinessWhatsAppConnection, "get_access_token", return_value="test"),
            patch("whatsapp_commerce.campaigns._request_meta") as meta,
            patch("whatsapp_commerce.business_campaigns.lancer_campagne_task.delay") as enqueue,
        ):
            meta.side_effect = [{"data": []}, {"data": [], "paging": {"next": "ignored", "cursors": {"after": "page2"}}},
                                {"data": [item]}, {"data": [dict(item, status="PAUSED")]}, {"data": [item]}]
            self.assertContains(self.client.get(url), "Actualiser les modèles Meta")
            page = self.client.get(url, {"refresh_templates": "1"})
            self.assertEqual(meta.call_args.kwargs["params"]["after"], "page2")
            self.assertContains(page, 'value="immigration97_tcf_decouverte_fr|fr"')
            self.assertContains(page, 'selected>')
            self.assertContains(page, "Voir la séance")
            self.assertNotContains(page, "meta_params")
            create = reverse("whatsapp_commerce:business_campaign_create", args=[self.business.pk])
            self.client.post(create, {"nom": "TCF", "meta_template": item["name"] + "|fr",
                                      "contact_ids": [contact.pk], "consent_attestation": "on"})
            campaign = Campagne.objects.get(business=self.business)
            self.assertIn("Répondez STOP", campaign.template_meta_preview)
            launch = reverse("whatsapp_commerce:business_campaign_launch", args=[self.business.pk, campaign.pk])
            self.client.post(launch, {})
            enqueue.assert_not_called()
            self.client.post(launch, {"confirm_launch": "on"})  # Approval withdrawn since preparation.
            enqueue.assert_not_called()
            self.client.post(launch, {"confirm_launch": "on"})
            self.client.post(launch, {"confirm_launch": "on"})
            enqueue.assert_called_once_with(campaign.pk)
            self.assertTrue(all(call.args[0] == "GET" for call in meta.call_args_list))

    def test_preview_counts_only_dated_consents_for_this_market_and_business(self):
        self.contact("+14165550100")
        self.contact("+14165550101", language="en")
        self.contact("+14165550102", country="SN")
        self.contact("+14165550103", opted_out=True)
        self.contact("+14165550104", dated=False)
        self.contact("+14165550105", business=self.other_business)

        response = self.client.post(self.url, {**self.data, "intent": "preview"})
        self.assertContains(response, "Audience et capacité")
        self.assertEqual(response.context["estimate"]["audience"], 1)
        self.assertIsNone(response.context["estimate"]["batch_size"])
        self.connect()
        response = self.client.post(self.url, {**self.data, "intent": "preview"}, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(response, "Estimated maximum per batch")
        self.assertEqual(response.context["estimate"]["meta_limit"], 2000)
        self.assertEqual(response.context["estimate"]["batch_size"], 1)
        self.assertFalse(ManagedCampaignRequest.objects.exists())
        self.assertFalse(Campagne.objects.exists())

    def test_request_uses_own_catalogue_and_is_idempotent(self):
        foreign_offer = BusinessCatalogItem.objects.create(business=self.other_business, title="Offre privée")
        rejected = self.client.post(self.url, {**self.data, "intent": "submit", "catalogue_item": foreign_offer.pk})
        self.assertIn("catalogue_item", rejected.context["form"].errors)
        self.assertFalse(ManagedCampaignRequest.objects.exists())
        for _ in range(2):
            self.assertRedirects(self.client.post(self.url, {**self.data, "intent": "submit"}), self.url)
        brief = ManagedCampaignRequest.objects.get()
        self.assertEqual((brief.business, brief.submitted_by, brief.offer_name), (self.business, self.owner, "Offre Dakar"))
        self.assertFalse(Campagne.objects.exists())
        self.client.force_login(self.other_owner)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url, {**self.data, "intent": "submit"}).status_code, 404)

    def test_admin_can_attach_only_a_campaign_from_the_same_business(self):
        self.client.post(self.url, {**self.data, "intent": "submit"})
        brief = ManagedCampaignRequest.objects.get()
        campaign = Campagne.objects.create(business=self.business, nom="Ma campagne", message_template="Bonjour")
        foreign_campaign = Campagne.objects.create(business=self.other_business, nom="Campagne privée", message_template="Bonjour")
        url = reverse("admin:whatsapp_commerce_managedcampaignrequest_change", args=[brief.pk])
        self.client.force_login(self.staff)
        rejected = self.client.post(url, {"status": "review", "campaign": foreign_campaign.pk})
        self.assertIn("campaign", rejected.context["adminform"].form.errors)
        self.client.post(url, {"status": "review", "response": "Offre en préparation.", "campaign": campaign.pk})
        brief.refresh_from_db()
        self.assertEqual(brief.campaign, campaign)
        self.client.force_login(self.owner)
        response = self.client.get(self.url)
        self.assertContains(response, "Offre en préparation.")
        self.assertContains(
            response, reverse("whatsapp_commerce:business_campaign_detail", args=[self.business.pk, campaign.pk]),
        )

    def test_csv_records_declared_market_without_reviving_opted_out_contacts(self):
        blocked = self.contact("+14165550102", opted_out=True)
        csv = SimpleUploadedFile("contacts.csv", (
            "phone,name,country,language\n"
            "+14165550101,Ada,CI,fr\n"
            "+14165550102,Blocked,SN,en\n"
            "612345678,Local number,France,fr\n"
        ).encode())
        self.assertEqual(_import_contacts(self.business, self.owner, csv, "Consentement boutique"), (1, 1, 1))
        contact = BusinessWhatsAppContact.objects.get(phone="+14165550101")
        self.assertEqual(contact.custom_fields, {"campaign_country": "CI", "campaign_language": "fr"})
        blocked.refresh_from_db()
        self.assertEqual(blocked.custom_fields["campaign_country"], "CI")
        self.assertIsNotNone(blocked.opted_out_at)

    @override_settings(WHATSAPP_COMMERCE_ENABLED=True)
    def test_staff_can_prepare_one_bounded_batch_from_a_request(self):
        self.client.post(self.url, {**self.data, "intent": "submit", "daily_target": "1"})
        brief = ManagedCampaignRequest.objects.get()
        included = self.contact("+14165550100")
        self.contact("+14165550101")
        self.contact("+14165550102", country="SN")
        connection = self.connect()
        prepare_url = reverse("admin:whatsapp_commerce_managedcampaignrequest_prepare", args=[brief.pk])
        change_url = reverse("admin:whatsapp_commerce_managedcampaignrequest_change", args=[brief.pk])
        self.assertEqual(self.client.get(prepare_url).status_code, 302)
        self.client.force_login(self.staff)
        template = {
            "name": "promo", "key": "promo|fr", "language": "fr", "body": "Offre",
            "parameter_count": 0, "supported": True,
        }
        with (
            patch("whatsapp_commerce.admin.whatsapp_entitlements", return_value={"can_use_crm": True}),
            patch("whatsapp_commerce.admin.business_campaign_template_catalog", return_value=[template]),
            patch("whatsapp_agent.forms.validate_business_campaign_template", return_value=(connection, template)),
            patch("whatsapp_commerce.business_campaigns.lancer_campagne_task.delay") as launch,
        ):
            self.assertContains(self.client.get(prepare_url), "promo")
            for _ in range(2):
                self.assertRedirects(
                    self.client.post(prepare_url, {"meta_template": "promo|fr"}), change_url,
                )
            launch.assert_not_called()
        brief.refresh_from_db()
        self.assertEqual(brief.status, ManagedCampaignRequest.Status.REVIEW)
        self.assertEqual(Campagne.objects.count(), 1)
        self.assertEqual(list(brief.campaign.messages.values_list("business_contact_id", flat=True)), [included.pk])

    @override_settings(WHATSAPP_COMMERCE_ENABLED=True)
    def test_campaign_preparation_keeps_the_same_segment_and_template_language(self):
        connection = self.connect()
        included = self.contact("+14165550100")
        wrong_language = self.contact("+14165550101", language="en")
        self.contact("+14165550106")
        self.contact("+14165550102", country="SN")
        self.contact("+14165550103", opted_out=True)
        self.contact("+14165550104", dated=False)
        self.contact("+14165550105", business=self.other_business)
        url = reverse("whatsapp_commerce:business_campaign_create", args=[self.business.pk])
        data = {
            "nom": "Abidjan", "consent_attestation": "on", "meta_template": "promo|fr",
            "market_country": "CI", "market_language": "fr", "contact_ids": [included.pk],
        }
        with (
            patch("whatsapp_commerce.business_campaigns.whatsapp_entitlements", return_value={"can_use_crm": True}),
            patch("whatsapp_agent.forms.validate_business_campaign_template") as template,
            patch("whatsapp_commerce.business_campaigns.lancer_campagne_task.delay") as launch,
        ):
            template.return_value = (connection, {"name": "promo", "body": "Offre", "language": "en_US"})
            self.client.post(url, data)
            self.assertFalse(Campagne.objects.exists())
            template.return_value = (connection, {"name": "promo", "body": "Offre", "language": "fr"})
            self.client.post(url, {**data, "contact_ids": [included.pk, wrong_language.pk]})
            self.assertFalse(Campagne.objects.exists())
            self.client.post(url, data)
            launch.assert_not_called()
        campaign = Campagne.objects.get(business=self.business)
        self.assertEqual(list(campaign.messages.values_list("business_contact_id", flat=True)), [included.pk])

    @override_settings(WHATSAPP_COMMERCE_ENABLED=True)
    def test_campaign_contacts_are_visible_without_a_template_and_scoped_to_the_business(self):
        self.connect()
        consented = self.contact("+14165550100")
        inbound = BusinessWhatsAppContact.objects.create(
            business=self.business, phone="+14165550101", last_inbound_at=timezone.now(), consent_service=True,
        )
        stopped = self.contact("+14165550102", opted_out=True)
        stopped.last_inbound_at = timezone.now()
        stopped.save(update_fields=["last_inbound_at"])
        foreign = self.contact("+14165550103", business=self.other_business)
        url = reverse("whatsapp_commerce:business_campaigns", args=[self.business.pk])
        with (
            patch("whatsapp_commerce.business_campaigns.whatsapp_entitlements", return_value={"can_use_crm": True}),
            patch("whatsapp_commerce.business_campaigns.business_campaign_template_catalog", return_value=[]),
        ):
            response = self.client.get(url)
        self.assertContains(response, "Aucun modèle marketing approuvé")
        for contact in (inbound, stopped, consented):
            self.assertContains(response, contact.phone)
        self.assertNotContains(response, foreign.phone)
        self.assertContains(response, f'?contact={inbound.pk}#consent-source')
        self.assertContains(response, f'value="{consented.pk}" name="contact_ids"')
        self.assertNotContains(response, f'value="{inbound.pk}" name="contact_ids"')
        self.assertNotContains(response, f'value="{stopped.pk}" name="contact_ids"')
        self.assertContains(response, 'form="wa-campaign-form" disabled')
        rendered = response.content.decode()
        self.assertLess(rendered.index('id="wa-history-title"'), rendered.index('id="campaign-contacts"'))
        self.assertLess(rendered.index(inbound.phone), rendered.index(consented.phone))

    @override_settings(WHATSAPP_COMMERCE_ENABLED=True)
    def test_campaign_rejects_missing_or_ineligible_selection_without_preparing_a_partial_batch(self):
        connection = self.connect()
        allowed = self.contact("+14165550100")
        foreign = self.contact("+14165550101", business=self.other_business)
        stopped = self.contact("+14165550102", opted_out=True)
        inbound = BusinessWhatsAppContact.objects.create(
            business=self.business, phone="+14165550103", last_inbound_at=timezone.now(), consent_service=True,
        )
        url = reverse("whatsapp_commerce:business_campaign_create", args=[self.business.pk])
        data = {"nom": "Ma campagne", "consent_attestation": "on", "meta_template": "promo|fr"}
        with (
            patch("whatsapp_commerce.business_campaigns.whatsapp_entitlements", return_value={"can_use_crm": True}),
            patch("whatsapp_agent.forms.validate_business_campaign_template", return_value=(
                connection, {"name": "promo", "body": "Offre", "language": "fr"},
            )),
        ):
            for selected in ([], [allowed.pk, foreign.pk], [allowed.pk, stopped.pk], [allowed.pk, inbound.pk]):
                with self.subTest(selected=selected):
                    self.assertEqual(self.client.post(url, {**data, "contact_ids": selected}).status_code, 302)
                    self.assertFalse(Campagne.objects.exists())

    def test_campaign_list_filters_this_business_and_preserves_the_account_totals(self):
        for name, status, sent, delivered in (
            ("Offre de juin", Campagne.STATUT_TERMINEE, 10, 8),
            ("Offre de juillet", Campagne.STATUT_BROUILLON, 0, 0),
            ("Annonce", Campagne.STATUT_TERMINEE, 2, 1),
        ):
            Campagne.objects.create(
                business=self.business, nom=name, statut=status, total_envoyes=sent, total_livres=delivered,
            )
        Campagne.objects.create(
            business=self.other_business, nom="Offre privée", statut=Campagne.STATUT_TERMINEE, total_envoyes=100,
        )
        url = reverse("whatsapp_commerce:business_campaigns", args=[self.business.pk])
        response = self.client.get(url, {"q": "offre", "statut": Campagne.STATUT_TERMINEE})
        self.assertContains(response, "Offre de juin")
        self.assertNotContains(response, "Offre de juillet")
        self.assertNotContains(response, "Offre privée")
        self.assertEqual(response.context["campaign_stats"], {"count": 3, "sent": 12, "delivered": 9})
        self.assertEqual(response.context["delivery_rate"], 75.0)

    @override_settings(WHATSAPP_COMMERCE_ENABLED=True)
    def test_owner_can_save_a_draft_without_meta_and_prepare_that_same_campaign_later(self):
        url = reverse("whatsapp_commerce:business_campaigns", args=[self.business.pk])
        create = reverse("whatsapp_commerce:business_campaign_create", args=[self.business.pk])
        with (
            patch("whatsapp_commerce.business_campaigns.whatsapp_entitlements", return_value={"can_use_crm": True}),
            patch("whatsapp_commerce.business_campaigns.lancer_campagne_task.delay") as launch,
        ):
            response = self.client.post(create, {"intent": "save_draft", "nom": "Nouveautés", "description": "Juin"})
            self.assertRedirects(response, url)
            draft = Campagne.objects.get(business=self.business)
            self.assertEqual(draft.statut, Campagne.STATUT_BROUILLON)
            self.assertFalse(draft.messages.exists())
            self.assertContains(self.client.get(url, {"brouillon": draft.pk}), 'value="Nouveautés"')
            self.assertEqual(self.client.post(create, {
                "intent": "save_draft", "draft_id": draft.pk, "nom": "Nouveautés de juin",
            }).status_code, 302)
            draft.refresh_from_db()
            self.assertEqual(draft.nom, "Nouveautés de juin")

            other = Campagne.objects.create(business=self.other_business, nom="Privée")
            self.assertEqual(self.client.get(url, {"brouillon": other.pk}).status_code, 404)
            self.assertEqual(self.client.post(create, {
                "intent": "save_draft", "draft_id": other.pk, "nom": "Modifiée",
            }).status_code, 404)

            connection = self.connect()
            contact = self.contact("+14165550100")
            data = {
                "draft_id": draft.pk, "nom": draft.nom, "consent_attestation": "on",
                "meta_template": "promo|fr", "contact_ids": [contact.pk],
            }
            with patch("whatsapp_agent.forms.validate_business_campaign_template", return_value=(
                connection, {"name": "promo", "body": "Offre", "language": "fr"},
            )):
                response = self.client.post(create, data)
                detail_url = reverse("whatsapp_commerce:business_campaign_detail", args=[self.business.pk, draft.pk])
                self.assertRedirects(response, detail_url, fetch_redirect_response=False)
                self.assertEqual(self.client.post(create, data).status_code, 404)
            with patch("whatsapp_commerce.business_campaigns.business_campaign_template_catalog", return_value=[
                {"name": "promo", "language": "fr", "supported": True},
            ]):
                detail = self.client.get(detail_url)
            self.assertContains(detail, "Aperçu du modèle de message")
            self.assertContains(detail, "<p>Offre</p>", html=True)
            self.assertContains(detail, "Lancer la campagne")
            launch.assert_not_called()
        draft.refresh_from_db()
        self.assertEqual(draft.statut, Campagne.STATUT_VALIDEE)
        self.assertEqual(list(draft.messages.values_list("business_contact_id", flat=True)), [contact.pk])
        self.assertEqual(Campagne.objects.filter(business=self.business).count(), 1)
