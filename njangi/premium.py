from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from payments.stripe_pass import StripePass
from .models import Group


PRICE = Decimal("7.00")


def can_manage_billing(membership):
    return membership.is_active and (
        membership.role in {"president", "treasurer"} or membership.group.created_by_id == membership.user_id
    )


class GroupPass(StripePass):
    def grant(self, user, order):
        group = Group.objects.select_for_update().filter(pk=order.metadata.get("group_id")).first()
        if group is None:
            return False
        now = timezone.now()
        previous_expiry = group.plan_expires_at if group.plan != "free" else None
        if group.plan in {"free", "standard"}:
            group.plan = "pro"
        group.plan_expires_at = max(now, previous_expiry or now) + timedelta(days=30)
        group.plan_note = f"Pass Njangi · {order.reference}"
        group.save(update_fields=["plan", "plan_expires_at", "plan_note"])
        return True


OFFER = GroupPass(
    product="njangi-group-eur-30", app_key="njangi", currency="EUR", name="Njangi Plus · Groupe",
    pricing_route="njangi:upgrade", return_route="njangi:premium_return",
)
