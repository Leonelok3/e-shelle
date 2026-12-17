"""Pre-issued bearer licences. The holder receives access, accounting is reconciled separately."""
import hashlib
import secrets
import uuid

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction, IntegrityError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from accounts.security import limited, blocked
from .models import BusinessProfile, ChariowLicense, ProviderPlan


def fingerprint(key):
    return hashlib.sha256(key.strip().upper().encode()).hexdigest()


@transaction.atomic
def issue(actor, plan_id, quantity):
    if not actor.is_active or not actor.is_superuser:
        raise PermissionDenied
    plan = ProviderPlan.for_sale().select_for_update().get(pk=plan_id, duration_days__gt=0)
    if not 1 <= quantity <= 500:
        raise ValueError("Quantité invalide")
    batch = uuid.uuid4()
    keys = ["ESH-C-" + secrets.token_hex(12).upper() for _ in range(quantity)]
    ChariowLicense.objects.bulk_create([
        ChariowLicense(fingerprint=fingerprint(key), suffix=key[-8:], batch=batch, issuer=actor,
                       plan=plan, level=plan.plan_level, days=plan.duration_days, price=plan.monthly_price_xaf,
                       credits=plan.included_ai_credits, boost=plan.included_boost_days)
        for key in keys
    ])
    return batch, keys


def redeem(owner, business_id, key, reference=""):
    from .chariow_api import verify_purchase
    key = key.strip().upper()
    row = ChariowLicense.objects.select_related("plan").filter(
        fingerprint=fingerprint(key), revoked=False, redeemed_at=None,
    ).first()
    if not row:
        raise ValueError("Code invalide, désactivé ou déjà utilisé. Vérifie le code reçu après l’achat.")
    if row.plan.chariow_product_id:
        get_object_or_404(BusinessProfile, pk=business_id, owner=owner)
        paid_amount = verify_purchase(row, key, reference)
    try:
        with transaction.atomic():
            license = _activate(owner, business_id, key, row)
            if row.plan.chariow_product_id:
                _record_sale(None, license.pk, reference, paid_amount)
            return license
    except IntegrityError:
        raise ValueError("Référence déjà utilisée ou activation indisponible.") from None


def _activate(owner, business_id, key, checked):
    business = get_object_or_404(BusinessProfile.objects.select_for_update(), pk=business_id, owner=owner)
    license = ChariowLicense.objects.select_for_update().filter(
        fingerprint=fingerprint(key), revoked=False, redeemed_at=None,
    ).first()
    if not license:
        raise ValueError("Code invalide, désactivé ou déjà utilisé. Vérifie le code reçu après l’achat.")
    plan = ProviderPlan.objects.select_for_update().get(pk=license.plan_id)
    if (plan.chariow_product_id != checked.plan.chariow_product_id or license.price != checked.price
            or license.pk != checked.pk or plan.pk != checked.plan_id):
        raise ValueError("La formule a changé. Recommence la vérification.")
    if not plan.is_active:
        raise ValueError("Formule indisponible. Contacte E-Shelle avec ta référence de commande.")
    if business.subscription_active and not business.is_trial and business.plan in ("business", "premium") and business.plan != license.level:
        raise ValueError("Une autre formule est en cours. Conserve ton code pour la fin de cet abonnement.")
    remaining = business.ai_credits if business.subscription_active and not business.is_trial else 0
    if business.is_trial:
        business.subscription_expires_at = None
    business.activate_plan(license.level, license.days, ai_credits=remaining + license.credits)
    if license.boost:
        business.activate_boost(license.boost)
    license.business = business
    license.redeemed_by = owner
    license.redeemed_at = timezone.now()
    license.valid_until = business.subscription_expires_at
    license.save(update_fields=["business", "redeemed_by", "redeemed_at", "valid_until"])
    return license


@transaction.atomic
def reconcile(actor, pk, reference, amount):
    if not actor.is_superuser or not actor.is_active:
        raise PermissionDenied
    return _record_sale(actor, pk, reference, amount)


def _record_sale(actor, pk, reference, amount):
    from .chariow_api import matches_amount
    from .services import record_provider_plan_payment, claim_manual_provider_reference
    row = ChariowLicense.objects.select_for_update().get(pk=pk)
    ref = reference.strip().upper()
    if (not row.redeemed_at or row.checked_at or row.revoked or not row.business_id
            or not ref or len(ref) > 100 or not matches_amount(row, amount)):
        raise ValueError("Vérifie le prix, la référence et le statut de cette activation.")
    business = BusinessProfile.objects.select_for_update().get(pk=row.business_id)
    if business.owner_id != row.redeemed_by_id:
        raise ValueError("La fiche a changé de propriétaire.")
    row.sale_reference, row.checked_by, row.checked_at = ref, actor, timezone.now()
    quoted_price = row.price
    row.price = amount
    row.save(update_fields=["sale_reference", "checked_by", "checked_at", "price"])
    claim_manual_provider_reference(business, ref)
    record_provider_plan_payment(
        business, row.plan, row.redeemed_by, row.price, payment_method="CODE",
        manual_payment={"method": "chariow" if actor else "chariow_api", "license_id": row.pk, "quoted_xaf": quoted_price, "reference": ref},
        already_activated=True,
    )


@login_required
@never_cache
@sensitive_post_parameters("code")
@require_http_methods(["GET", "POST"])
def portal(request):
    from .views import _provider_profiles
    profiles = _provider_profiles(request.user).order_by("name")
    selected = request.POST.get("business") or request.GET.get("business", "")
    if selected and (not selected.isascii() or not selected.isdigit() or len(selected) > 18):
        selected = ""
    current = get_object_or_404(profiles, pk=selected) if selected else None
    error = ""
    if request.method == "POST":
        if limited(f"chariow:{request.user.pk}"):
            return blocked()
        if not current or request.POST.get("confirm") != "yes":
            error = "Choisis la fiche à activer et confirme ton choix."
        else:
            try:
                row = redeem(request.user, current.pk, request.POST.get("code", "")[:100], request.POST.get("sale", "").strip())
            except ValueError as exc:
                error = str(exc)
            else:
                messages.success(request, f"{row.plan.name} activé sur {current.name} jusqu’au {row.valid_until:%d/%m/%Y}.")
                return redirect("whatsapp_commerce:workspace", current.pk)
    return render(request, "business/chariow.html", {
        "requires_sale": ProviderPlan.for_sale().exclude(chariow_product_id="").exists(),
        "new_plan": ProviderPlan.for_sale().values_list("code", flat=True).first() if profiles.exists() else None,
        "profiles": profiles, "current": current, "error": error,
        "plans": ProviderPlan.for_sale().exclude(chariow_url=""),
        "history": ChariowLicense.objects.filter(redeemed_by=request.user, business__owner=request.user)
            .select_related("business", "plan").order_by("-redeemed_at")[:10],
    })


@login_required
@never_cache
@require_http_methods(["GET"])
def receipt(request, pk):
    row = get_object_or_404(ChariowLicense.objects.select_related("plan", "business"),
                            pk=pk, business__owner=request.user, redeemed_by=request.user,
                            checked_at__isnull=False, revoked=False)
    return render(request, "business/chariow_receipt.html", {"row": row})
