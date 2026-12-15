"""One-time CAD checkout for the E-Shelle Canada pass."""
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from accounts.models import AppSubscription, PaymentHistory
from core.branding import CANADA_PHONE
from core.destination_pass import pass_context, remember_goal
from core.whatsapp import whatsapp_url
from payments.models import Transaction
from payments.stripe_pass import StripePass, stripe_pass_webhook

PASS = "eshelle-canada-cad-30"
OFFER = StripePass(
    product=PASS, app_key="prep", currency="CAD", name="Pass E-Shelle Canada · 30 jours",
    pricing_route="canada_journey:cad_pass", return_route="canada_journey:cad_pass_return",
    legacy_products=("immigration97-cad-30",),
)
REGULAR = Decimal("14.99")
INTRO = Decimal("9.99")


def paid_passes(user):
    return OFFER.orders().filter(utilisateur=user, statut="succes")


def _intro_deadline():
    try:
        return parse_date(settings.IMMIGRATION97_INTRO_UNTIL)
    except ValueError:
        return None


def pass_price(user):
    cutoff = _intro_deadline()
    if cutoff and timezone.localdate() <= cutoff:
        if not user.is_authenticated or not paid_passes(user).exists():
            return INTRO
    return REGULAR


@never_cache
@require_GET
def pricing(request):
    orders = paid_passes(request.user) if request.user.is_authenticated else []
    access = AppSubscription.get_active_for_user(request.user, "prep") if request.user.is_authenticated else None
    legacy_payment = None
    legacy_checkout = None
    if request.user.is_authenticated:
        legacy_payment = PaymentHistory.objects.filter(
            user=request.user, method="campay", subscription__plan__app_key="prep",
        ).select_related("subscription").first()
        if legacy_payment and legacy_payment.status == "pending":
            legacy_checkout = Transaction.objects.filter(
                utilisateur=request.user, reference=legacy_payment.reference, methode="campay",
                devise="XAF", statut="en_attente",
            ).values_list("payment_link", flat=True).first()
    return render(request, "canada_resume/journey/cad_pass.html", {
        **pass_context(request, OFFER),
        "support_url": whatsapp_url("Bonjour, j’ai une question sur le Pass Canada de 30 jours avant de payer.", number=CANADA_PHONE),
        "price": pass_price(request.user), "regular": REGULAR, "checkout_available": OFFER.available,
        "intro_deadline": _intro_deadline(), "ai_limit": settings.IMMIGRATION97_DAILY_AI_LIMIT,
        "orders": orders[:10], "access": access, "legacy_payment": legacy_payment, "legacy_checkout": legacy_checkout,
    })


@login_required
@never_cache
@require_POST
def checkout(request):
    remember_goal(request, OFFER)
    return OFFER.checkout(request, pass_price)


@login_required
@never_cache
@require_GET
def payment_return(request):
    return OFFER.payment_return(request)


@csrf_exempt
@require_POST
def webhook(request):
    from germany_opportunities.premium import OFFER as GERMANY_OFFER
    from njangi.premium import OFFER as NJANGI_OFFER

    return stripe_pass_webhook(request, OFFER, GERMANY_OFFER, NJANGI_OFFER)
