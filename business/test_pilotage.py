from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from e_shelle_ai.models import AIQuota
from e_shelle_ai.services.quota_service import QuotaService
from whatsapp_commerce.models import BusinessWhatsAppContact

from .models import BusinessLeadEvent, BusinessProfile


class BusinessPilotageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user(username="pilot-owner")
        other = users.create_user(username="pilot-other")
        cls.business = BusinessProfile.objects.create(
            owner=cls.owner, name="Restaurant du marché", phone="+237699111120",
        )
        cls.foreign = BusinessProfile.objects.create(
            owner=other, name="Fiche privée", phone="+237699111121",
        )

    def setUp(self):
        self.url = reverse("business:pilotage", args=[self.business.pk])

    def test_login_and_owner_are_required_for_both_methods(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.client.force_login(self.owner)
        foreign_url = reverse("business:pilotage", args=[self.foreign.pk])
        self.assertEqual(self.client.get(foreign_url).status_code, 404)
        self.assertEqual(self.client.post(foreign_url, {"agent": "croissance"}).status_code, 404)

    def test_stale_quota_read_does_not_erase_current_month_reservation(self):
        stale = AIQuota.objects.create(user=self.owner, reset_date=timezone.localdate())
        quota = QuotaService()
        reservation = quota.reserve_message(self.owner)
        self.assertIsNotNone(reservation)
        stale.check_and_reset_if_needed()
        self.assertEqual(stale.messages_used, 1)
        quota.release_message(reservation)
        self.assertEqual(AIQuota.objects.get(pk=stale.pk).messages_used, 0)

    @patch("business.pilotage.OpenAI")
    def test_preview_uses_selected_profile_and_never_calls_the_ai(self, service):
        self.client.force_login(self.owner)
        self.business.catalog_items.create(title="Menu du vendredi", stock_quantity=2)
        self.business.catalog_items.create(title="Ancien article", stock_quantity=0, is_active=False)
        self.foreign.catalog_items.create(title="Produit concurrent", stock_quantity=0)
        view = BusinessLeadEvent.objects.create(business=self.business, event_type="view")
        BusinessLeadEvent.objects.create(business=self.business, event_type="whatsapp")
        BusinessLeadEvent.objects.create(business=self.foreign, event_type="view")
        BusinessLeadEvent.objects.filter(pk=view.pk).update(created_at=timezone.now() - timedelta(days=8))

        response = self.client.get(self.url)
        self.assertEqual(response.context["priority"]["key"], "operations")
        self.assertEqual(response.context["selected"]["metrics"], (
            ("Commandes payées à préparer", None), ("Offres en rupture", 0), ("Offres avec 1 à 3 unités", 1),
        ))
        self.assertContains(response, "Menu du vendredi")
        self.assertNotContains(response, "Ancien article")
        self.assertNotContains(response, "Produit concurrent")
        english = self.client.get(self.url, {"agent": "croissance"}, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(english, "Business command centre")
        self.assertEqual(english.context["selected"]["metrics"], (
            ("Active catalogue listings", 1), ("Listing views over 7 days", 0), ("Contact actions over 7 days", 1),
        ))
        service.assert_not_called()

    def test_due_customer_cases_exclude_closed_opted_out_and_future_followups(self):
        self.business.plan = BusinessProfile.Plan.BUSINESS
        self.business.subscription_expires_at = timezone.now() + timedelta(days=30)
        self.business.save(update_fields=["plan", "subscription_expires_at"])
        today = timezone.localdate()
        for index, fields in enumerate((
            {}, {"opted_out_at": timezone.now()}, {"pipeline_status": "won"},
            {"next_follow_up_at": today + timedelta(days=1)},
        )):
            BusinessWhatsAppContact.objects.create(business=self.business, phone=f"+2376991000{index}0", **{
                "next_follow_up_at": today, **fields,
            })
        self.client.force_login(self.owner)
        response = self.client.get(self.url)
        self.assertContains(response, reverse("whatsapp_commerce:follow_up_list", args=[self.business.pk]))
        self.assertEqual(response.context["priority"]["key"], "relances")
        self.assertEqual(response.context["selected"]["metrics"][2], ("Relances CRM à échéance", 1))

    @override_settings(OPENAI_API_KEY="local-test-key")
    @patch("business.pilotage.OpenAI")
    def test_refinement_uses_visible_business_data_and_only_charges_success(self, service):
        self.client.force_login(self.owner)
        self.business.catalog_items.create(title="Menu de saison", stock_quantity=10)
        self.foreign.catalog_items.create(title="Catalogue privé", stock_quantity=10)
        self.business.whatsapp_contacts.create(phone="+237699555552", display_name="Contact privé")
        generate = service.return_value.responses.create
        generate.side_effect = [
            SimpleNamespace(status="failed", output_text=""),
            SimpleNamespace(status="completed", output_text="Préparer une publication sur le menu de saison."),
        ]
        form = {"agent": "croissance", "goal": "Trouver des clients pour vendredi"}

        failed = self.client.post(self.url, form)
        self.assertContains(failed, "temporairement indisponible")
        self.assertEqual(AIQuota.objects.get(user=self.owner).messages_used, 0)

        response = self.client.post(self.url, form)
        self.assertContains(response, "Préparer une publication sur le menu de saison.")
        self.assertEqual(AIQuota.objects.get(user=self.owner).messages_used, 1)
        provider_input = generate.call_args.kwargs["input"]
        self.assertFalse(generate.call_args.kwargs["store"])
        self.assertIn("Menu de saison", provider_input)
        self.assertIn(form["goal"], provider_input)
        self.assertNotIn("Catalogue privé", provider_input)
        self.assertNotIn("Contact privé", provider_input)
        self.assertNotIn("+237699555552", provider_input)
        self.assertEqual(self.client.post(self.url, {"agent": "inconnu"}).status_code, 400)
        quota = AIQuota.objects.get(user=self.owner)
        AIQuota.objects.filter(pk=quota.pk).update(messages_used=quota.messages_limit)
        self.assertContains(self.client.post(self.url, form), "quota de messages IA est épuisé")
        self.assertEqual(generate.call_count, 2)
