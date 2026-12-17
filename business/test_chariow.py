from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .chariow import issue, redeem, reconcile
from .models import BusinessProfile, ProviderPlan, ChariowLicense, validate_chariow_link
from .services import provider_subscription_payments


class LicenseTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.admin = users.create_superuser(username="issuer")
        self.owner = users.create_user(username="provider")
        self.shop = BusinessProfile.objects.create(owner=self.owner, name="Demo", city="Douala")
        self.plan = ProviderPlan.objects.create(code="demo", name="Business Demo", plan_level="business",
            monthly_price_xaf=15000, duration_days=30, included_ai_credits=20)
        self.url = reverse("business:chariow")
        self.generate = reverse("admin:chariow_generate")
        self.client.force_login(self.owner)

    def test_stock_permissions_and_delivery(self):
        self.assertNotEqual(self.client.get(self.generate).status_code, 200)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(self.generate), "Stock de clés")
        response = self.client.post(self.generate, {"plan": self.plan.pk, "quantity": 3, "confirm": "on"})
        self.assertEqual(response.status_code, 200)
        keys = response.content.decode().splitlines()
        self.assertEqual(len(set(keys)), 3)
        self.assertEqual(ChariowLicense.objects.count(), 3)
        self.assertIn("no-store", response["Cache-Control"])
        listing = self.client.get(reverse("admin:business_chariowlicense_changelist"))
        self.assertContains(listing, "Générer un lot")
        self.assertNotContains(listing, keys[0])

    def test_owner_once_and_reconcile(self):
        _, keys = issue(self.admin, self.plan.pk, 2)
        data = dict(code=keys[0], confirm="yes", business=self.shop.pk)
        self.assertNotContains(self.client.get(self.url), "Acheter sur Chariow")
        self.plan.chariow_url = "https://demo.mychariow.com/p/demo"
        self.plan.save()
        self.assertContains(self.client.get(self.url), self.plan.chariow_url)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(self.url, data).status_code, 404)
        self.client.force_login(self.owner)
        self.assertRedirects(self.client.post(self.url, data), reverse("whatsapp_commerce:workspace", args=[self.shop.pk]), fetch_redirect_response=False)
        self.assertContains(self.client.post(self.url, data), "déjà utilisé")
        self.shop.refresh_from_db()
        expiry = self.shop.subscription_expires_at
        self.assertGreater(expiry, timezone.now() + timedelta(days=29))
        self.assertEqual(self.shop.ai_credits, 20)
        row = ChariowLicense.objects.get(business=self.shop)
        self.assertFalse(provider_subscription_payments(self.shop).exists())
        receipt = reverse("business:chariow_receipt", args=[row.pk])
        self.assertEqual(self.client.get(receipt).status_code, 404)
        with self.assertRaises(ValueError):
            reconcile(self.admin, row.pk, "sale-01", 1)
        reconcile(self.admin, row.pk, "sale-01", 15000)
        with self.assertRaises(ValueError):
            reconcile(self.admin, row.pk, "sale-01", 15000)
        self.assertEqual(provider_subscription_payments(self.shop).count(), 1)
        self.assertContains(self.client.get(receipt), "SALE-01")
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(receipt).status_code, 404)
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.subscription_expires_at, expiry)
        redeem(self.owner, self.shop.pk, keys[1])
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.subscription_expires_at, expiry + timedelta(days=30))
        self.assertEqual(self.shop.ai_credits, 40)

    def test_guided_setup_and_activation(self):
        self.shop.delete()
        data = dict(name="Nouvelle fiche", module="services", country="Cameroun", city="Douala",
                    phone="+237699000005", whatsapp="+237699000005", setup="chariow")
        response = self.client.post(reverse("business:onboarding"), data)
        shop = BusinessProfile.objects.get(owner=self.owner)
        self.assertRedirects(response, self.url + "?business=" + str(shop.pk))
        shop.delete()
        response = self.client.post(reverse("business:onboarding"), {**data, "setup": "guided"})
        shop = BusinessProfile.objects.get(owner=self.owner)
        self.assertRedirects(response, reverse("whatsapp_commerce:workspace", args=[shop.pk]))

    def test_revocation_and_domain(self):
        _, keys = issue(self.admin, self.plan.pk, 1)
        ChariowLicense.objects.update(revoked=True)
        with self.assertRaises(ValueError):
            redeem(self.owner, self.shop.pk, keys[0])
        for bad in ("http://demo.chariow.com", "https://mychariow.com.example.org", "https://shop.example.org"):
            with self.assertRaises(ValidationError):
                validate_chariow_link(bad)
