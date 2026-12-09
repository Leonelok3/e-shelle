from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from unittest.mock import Mock

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connections
from django.test import Client, TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from billing.affiliates import CREATOR_REFERRAL_SOURCE, attach_referral_if_needed
from billing.models import AffiliateProfile, Commission, Referral, Transaction as BillingTransaction
from business.models import BusinessProfile, ProviderPlan
from payments.campay import reconcile_transaction
from payments.models import Transaction

from .creator_affiliation import adjust_commission
from .creator_workflow import reserve_attempt
from .models import CreatorMembership, CreatorPaymentLink, CreatorReferralClick, CreatorUsage


def policy():
    return {
        "enabled": True, "version": "fixture-v1", "effective_at": (timezone.now() - timedelta(days=1)).isoformat(),
        "rate": "0.12", "base": "gross_collected", "fees": "included", "taxes": "included",
        "days": 180, "plans": ["creator-fixture"], "payout_threshold": {"XAF": "5000"},
    }


class CaptureFixture:
    def setUp(self):
        super().setUp()
        self.users = get_user_model().objects
        self.partner = self.users.create_user(username="creator-partner")
        self.member = CreatorMembership.objects.create(user=self.partner, status="approved", monthly_quota=1)
        self.client.force_login(self.partner)
        self.client.post(reverse("social_studio:creator_partner"), {"action": "enable"})
        self.profile = AffiliateProfile.objects.get(user=self.partner)
        self.link = reverse("social_studio:creator_ref", args=[self.profile.ref_code])
        self.buyer_client = Client()
        response = self.buyer_client.get(self.link)
        self.assertRedirects(response, reverse("business:provider_plans"), fetch_redirect_response=False)
        response = self.buyer_client.post(reverse("accounts:register"), {
            "username": "fixture-buyer", "email": "fixture-buyer@example.test",
            "password1": "fixture-pass-54321", "password2": "fixture-pass-54321",
        })
        self.assertEqual(response.status_code, 302)
        self.buyer = self.users.get(username="fixture-buyer")
        self.business = BusinessProfile.objects.create(owner=self.buyer, module="general", name="Confidential fixture business")
        self.plan = ProviderPlan.objects.create(
            code="creator-fixture", name="Fixture plan", plan_level="pro", monthly_price_xaf=5000, duration_days=30,
        )

    def payment(self, reference, product="provider_whatsapp_onboarding"):
        return Transaction.objects.create(
            utilisateur=self.buyer, type_tx="abonnement", montant=Decimal("5000"), devise="XAF",
            methode="campay", ref_operateur=reference, metadata={
                "product_type": product, "provider_whatsapp_business_id": self.business.pk,
                "provider_whatsapp_plan_code": self.plan.code, "provider_whatsapp_amount_xaf": "5000",
            },
        )

    def capture(self, tx, status="SUCCESSFUL", mode="production"):
        provider = Mock(mode=mode)
        provider.get_transaction.return_value = {
            "status": status, "reference": tx.ref_operateur, "currency": "XAF", "amount": "5000",
        }
        return reconcile_transaction(tx, client=provider)


@override_settings(CREATOR_STUDIO_ENABLED=True, CREATOR_STUDIO_COMMISSION_POLICY=None, CAMPAY_MODE="sandbox")
class CreatorAffiliationTests(CaptureFixture, TestCase):
    def test_verified_signup_payment_renewal_and_duplicate(self):
        self.assertTrue(self.profile.creator_only)
        self.assertEqual(CreatorReferralClick.objects.count(), 1)
        referral = Referral.objects.get(referred_user=self.buyer)
        self.assertEqual(referral.affiliate, self.profile)
        self.assertEqual(referral.attribution_source, CREATOR_REFERRAL_SOURCE)
        self.assertEqual(referral.ref_code_at_binding, self.profile.ref_code)
        self.assertFalse(Commission.objects.exists())
        legacy = AffiliateProfile.objects.create(user=self.users.create_user(username="prior-legacy"))
        attach_referral_if_needed(self.buyer, legacy, source="link")
        referral.refresh_from_db()
        self.assertEqual(referral.affiliate, self.profile)
        self.assertIsNone(attach_referral_if_needed(self.partner, self.profile, source=CREATOR_REFERRAL_SOURCE))
        self.assertIsNone(attach_referral_if_needed(self.users.create_user(username="untracked"), self.profile))
        with self.settings(CREATOR_STUDIO_COMMISSION_POLICY=policy()):
            payment = self.payment("initial-verified")
            self.capture(payment)
            self.capture(payment)
            self.capture(self.payment("verified-renewal", product="provider_subscription"))
            self.capture(self.payment("verified-renewal", product="provider_subscription"))
        self.assertEqual(CreatorPaymentLink.objects.count(), 2)
        commissions = Commission.objects.order_by("pk")
        self.assertEqual(commissions.count(), 2)
        for commission in commissions:
            self.assertEqual((commission.amount, commission.rate, commission.currency), (Decimal("600"), Decimal("0.12"), "XAF"))
            self.assertEqual(Decimal(commission.attribution["base"]), Decimal("5000"))
            self.assertEqual(commission.attribution["policy_version"], "fixture-v1")
        self.assertEqual(commissions.last().transaction.metadata["provider_payment_cycle"], "renewal")
        dashboard = self.client.get(reverse("social_studio:creator_partner"), {"currency": "XAF", "status": "PENDING"})
        self.assertEqual((dashboard.context["clicks"], dashboard.context["registrations"], dashboard.context["payments"],
                          dashboard.context["renewals"]), (1, 1, 2, 1))
        self.assertNotContains(dashboard, self.buyer.email)
        self.assertNotContains(dashboard, self.business.name)

    def test_disabled_policy_failed_sandbox_and_unverified_sources(self):
        disabled = self.payment("policy-disabled")
        self.capture(disabled)
        self.assertEqual(CreatorPaymentLink.objects.count(), 1)
        self.assertFalse(Commission.objects.exists())
        with self.settings(CREATOR_STUDIO_COMMISSION_POLICY=policy()):
            self.capture(disabled)
            self.capture(self.payment("payment-failed"), status="FAILED")
            self.capture(self.payment("not-complete"), status="PENDING")
            self.capture(self.payment("sandbox-payment"), mode="sandbox")
            self.capture(self.payment("other-app-capture", product="other_product"))
            for amount, method, product in [
                ("0", "CODE", "provider_subscription"),
                ("5000", "MOBILE_MONEY", "provider_subscription"),
                ("9900", "OTHER", "business_key_subscription"),
                ("5000", "WALLET_TOPUP", "wallet_topup"),
            ]:
                BillingTransaction.objects.create(
                    user=self.buyer, amount=Decimal(amount), currency="XAF", status="COMPLETED",
                    payment_method=method, metadata={"product_type": product},
                )
        self.assertEqual(CreatorPaymentLink.objects.count(), 1)
        self.assertFalse(Commission.objects.exists())

    def test_existing_legacy_referral_and_business_key_rate_are_preserved(self):
        legacy_buyer = self.users.create_user(username="legacy-buyer")
        legacy = AffiliateProfile.objects.create(user=self.users.create_user(username="legacy-partner"))
        referral = attach_referral_if_needed(legacy_buyer, legacy)
        self.assertEqual(attach_referral_if_needed(legacy_buyer, self.profile, source=CREATOR_REFERRAL_SOURCE), referral)
        tx = BillingTransaction.objects.create(
            user=legacy_buyer, amount=9900, currency="XAF", status="COMPLETED",
            metadata={"product_type": "business_key_subscription"},
        )
        self.assertEqual(Commission.objects.get(transaction=tx).amount, Decimal("4950"))

    def test_partial_refund_dispute_and_complete_reversal_preserve_original_entry(self):
        with self.settings(CREATOR_STUDIO_COMMISSION_POLICY=policy()):
            self.capture(self.payment("paid-for-reversal"))
            self.capture(self.payment("paid-for-full-refund"))
        commission, full = Commission.objects.order_by("pk")
        actor = self.users.create_superuser(username="fixture-staff", email="staff@example.test", password="fixture-password")
        values = {"commission_id": commission.pk, "actor": actor}
        refund = adjust_commission(reference="refund-1", kind="refund", reversed_base=Decimal("2000"), **values)
        self.assertEqual(refund.commission_delta, Decimal("-240"))
        self.assertEqual(adjust_commission(reference="refund-1", kind="refund", reversed_base=Decimal("2000"), **values), refund)
        with self.assertRaises(ValueError):
            adjust_commission(reference="refund-1", kind="refund", reversed_base=Decimal("2500"), **values)
        dispute = adjust_commission(reference="dispute-loss", kind="dispute", reversed_base=Decimal("1000"), **values)
        self.assertEqual(dispute.commission_delta, Decimal("-120"))
        cancellation = adjust_commission(reference="remaining-cancel", kind="cancel", reversed_base=Decimal("2000"), **values)
        self.assertEqual(cancellation.commission_delta, Decimal("-240"))
        with self.assertRaises(ValueError):
            adjust_commission(reference="excess-refund", kind="refund", reversed_base=Decimal("1"), **values)
        self.assertEqual(adjust_commission(
            commission_id=full.pk, actor=actor, reference="full-refund", reversed_base=Decimal("5000"), kind="refund",
        ).commission_delta, Decimal("-600"))
        commission.refresh_from_db()
        self.assertEqual((commission.amount, commission.status), (Decimal("600"), "PENDING"))
        self.assertEqual(commission.creator_adjustments.count(), 3)
        dashboard = self.client.get(reverse("social_studio:creator_partner"))
        self.assertEqual(dashboard.context["sums"][0]["net"], Decimal("0"))


@override_settings(CREATOR_STUDIO_ENABLED=True, CAMPAY_MODE="production")
@skipUnlessDBFeature("has_select_for_update")
class CreatorConcurrencyTests(CaptureFixture, TransactionTestCase):
    def test_concurrent_duplicate_payment_and_quota(self):
        paid = self.payment("concurrent-capture")
        barrier = Barrier(2, timeout=15)

        def worker():
            close_old_connections()
            try:
                barrier.wait()
                self.capture(Transaction.objects.get(pk=paid.pk))
                barrier.wait()
                return reserve_attempt(self.member)
            finally:
                connections.close_all()

        with self.settings(CREATOR_STUDIO_COMMISSION_POLICY=policy()):
            with ThreadPoolExecutor(max_workers=2) as pool:
                attempts = list(pool.map(lambda _: worker(), range(2)))
        self.assertEqual(CreatorPaymentLink.objects.count(), 1)
        self.assertEqual(Commission.objects.count(), 1)
        self.assertCountEqual(attempts, [True, False])
        self.assertEqual(CreatorUsage.objects.get().attempts, 1)
