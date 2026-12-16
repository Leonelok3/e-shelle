from datetime import timedelta

from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone

from billing.models import Commission
from business.models import AICreditLedger, BusinessProfile
from business.services import claim_manual_provider_reference, provider_subscription_payments
from .models import CreditRequest


@transaction.atomic
def credit_verified_request(pk, reference, amount, staff):
    if not staff.is_active or not staff.is_staff or not staff.has_perm("whatsapp_commerce.change_creditrequest"):
        raise PermissionError
    row = CreditRequest.objects.select_for_update().get(pk=pk)
    if row.credited_at:
        return False
    reference = reference.strip().lower()
    if not reference or not amount or amount <= 0:
        raise ValueError("Paiement incomplet")
    claim_manual_provider_reference(row.business, reference)
    row.reference, row.amount_xaf = reference, amount
    row.credited_at, row.credited_by = timezone.now(), staff
    row.save()
    BusinessProfile.objects.filter(pk=row.business_id).update(ai_credits=F("ai_credits")+row.quantity)
    AICreditLedger.objects.create(business=row.business, movement="credit", quantity=row.quantity,
                                  reason=f"Recharge vérifiée #{row.pk}")
    return True


def balance(cost):
    end = (cost.month + timedelta(days=32)).replace(day=1)
    payments = provider_subscription_payments(cost.business).filter(
        currency="XAF", created_at__date__gte=cost.month, created_at__date__lt=end)
    commissions = Commission.objects.filter(transaction__in=payments, currency="XAF", status__in=["PAID", "PENDING"])
    topups = CreditRequest.objects.filter(business=cost.business, credited_at__date__gte=cost.month, credited_at__date__lt=end)
    income = (payments.aggregate(n=Sum("amount"))["n"] or 0) + (topups.aggregate(n=Sum("amount_xaf"))["n"] or 0)
    fees = commissions.aggregate(n=Sum("amount"))["n"] or 0
    costs = cost.text_xaf + cost.transcription_xaf + cost.synthesis_xaf + cost.other_xaf
    return income, fees, income - fees - costs
