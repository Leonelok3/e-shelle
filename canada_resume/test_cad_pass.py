import hashlib
import hmac
import json
import time
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import AppPlan, AppSubscription
from payments.models import Transaction
from .cad_pass import PASS
from .models import ImmigrationJourney


@override_settings(
    IMMIGRATION97_STRIPE_SECRET_KEY="sk_test_fake", IMMIGRATION97_STRIPE_WEBHOOK_SECRET="whsec_fake",
    IMMIGRATION97_INTRO_UNTIL="2099-12-31", ALLOWED_HOSTS=["e-shelle.com"],
)
class CanadaPassTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="cad-client")
        self.client.force_login(self.user)
        self.host = {"secure": True, "HTTP_HOST": "e-shelle.com"}
        self.webhook = reverse("canada_journey:cad_pass_webhook")
        self.checkout = reverse("canada_journey:cad_pass_checkout")
        self.pricing = reverse("canada_journey:cad_pass")

    def event(self, session, sign=True):
        body = json.dumps({"type": "checkout.session.completed", "object": "event", "data": {"object": session}})
        stamp = str(int(time.time()))
        signature = hmac.new(b"whsec_fake", f"{stamp}.{body}".encode(), hashlib.sha256).hexdigest() if sign else "invalid"
        return self.client.post(self.webhook, body, content_type="application/json",
                                HTTP_STRIPE_SIGNATURE=f"t={stamp},v1={signature}", **self.host)

    def test_real_cad_quote_signed_confirmation_and_no_second_discount(self):
        with patch("stripe.checkout.Session.create", return_value=SimpleNamespace(
            id="cs_test_demo", url="https://checkout.stripe.com/c/pay/cs_test_demo",
        )) as create:
            response = self.client.post(self.checkout, {"objectif": "tef"}, **self.host)
        self.assertEqual(response.status_code, 302)
        order = Transaction.objects.get()
        params = create.call_args.kwargs
        self.assertEqual(params["mode"], "payment")
        self.assertEqual(params["line_items"][0]["price_data"]["currency"], "cad")
        self.assertEqual(params["line_items"][0]["price_data"]["unit_amount"], 999)
        self.assertEqual(params["adaptive_pricing"], {"enabled": False})
        self.assertEqual(order.montant, Decimal("9.99"))
        self.assertFalse(AppSubscription.objects.exists())
        session = {"id": "cs_test_demo", "mode": "payment", "currency": "cad", "status": "complete",
                   "payment_status": "paid", "amount_total": 999, "client_reference_id": order.reference,
                   "metadata": {"product": PASS, "reference": order.reference}}
        self.assertEqual(self.event(session, sign=False).status_code, 400)
        self.assertEqual(self.event({**session, "amount_total": 1}).status_code, 400)
        self.assertFalse(AppSubscription.objects.exists())
        self.assertEqual(self.event(session).status_code, 200)
        self.assertEqual(self.event(session).status_code, 200)
        sub = AppSubscription.objects.get(user=self.user)
        self.assertEqual(sub.plan.app_key, "prep")
        self.assertFalse(sub.auto_renew)
        self.assertEqual(AppSubscription.get_active_for_user(self.user, "prep"), sub)
        ImmigrationJourney.objects.create(user=self.user)
        dashboard = self.client.get(reverse("canada_journey:dashboard"), **self.host)
        self.assertContains(dashboard, "Accès payant actif")
        self.assertContains(dashboard, self.pricing)
        self.assertEqual(self.client.get(self.pricing, **self.host).context["price"], Decimal("14.99"))
        self.assertContains(self.client.get(self.pricing, **self.host), "Ouvrir ma préparation TEF")
        self.assertNotContains(self.client.get(reverse("canada_landing"), **self.host), 'data-pass-action="hero"')

    def test_guest_can_try_before_signup_and_choose_a_goal(self):
        self.client.logout()
        home = self.client.get(reverse("canada_landing"), **self.host)
        self.assertContains(home, "Essayer sans compte")
        self.assertContains(home, "9 h 45")
        for goal in ("tcf", "tef", "emploi"):
            pricing = self.client.get(self.pricing, {"objectif": goal}, **self.host)
            self.assertContains(pricing, f"?next={self.pricing}%3Fobjectif%3D{goal}")
            self.assertEqual(pricing.context["price"], Decimal("9.99"))
        invalid = self.client.get(self.pricing, {"objectif": "unknown"}, **self.host)
        self.assertEqual(invalid.context["pricing_url"], self.pricing)

    @override_settings(IMMIGRATION97_STRIPE_SECRET_KEY="")
    def test_unconfigured_provider_never_creates_an_order(self):
        self.assertFalse(self.client.get(self.pricing, **self.host).context["checkout_available"])
        self.assertEqual(self.client.post(self.checkout, **self.host).status_code, 302)
        self.assertFalse(Transaction.objects.exists())

    @override_settings(IMMIGRATION97_STRIPE_SECRET_KEY="")
    def test_legacy_pricing_links_use_cad_even_when_checkout_is_unavailable(self):
        self.client.logout()
        upgrade = reverse("accounts:upgrade")
        for query in ("?app=prep", "?app=prep&currency=xaf"):
            self.assertRedirects(self.client.get(upgrade + query, **self.host), self.pricing)
        page = self.client.get(self.pricing, **self.host)
        self.assertContains(page, "$ CA")
        self.assertNotContains(page, "currency=xaf")
        self.assertNotContains(page, "FCFA")

    def test_all_app_prices_link_to_cad_without_advertising_the_old_plan(self):
        AppPlan.objects.create(
            app_key="prep", slug="prep-old", name="Ancien prix Canada", level="pro", price_xaf=9000,
        )
        page = self.client.get(reverse("accounts:upgrade"), **self.host)
        self.assertContains(page, f'href="{self.pricing}"')
        self.assertNotContains(page, "Ancien prix Canada")

    def test_order_from_before_the_rename_can_still_activate_the_pass(self):
        order = Transaction.objects.create(
            utilisateur=self.user, type_tx="abonnement", methode="carte", statut="en_attente",
            devise="CAD", montant=Decimal("9.99"), ref_operateur="cs_test_legacy",
            metadata={"product": "immigration97-cad-30"},
        )
        session = {
            "id": order.ref_operateur, "mode": "payment", "currency": "cad",
            "status": "complete", "payment_status": "paid", "amount_total": 999,
            "client_reference_id": order.reference,
            "metadata": {"product": "immigration97-cad-30", "reference": order.reference},
        }
        self.assertEqual(self.event(session).status_code, 200)
        self.assertEqual(AppSubscription.objects.get(user=self.user).plan.slug, PASS)
