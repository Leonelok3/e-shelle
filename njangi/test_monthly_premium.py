import hashlib
import hmac
import json
import time
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from dateutil.relativedelta import relativedelta
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from payments.models import Transaction
from .models import Contribution, Group, Membership, Session, SubscriptionRequest
from .premium import OFFER


@override_settings(IMMIGRATION97_STRIPE_SECRET_KEY="sk_test_fake", IMMIGRATION97_STRIPE_WEBHOOK_SECRET="whsec_fake")
class NjangiMonthlyPremiumTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.owner = User.objects.create_user(username="njangi-owner")
        cls.member = User.objects.create_user(username="njangi-private-member")
        cls.group = Group.objects.create(name="Groupe du mois", created_by=cls.owner, start_date=date(2026, 1, 1), contribution_amount=5000)
        cls.other_group = Group.objects.create(name="Autre réunion", created_by=cls.owner, start_date=date(2026, 1, 1), contribution_amount=5000)
        cls.bureau = Membership.objects.create(user=cls.owner, group=cls.group, role="president")
        cls.member_record = Membership.objects.create(user=cls.member, group=cls.group)
        Membership.objects.create(user=cls.owner, group=cls.other_group, role="president")

    def url(self, name, group=None):
        return reverse(f"njangi:{name}", kwargs={"slug": (group or self.group).slug})

    def test_free_summary_hides_member_details_and_server_blocks_csv(self):
        self.client.force_login(self.owner)
        session = Session.objects.create(group=self.group, session_number=1, date=date(2026, 11, 4), status="completed")
        Contribution.objects.create(session=session, membership=self.member_record, amount_due=5000, amount_paid=2000, status="partial")
        Contribution.objects.create(session=session, membership=self.bureau, amount_due=5000, status="excused")
        planned = Session.objects.create(group=self.group, session_number=2, date=date(2026, 11, 9), status="planned")
        Contribution.objects.create(session=planned, membership=self.member_record, amount_due=10000)
        outside = Session.objects.create(group=self.other_group, session_number=1, date=date(2026, 11, 4), status="completed")
        Contribution.objects.create(session=outside, membership=self.member_record, amount_due=9000)

        query = {"mois": "2026-11"}
        page = self.client.get(self.url("bureau_monthly"), query)
        self.assertNotContains(page, self.member.username)
        self.assertEqual(page.context["summary"]["outstanding"], 3000)
        self.assertEqual(page.context["summary"]["received"], 2000)
        self.assertEqual(self.client.get(self.url("bureau_monthly"), {**query, "format": "csv"}).status_code, 403)
        self.group.plan = "pro"
        self.group.plan_expires_at = timezone.now() + timedelta(days=7)
        self.group.save(update_fields=["plan", "plan_expires_at"])
        self.assertContains(self.client.get(self.url("bureau_monthly"), query), self.member.username)
        export = self.client.get(self.url("bureau_monthly"), {**query, "format": "csv"})
        self.assertContains(export, "2026-11-04;1;Clôturée;2000")
        self.assertNotContains(export, self.member.username)

    def test_only_authorized_group_responsible_can_checkout(self):
        self.assertContains(self.client.get(reverse("njangi:premium")), "7 €")
        self.assertContains(self.client.get(reverse("njangi:landing")), reverse("njangi:premium"))
        self.assertRedirects(
            self.client.get(reverse("accounts:upgrade"), {"app": "njangi"}), reverse("njangi:premium"),
        )
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(self.url("bureau_dashboard")), self.url("bureau_monthly"))
        self.client.force_login(self.member)
        self.assertNotContains(self.client.get(self.url("upgrade")), self.url("premium_checkout"))
        self.assertEqual(self.client.post(self.url("premium_checkout")).status_code, 403)
        self.assertEqual(self.client.post(self.url("premium_checkout", self.other_group)).status_code, 404)
        self.assertFalse(Transaction.objects.exists())

    def test_signed_payment_activates_only_selected_group_and_once(self):
        self.client.force_login(self.owner)
        with patch("stripe.checkout.Session.create", return_value=SimpleNamespace(
            id="cs_test_njangi", url="https://checkout.stripe.com/c/pay/cs_test_njangi",
        )) as create:
            self.assertRedirects(self.client.post(self.url("premium_checkout")), "https://checkout.stripe.com/c/pay/cs_test_njangi", fetch_redirect_response=False)
        price_data = create.call_args.kwargs["line_items"][0]["price_data"]
        self.assertEqual((price_data["currency"], price_data["unit_amount"]), ("eur", 700))
        order = Transaction.objects.get()
        self.assertEqual((order.montant, order.metadata["group_id"]), (Decimal("7.00"), self.group.pk))
        self.assertEqual(self.client.get(self.url("premium_return", self.other_group), {"session_id": order.ref_operateur}).status_code, 404)
        session = {
            "id": order.ref_operateur, "currency": "eur", "mode": "payment", "status": "complete",
            "payment_status": "paid", "amount_total": 700, "client_reference_id": order.reference,
            "metadata": {"product": OFFER.product, "reference": order.reference},
        }

        def notify(data, secret=b"whsec_fake"):
            body = json.dumps({"type": "checkout.session.completed", "data": {"object": data}})
            stamp = str(int(time.time()))
            digest = hmac.new(secret, f"{stamp}.{body}".encode(), hashlib.sha256).hexdigest()
            return self.client.post(reverse("canada_journey:cad_pass_webhook"), body, content_type="application/json", HTTP_STRIPE_SIGNATURE=f"t={stamp},v1={digest}")

        self.assertEqual(notify(session, secret=b"bad-signature").status_code, 400)
        self.assertEqual(notify({**session, "amount_total": 800}).status_code, 400)
        self.assertEqual(notify(session).status_code, 200)
        self.group.refresh_from_db()
        expiry = self.group.plan_expires_at
        self.assertTrue(self.group.has_plus)
        self.assertTrue(self.group.can_add_member)
        self.assertEqual(notify(session).status_code, 200)
        self.group.refresh_from_db()
        self.other_group.refresh_from_db()
        self.assertEqual(self.group.plan_expires_at, expiry)
        self.assertFalse(self.other_group.has_plus)

    def test_legacy_manual_request_extends_existing_access_without_downgrading(self):
        expiry = timezone.now() + timedelta(days=15)
        self.group.plan = "pro"
        self.group.plan_expires_at = expiry
        self.group.save(update_fields=["plan", "plan_expires_at"])
        pending = SubscriptionRequest.objects.create(
            group=self.group, requested_by=self.owner, plan="standard", payment_method="mtn_momo", payment_date=timezone.localdate(),
        )
        self.assertTrue(pending.approve(self.owner))
        self.assertFalse(pending.approve(self.owner))
        self.group.refresh_from_db()
        self.assertEqual(self.group.plan_expires_at, expiry + relativedelta(months=1))
        self.assertEqual(self.group.plan, "pro")
