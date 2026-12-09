from datetime import timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from billing.affiliates import CREATOR_REFERRAL_SOURCE
from billing.models import Commission, Referral

from .models import CreatorCommissionAdjustment, CreatorMembership, CreatorPaymentLink


def kit_membership(affiliate):
    if not settings.CREATOR_STUDIO_ENABLED:
        return None
    return CreatorMembership.objects.filter(
        user_id=affiliate.user_id, status=CreatorMembership.Status.APPROVED,
        partner_kit_enabled=True, user__is_active=True,
    ).first()


def commission_policy():
    source = settings.CREATOR_STUDIO_COMMISSION_POLICY
    if not isinstance(source, dict) or source.get("enabled") is not True:
        return None
    fields = {"enabled", "version", "effective_at", "rate", "base", "fees", "taxes", "plans", "days", "payout_threshold"}
    if set(source) != fields or (source["base"], source["fees"], source["taxes"]) != ("gross_collected", "included", "included"):
        return None
    if not isinstance(source["plans"], (list, tuple)) or not source["plans"]:
        return None
    if not all(isinstance(plan, str) and plan.strip() for plan in source["plans"]):
        return None
    if type(source["days"]) is not int or not 1 <= source["days"] <= 3650:
        return None
    if not isinstance(source["version"], str) or not source["version"].strip() or len(source["version"]) > 80:
        return None
    try:
        effective = parse_datetime(source["effective_at"])
        rate = Decimal(str(source["rate"]))
        threshold = Decimal(str(source["payout_threshold"]["XAF"]))
        if not rate.is_finite() or not Decimal("0") < rate <= Decimal("1") or rate != rate.quantize(Decimal("0.01")):
            return None
        if not threshold.is_finite() or threshold <= 0 or threshold != threshold.to_integral_value():
            return None
    except (InvalidOperation, KeyError, ValueError, TypeError):
        return None
    if effective is None or timezone.is_naive(effective):
        return None
    return {**source, "effective_at": effective, "rate": rate, "payout_threshold": {"XAF": str(threshold)}}


def xaf_commission(base, rate):
    return (base * rate).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


@transaction.atomic
def record_capture(payment, billing_tx):
    """Bridge the locked and verified CamPay capture to the existing commission ledger."""
    if not settings.CREATOR_STUDIO_ENABLED:
        return None
    verification = (payment.metadata or {}).get("campay", {})
    sale = billing_tx.metadata or {}
    if (
        payment.methode != "campay" or not payment.ref_operateur or not payment.utilisateur_id
        or payment.statut not in {"pending_awaiting_manual_validation", "succes"}
        or verification.get("mode") != "production" or verification.get("provider_status") != "SUCCESSFUL"
        or payment.devise != "XAF" or payment.montant <= 0
        or billing_tx.status != "COMPLETED" or sale.get("product_type") != "provider_subscription"
        or billing_tx.amount != payment.montant or billing_tx.currency != payment.devise
        or billing_tx.user_id != payment.utilisateur_id
    ):
        return None
    try:
        verified_at = parse_datetime(verification.get("verified_at", ""))
    except (TypeError, ValueError):
        return None
    if not verified_at or timezone.is_naive(verified_at):
        return None
    referral = Referral.objects.filter(
        referred_user_id=payment.utilisateur_id, attribution_source=CREATOR_REFERRAL_SOURCE, created_at__lte=verified_at,
    ).select_related("affiliate__user").first()
    if not referral or referral.affiliate.user_id == payment.utilisateur_id:
        return None
    membership = CreatorMembership.objects.select_for_update().filter(
        user_id=referral.affiliate.user_id, user__is_active=True,
    ).first()
    if not membership or not referral.affiliate.is_enabled:
        return None
    link, created = CreatorPaymentLink.objects.get_or_create(
        provider_reference=payment.ref_operateur,
        defaults={"payment": payment, "billing_transaction": billing_tx, "affiliate": referral.affiliate, "verified_at": verified_at},
    )
    if not created:
        return Commission.objects.filter(transaction_id=link.billing_transaction_id).first() if link.affiliate_id == referral.affiliate_id else None
    policy = commission_policy()
    if not policy or membership.status != CreatorMembership.Status.APPROVED:
        return None
    if (
        referral.created_at < policy["effective_at"]
        or payment.created_at < policy["effective_at"]
        or verified_at < policy["effective_at"]
        or verified_at >= referral.created_at + timedelta(days=policy["days"])
        or sale.get("provider_plan") not in policy["plans"]
    ):
        return None
    amount = xaf_commission(payment.montant, policy["rate"])
    if amount <= 0:
        return None
    commission, _ = Commission.objects.get_or_create(
        transaction=billing_tx,
        defaults={
            "affiliate": referral.affiliate, "amount": amount, "currency": payment.devise,
            "rate": policy["rate"], "status": "PENDING", "attribution": {
                "source": CREATOR_REFERRAL_SOURCE, "referral_id": referral.pk,
                "code": referral.ref_code_at_binding, "bound_at": referral.created_at.isoformat(),
                "base": str(payment.montant), "base_policy": policy["base"], "fees": policy["fees"], "taxes": policy["taxes"],
                "payment_link_id": link.pk, "policy_version": policy["version"],
                "payout_threshold": policy["payout_threshold"][payment.devise],
                "effective_at": policy["effective_at"].isoformat(), "days": policy["days"],
            },
        },
    )
    return commission


@transaction.atomic
def adjust_commission(*, commission_id, reference, kind, reversed_base, actor):
    if not actor.is_active or not actor.is_staff or not actor.has_perm("social_studio.add_creatorcommissionadjustment"):
        raise ValueError("Staff with the adjustment permission is required.")
    reference = reference.strip()
    if not reference or len(reference) > 120 or kind not in {"refund", "cancel", "dispute"}:
        raise ValueError("Provide a confirmed refund, cancellation or dispute reference.")
    if not reversed_base.is_finite() or reversed_base <= 0 or reversed_base != reversed_base.to_integral_value():
        raise ValueError("Provide a positive whole XAF amount.")
    commission = Commission.objects.select_for_update().get(pk=commission_id)
    if commission.attribution.get("source") != CREATOR_REFERRAL_SOURCE or commission.currency != "XAF":
        raise ValueError("This commission does not use the Creator Studio contract.")
    existing = commission.creator_adjustments.filter(reference=reference).first()
    if existing:
        if (existing.kind, existing.reversed_base) != (kind, reversed_base):
            raise ValueError("The reference already has different values.")
        return existing
    base = Decimal(commission.attribution["base"])
    reversed_before = commission.creator_adjustments.aggregate(total=Sum("reversed_base"))["total"] or Decimal("0")
    reversed_after = reversed_before + reversed_base
    if reversed_after > base:
        raise ValueError("Reversals exceed the frozen base.")
    if kind == "cancel" and reversed_after != base:
        raise ValueError("Cancellation must reverse the remaining base.")
    delta = xaf_commission(base - reversed_after, commission.rate) - xaf_commission(base - reversed_before, commission.rate)
    return CreatorCommissionAdjustment.objects.create(
        commission=commission, reference=reference, kind=kind, reversed_base=reversed_base,
        commission_delta=delta, recorded_by=actor,
    )
