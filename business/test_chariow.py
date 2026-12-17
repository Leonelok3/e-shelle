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

    def test_verified_purchase_and_replay(self):
        from unittest.mock import patch, Mock
        self.plan.chariow_product_id = "prd_demo"
        self.plan.save()
        _, keys = issue(self.admin, self.plan.pk, 2)
        common = {"product":{"id":"prd_demo"}, "customer":{"id":"cus_demo"}}
        sale = {**common, "id":"sal_demo", "status":"completed", "is_access_revoked":False,
                "completed_at":"2026-12-17T10:10:00Z", "amount":{"currency":"XAF","value":15000}}
        license_data = {**common, "status":"pending_activation", "is_expired":False,
                        "revoked_at":None, "can_activate":True, "license":{"key":keys[0]}}

        def response(data):
            result = Mock(status_code=200)
            result.json.return_value = {"data":data}
            return result

        with self.settings(CHARIOW_API_KEY="mock-only"), patch("business.chariow_api.requests.get") as get:
            for change in ({"status":"pending"}, {"status":"failed"}, {"is_access_revoked":True},
                           {"customer":{"id":"cus_other"}}, {"product":{"id":"prd_other"}},
                           {"amount":{"currency":"USD","value":15000}}, {"amount":{"currency":"XAF","value":500}}):
                get.side_effect = [response({**sale, **change}), response(license_data)]
                with self.assertRaises(ValueError):
                    redeem(self.owner, self.shop.pk, keys[0], "sal_demo")
            self.assertFalse(provider_subscription_payments(self.shop).exists())
            self.plan.code = "business"
            self.plan.chariow_url = "https://mmdquqew.mychariow.shop/prd_q72swkhl"
            self.plan.chariow_product_id = "prd_q72swkhl"
            self.plan.save()
            common["product"]["id"] = self.plan.chariow_product_id
            sale["amount"]["value"] = 14999
            get.side_effect = [response(sale), response(license_data)]
            result = self.client.post(self.url, {"code":keys[0], "business":self.shop.pk, "confirm":"yes", "sale":"sal_demo"})
            self.assertEqual(result.status_code, 302)
            self.shop.refresh_from_db()
            expiry = self.shop.subscription_expires_at
            self.assertEqual(provider_subscription_payments(self.shop).count(), 1)
            get.side_effect = [response(sale), response({**license_data,"license":{"key":keys[1]}})]
            with self.assertRaises(ValueError):
                redeem(self.owner, self.shop.pk, keys[1], "sal_demo")
            self.shop.refresh_from_db()
            self.assertEqual(self.shop.subscription_expires_at, expiry)
            self.assertEqual(ChariowLicense.objects.filter(redeemed_at=None).count(), 1)

    def test_business_store_price(self):
        url = "https://mmdquqew.mychariow.shop/prd_q72swkhl"
        validate_chariow_link(url)
        with self.assertRaises(ValidationError):
            validate_chariow_link("https://mychariow.shop.example.org/prd_q72swkhl")
        _, keys = issue(self.admin, self.plan.pk, 1)
        row = redeem(self.owner, self.shop.pk, keys[0])
        with self.assertRaises(ValueError):
            reconcile(self.admin, row.pk, "sale-store", 14999)
        self.plan.code = "business"
        self.plan.chariow_url = url
        self.plan.save()
        for amount in (14998, 15001):
            with self.assertRaises(ValueError):
                reconcile(self.admin, row.pk, "sale-store", amount)
        reconcile(self.admin, row.pk, "sale-store", 14999)
        row.refresh_from_db()
        self.assertEqual(row.price, 14999)
        tx = provider_subscription_payments(self.shop).get()
        self.assertEqual(tx.amount, 14999)
        self.assertEqual(tx.metadata["commission_base"], "14999")
        self.assertEqual(tx.metadata["provider_manual_payment"]["quoted_xaf"], 15000)

    def test_revocation_and_domain(self):
        _, keys = issue(self.admin, self.plan.pk, 1)
        ChariowLicense.objects.update(revoked=True)
        with self.assertRaises(ValueError):
            redeem(self.owner, self.shop.pk, keys[0])
        for bad in ("http://demo.chariow.com", "https://mychariow.com.example.org", "https://shop.example.org"):
            with self.assertRaises(ValidationError):
                validate_chariow_link(bad)
