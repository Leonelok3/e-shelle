from datetime import date
from decimal import Decimal

from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from billing.affiliates import CREATOR_REFERRAL_SOURCE, get_affiliate_by_code
from billing.models import AffiliateProfile, Commission, Referral
from billing.views_affiliate import ref_redirect

from .creator_affiliation import commission_policy, kit_membership
from .creator_views import active, studio_access
from .creator_workflow import month_start
from .models import CreatorMembership, CreatorPaymentLink, CreatorReferralClick


def period(request):
    raw = request.GET.get("month") or month_start().isoformat()[:7]
    try:
        first = date.fromisoformat(raw + "-01")
        if not 2000 <= first.year <= 2100:
            raise ValueError
    except ValueError:
        first = month_start()
    following = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
    return first, following


def dashboard(request, profile):
    first, following = period(request)
    currency = request.GET.get("currency", "")
    status = request.GET.get("status", "")
    payments = CreatorPaymentLink.objects.filter(affiliate=profile, verified_at__date__gte=first, verified_at__date__lt=following)
    commissions = Commission.objects.filter(
        affiliate=profile, attribution__source=CREATOR_REFERRAL_SOURCE,
        created_at__date__gte=first, created_at__date__lt=following,
    )
    if currency == "XAF":
        commissions = commissions.filter(currency=currency)
        payments = payments.filter(billing_transaction__currency=currency)
    if status in dict(Commission.STATUS_CHOICES):
        commissions = commissions.filter(status=status)
    sums = list(commissions.order_by().values("currency", "status").annotate(total=Sum("amount")))
    deductions = {
        (row["currency"], row["status"]): row["delta"]
        for row in commissions.order_by().values("currency", "status").annotate(delta=Sum("creator_adjustments__commission_delta"))
    }
    for row in sums:
        row["adjustments"] = deductions[row["currency"], row["status"]] or Decimal("0")
        row["net"] = row["total"] + row["adjustments"]
    entries = commissions.annotate(
        delta=Sum("creator_adjustments__commission_delta"),
    ).prefetch_related("creator_adjustments").order_by("-created_at", "-pk")
    page = Paginator(entries, 15).get_page(request.GET.get("page"))
    for entry in page:
        entry.net = entry.amount + (entry.delta or Decimal("0"))
    return {
        "month": first.isoformat()[:7], "currency": currency, "status": status, "sums": sums, "page": page,
        "clicks": CreatorReferralClick.objects.filter(affiliate=profile, created_at__date__gte=first, created_at__date__lt=following).count(),
        "registrations": Referral.objects.filter(affiliate=profile, attribution_source=CREATOR_REFERRAL_SOURCE,
                                                 created_at__date__gte=first, created_at__date__lt=following).count(),
        **payments.aggregate(
            payments=Count("pk"), renewals=Count("pk", filter=Q(billing_transaction__metadata__provider_payment_cycle="renewal")),
        ),
    }


@studio_access()
@require_http_methods(["GET", "HEAD", "POST"])
def partner(request):
    if request.method == "POST":
        action = request.POST.get("action")
        if action not in {"enable", "disable"}:
            return HttpResponse(status=400)
        with transaction.atomic():
            if not active(request):
                raise Http404
            if action == "enable":
                AffiliateProfile.objects.get_or_create(user=request.user, defaults={"creator_only": True})
            CreatorMembership.objects.filter(pk=request.creator.pk).update(partner_kit_enabled=action == "enable")
        return redirect("social_studio:creator_partner")
    profile = AffiliateProfile.objects.filter(user=request.user).first()
    context = {"membership": request.creator, "commissions_enabled": bool(commission_policy())}
    if profile:
        context.update(dashboard(request, profile))
        if profile.is_enabled and request.creator.partner_kit_enabled:
            context["link"] = request.build_absolute_uri(reverse("social_studio:creator_ref", args=[profile.ref_code]))
    return render(request, "social_studio/creator/partner.html", context)


@require_safe
@never_cache
def partner_ref(request, ref_code):
    affiliate = get_affiliate_by_code(ref_code)
    if not affiliate or not kit_membership(affiliate):
        raise Http404
    if request.method == "HEAD" or request.user.pk == affiliate.user_id:
        return redirect("business:provider_plans")
    CreatorReferralClick.objects.create(affiliate=affiliate)
    return ref_redirect(request, affiliate.ref_code, creator=True, destination=reverse("business:provider_plans"))
