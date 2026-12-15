import hashlib
import hmac
import json
import time
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import AppPlan, AppSubscription
from GermanPrepApp.views import check_user_has_paid_edu_subscription as exam_access
from lebenslauf.views import check_user_has_paid_edu_subscription as cv_access
from payments.models import Transaction
from .premium import OFFER
from .models import AusbildungOffer
from .views import check_user_has_paid_edu_subscription as interview_access


@override_settings(IMMIGRATION97_STRIPE_SECRET_KEY="sk_test_fake", IMMIGRATION97_STRIPE_WEBHOOK_SECRET="whsec_fake")
class GermanyPremiumTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="deutsch-premium")
        self.pricing = reverse(OFFER.pricing_route)
        self.checkout = reverse("germany_opportunities:premium_checkout")
        self.webhook = reverse("canada_journey:cad_pass_webhook")

    def event(self, session, secret=b"whsec_fake"):
        body = json.dumps({"type": "checkout.session.completed", "object": "event", "data": {"object": session}})
        stamp = str(int(time.time()))
        signature = hmac.new(secret, f"{stamp}.{body}".encode(), hashlib.sha256).hexdigest()
        return self.client.post(self.webhook, body, content_type="application/json",
                                HTTP_STRIPE_SIGNATURE=f"t={stamp},v1={signature}")

    def test_pricing_shows_one_paid_pass_in_euros_and_keeps_free_access(self):
        page = self.client.get(self.pricing)
        self.assertContains(page, "9 €")
        self.assertContains(page, "0 €")
        self.assertContains(page, "pour 30 jours")
        self.assertContains(page, reverse("accounts:activer_code"))
        self.assertNotContains(page, "9 900")
        self.assertRedirects(self.client.post(self.checkout), f"{reverse('accounts:login')}?next={self.checkout}")

    def test_verified_euro_payment_unlocks_existing_gates_and_extends_active_pass(self):
        offer = AusbildungOffer.objects.create(ref_nr="premium-resume", title="Ausbildung IT",
            company="Berlin IT", city="Berlin", url_apply="https://example.com/apply", ai_summary_fr="Résumé")
        goal = {"objectif": "ausbildung", "offre": str(offer.pk)}
        self.assertContains(self.client.get(self.pricing, goal), f"objectif%3Dausbildung%26offre%3D{offer.pk}")
        plan = AppPlan.objects.create(slug=OFFER.product, app_key="allemand", name="Allemand Premium", price_eur=9)
        expiry = timezone.now() + timedelta(days=5)
        prior = AppSubscription.objects.create(user=self.user, plan=plan, expires_at=expiry)
        self.client.force_login(self.user)

        with patch("stripe.checkout.Session.create", return_value=SimpleNamespace(
            id="cs_test_deutsch", url="https://checkout.stripe.com/c/pay/cs_test_deutsch",
        )) as create:
            self.assertRedirects(self.client.post(self.checkout, goal), "https://checkout.stripe.com/c/pay/cs_test_deutsch", fetch_redirect_response=False)

        order = Transaction.objects.get(utilisateur=self.user)
        price_data = create.call_args.kwargs["line_items"][0]["price_data"]
        self.assertEqual((price_data["unit_amount"], price_data["currency"]), (900, "eur"))
        self.assertEqual((order.montant, order.devise), (Decimal("9.00"), "EUR"))
        session = {
            "id": "cs_test_deutsch", "currency": "eur", "mode": "payment", "status": "complete",
            "payment_status": "paid", "amount_total": 900, "client_reference_id": order.reference,
            "metadata": {"product": OFFER.product, "reference": order.reference},
        }
        self.assertEqual(self.event(session, secret=b"invalid").status_code, 400)
        self.assertEqual(self.event({**session, "currency": "cad"}).status_code, 400)
        self.assertEqual(self.event({**session, "amount_total": 9000}).status_code, 400)
        self.assertFalse(AppSubscription.objects.filter(payment_ref=order.reference).exists())
        self.assertEqual(self.event(session).status_code, 200)
        self.assertEqual(self.event(session).status_code, 200)
        subscription = AppSubscription.objects.get(payment_ref=order.reference)
        self.assertEqual(subscription.plan, plan)
        self.assertEqual(subscription.expires_at, expiry + timedelta(days=30))
        self.assertFalse(subscription.auto_renew)
        page = self.client.get(self.pricing)
        self.assertContains(page, "Revenir à mon offre")
        self.assertEqual(page.context["resume_url"], reverse("germany_opportunities:offer_detail", args=[offer.pk]))
        offer.is_active = False
        offer.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(self.pricing).context["resume_url"], reverse("germany_opportunities:catalogue"))

        prior.status = "expired"
        prior.save(update_fields=["status"])
        self.assertTrue(exam_access(self.user))
        self.assertTrue(cv_access(self.user))
        self.assertTrue(interview_access(self.user))
        self.assertIsNone(AppSubscription.get_active_for_user(self.user, "prep"))

    def test_guest_sample_and_placement_result(self):
        from GermanPrepApp.models import GermanPlacementQuestion
        self.assertContains(self.client.get(reverse("allemagne_hub")), "halb zehn")
        self.client.force_login(self.user)
        question = GermanPlacementQuestion.objects.create(question_text="Hallo", option_a="Bonjour",
                                                         option_b="Merci", correct_option="A")
        result = self.client.post(reverse("germanprep:placement_test"), {f"q_{question.pk}": "A"})
        self.assertContains(result, self.pricing + "?objectif=examen")

    @override_settings(IMMIGRATION97_STRIPE_SECRET_KEY="")
    def test_manual_code_remains_available_without_card_configuration(self):
        self.client.force_login(self.user)
        page = self.client.get(self.pricing)
        self.assertContains(page, "Demander un code sur WhatsApp")
        self.assertNotContains(page, self.checkout)
        self.assertRedirects(self.client.post(self.checkout), self.pricing)
        self.assertFalse(Transaction.objects.exists())
