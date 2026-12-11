from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import BusinessProfile, BusinessReportedOutcome


@override_settings(SECURE_SSL_REDIRECT=False, SITE_URL="https://e-shelle.com")
class FirstResultsTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="results-provider")
        self.client.force_login(self.owner)
        self.client.post(reverse("business:onboarding"), {
            "name": "Cuisine d’essai", "module": "services", "country": "CM", "city": "Douala",
            "phone": "+237699000812", "whatsapp": "+237699000812", "plan": "free",
        })
        self.business = BusinessProfile.objects.get(owner=self.owner)
        self.results = reverse("business:first_results", args=[self.business.pk])

    def test_onboarding_waits_for_active_offer_and_does_not_restart_the_trial(self):
        self.assertTrue(self.business.free_visibility_pending)
        self.assertIsNone(self.business.free_visibility_expires_at)
        self.assertContains(self.client.get(self.results), "Publie ta première offre")
        self.assertEqual(self.client.get(self.business.get_absolute_url()).status_code, 404)
        item = self.business.catalog_items.create(title="Plat", is_active=False)
        self.business.refresh_from_db()
        self.assertTrue(self.business.free_visibility_pending)
        response = self.client.post(reverse("business:catalog_item_action", args=[self.business.pk, item.pk]),
                                    {"action": "toggle"})
        self.assertEqual(response.status_code, 302)
        self.business.refresh_from_db()
        expiry = self.business.free_visibility_expires_at
        self.assertFalse(self.business.free_visibility_pending)
        self.assertAlmostEqual((expiry - timezone.now()).total_seconds(), 14 * 86400, delta=8)
        self.assertContains(self.client.get(self.results), "14 jours gratuits restants")
        self.assertNotContains(self.client.get(self.results), "Publie ta première offre")
        self.assertEqual(self.client.get(self.business.get_absolute_url()).status_code, 200)
        self.business.catalog_items.create(title="Second plat")
        self.business.refresh_from_db()
        self.assertEqual(self.business.free_visibility_expires_at, expiry)
        BusinessProfile.objects.filter(pk=self.business.pk).update(free_visibility_expires_at=timezone.now() - timedelta(seconds=1))
        self.business.catalog_items.create(title="Troisième plat")
        self.assertEqual(self.client.get(self.business.get_absolute_url()).status_code, 404)

    def test_share_views_whatsapp_and_reported_results_are_distinct_and_private(self):
        item = self.business.catalog_items.create(title="Menu du midi", price_label="2500 XAF")
        qr = reverse("business:first_results_qr", args=[self.business.pk]) + f"?offer={item.pk}"
        self.assertEqual(self.client.get(qr).content[:8], b"\x89PNG\r\n\x1a\n")
        offer = reverse("whatsapp_commerce:catalogue_offer", args=[self.business.public_slug, item.pk])
        whatsapp = reverse("whatsapp_commerce:catalogue_offer_whatsapp", args=[self.business.public_slug, item.pk])
        self.client.get(offer, {"via": "wa"})
        self.client.get(whatsapp)
        self.client.logout()
        self.client.get(self.business.get_absolute_url(), {"via": "social"})
        response = self.client.get(offer, {"via": "qr"})
        self.assertContains(response, "&amp;via=qr")
        self.client.get(offer, {"via": "wa"}, HTTP_USER_AGENT="SomeCrawler")
        self.client.get(whatsapp, {"via": "qr"})
        self.client.force_login(self.owner)
        submission = str(uuid4())
        for _ in range(2):
            self.assertEqual(self.client.post(self.results, {"kind": "sale", "offer": item.pk, "submission": submission}).status_code, 302)
        self.client.post(self.results, {"kind": "enquiry", "offer": item.pk, "submission": str(uuid4())})
        response = self.client.get(self.results)
        self.assertEqual([response.context[key] for key in ("view_count", "offer_view_count", "click_count", "enquiry_count", "sale_count")],
                         [1, 1, 1, 1, 1])
        self.assertEqual(response.context["rows"][0][1:], (1, 1))
        self.assertEqual(dict((label, (views, clicks)) for label, views, clicks in response.context["channels"]), {
            "Lien réseaux sociaux": (1, 0), "QR code": (1, 1),
        })
        self.assertEqual(BusinessReportedOutcome.objects.count(), 2)
        outsider = get_user_model().objects.create_user(username="outside-results")
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(self.results).status_code, 404)
        self.assertEqual(self.client.get(qr).status_code, 404)

    def test_search_and_ai_referrals_carry_through_offer_clicks(self):
        item = self.business.catalog_items.create(title="Traiteur", price_label="2500 XAF")
        offer = reverse("whatsapp_commerce:catalogue_offer", args=[self.business.public_slug, item.pk])
        click = reverse("whatsapp_commerce:catalogue_offer_whatsapp", args=[self.business.public_slug, item.pk])
        self.client.logout()
        for referrer, channel in (
            ("https://www.google.com/search?q=traiteur", "search"),
            ("https://gemini.google.com/", "assistant"),
            ("https://chatgpt.com.example.org/", "unknown"),
        ):
            with self.subTest(referrer=referrer):
                self.assertContains(self.client.get(offer, HTTP_REFERER=referrer), f"&amp;via={channel}")
                self.assertEqual(self.client.get(click, {"via": channel}).status_code, 302)
        self.client.get(click, {"via": "search"}, HTTP_USER_AGENT="SomeCrawler")
        self.client.get(click, {"via": "assistant"}, HTTP_SEC_PURPOSE="prefetch")
        self.client.force_login(self.owner)
        response = self.client.get(self.results, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(response, "From discovery to WhatsApp")
        self.assertCountEqual(response.context["channels"], [
            ("Search engine", 1, 1), ("AI assistant", 1, 1), ("Unknown source", 1, 1),
        ])
