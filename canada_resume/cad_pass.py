"""One-time CAD checkout for the E-Shelle Canada pass."""
from datetime import timedelta
from decimal import Decimal
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from accounts.models import AppPlan, AppSubscription
from payments.models import Transaction

PASS = "eshelle-canada-cad-30"
PASS_PRODUCTS = {PASS, "immigration97-cad-30"}
REGULAR = Decimal("14.99")
INTRO = Decimal("9.99")


def _orders():
    return Transaction.objects.filter(methode="carte", devise="CAD", metadata__product__in=PASS_PRODUCTS)


def paid_passes(user):
    return _orders().filter(utilisateur=user, statut="succes")


def _intro_deadline():
    try:
        return parse_date(settings.IMMIGRATION97_INTRO_UNTIL)
    except ValueError:
        return None


def _price(user):
    cutoff = _intro_deadline()
    if cutoff and timezone.localdate() <= cutoff:
        if not user.is_authenticated or not paid_passes(user).exists():
            return INTRO
    return REGULAR


def _configured():
    return bool(settings.IMMIGRATION97_STRIPE_SECRET_KEY and settings.IMMIGRATION97_STRIPE_WEBHOOK_SECRET)


@never_cache
@require_GET
def pricing(request):
    orders = paid_passes(request.user) if request.user.is_authenticated else []
    access = AppSubscription.get_active_for_user(request.user, "prep") if request.user.is_authenticated else None
    return render(request, "canada_resume/journey/cad_pass.html", {
        "price": _price(request.user), "regular": REGULAR, "checkout_available": _configured(),
        "intro_deadline": _intro_deadline(), "ai_limit": settings.IMMIGRATION97_DAILY_AI_LIMIT,
        "orders": orders[:10], "access": access,
    })


def _stripe_session(session_id):
    import stripe

    return stripe.checkout.Session.retrieve(session_id, api_key=settings.IMMIGRATION97_STRIPE_SECRET_KEY)


@transaction.atomic
def _accept(session):
    product = session.get("metadata", {}).get("product")
    if product not in PASS_PRODUCTS:
        return False
    reference = session.get("client_reference_id")
    order = _orders().filter(reference=reference).first()
    if order is None or order.utilisateur_id is None:
        return False
    user = get_user_model().objects.select_for_update().get(pk=order.utilisateur_id)
    order = _orders().select_for_update().get(pk=order.pk)
    if (
        session.get("currency") != "cad" or session.get("mode") != "payment"
        or product != order.metadata.get("product")
        or session.get("metadata", {}).get("reference") != order.reference
        or not session.get("id") or (order.ref_operateur and order.ref_operateur != session["id"])
    ):
        return False
    if order.statut == "succes":
        return True
    if session.get("status") == "expired":
        order.statut = "expire"
        order.save(update_fields=["statut", "updated_at"])
        return True
    if (session.get("status") != "complete" or session.get("payment_status") != "paid"
            or session.get("amount_total") != int(order.montant * 100)):
        return False

    plan, _ = AppPlan.objects.get_or_create(slug=PASS, defaults={
        "app_key": "prep", "name": "Pass E-Shelle Canada · 30 jours",
        "level": "pro", "duration_days": 30, "is_active": False,
    })
    now = timezone.now()
    expiry = (AppSubscription.objects.filter(user=user, plan__app_key="prep", plan__is_free=False,
                                              status="active", expires_at__gt=now)
              .order_by("-expires_at").values_list("expires_at", flat=True).first())
    AppSubscription.objects.create(user=user, plan=plan, payment_ref=order.reference,
                                   expires_at=(expiry or now) + timedelta(days=30), auto_renew=False)
    order.ref_operateur = session["id"]
    order.statut = "succes"
    order.save(update_fields=["ref_operateur", "statut", "updated_at"])
    return True


@login_required
@never_cache
@require_POST
def checkout(request):
    if not _configured():
        messages.error(request, "Le paiement par carte en dollars canadiens est momentanément indisponible.")
        return redirect("canada_journey:cad_pass")
    import stripe

    try:
        # Reconcile an earlier session before quoting the introductory price again.
        pending = _orders().filter(utilisateur=request.user, statut="en_attente", ref_operateur__gt="").first()
        if pending:
            prior = _stripe_session(pending.ref_operateur)
            if prior.get("status") != "open":
                _accept(prior)
        with transaction.atomic():
            user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
            order = _orders().filter(utilisateur=user, statut="en_attente").first()
            if order is None:
                order = Transaction.objects.create(
                    utilisateur=user, type_tx="abonnement", methode="carte", statut="en_attente",
                    devise="CAD", montant=_price(user), metadata={
                        "product": PASS,
                        "origin": request.build_absolute_uri("/").rstrip("/"),
                    },
                )
        if order.payment_link:
            return redirect(order.payment_link)
        origin = order.metadata["origin"]
        return_url = origin + reverse("canada_journey:cad_pass_return")
        session = stripe.checkout.Session.create(
            api_key=settings.IMMIGRATION97_STRIPE_SECRET_KEY, idempotency_key=order.reference,
            mode="payment", payment_method_types=["card"], adaptive_pricing={"enabled": False},
            client_reference_id=order.reference,
            metadata={"product": order.metadata["product"], "reference": order.reference},
            line_items=[{"quantity": 1, "price_data": {"currency": "cad",
                        "unit_amount": int(order.montant * 100),
                        "product_data": {"name": "E-Shelle Canada · Pass 30 jours"}}}],
            success_url=f"{return_url}?session_id={{CHECKOUT_SESSION_ID}}",
            cancel_url=origin + reverse("canada_journey:cad_pass"),
        )
        url = urlsplit(session.url or "")
        if url.scheme != "https" or url.netloc != "checkout.stripe.com":
            return HttpResponseBadRequest("Session de paiement invalide.")
        _orders().filter(pk=order.pk, statut="en_attente").update(ref_operateur=session.id, payment_link=session.url)
        return redirect(session.url)
    except stripe.StripeError:
        messages.error(request, "Le paiement est indisponible. Réessaie dans quelques instants.")
        return redirect("canada_journey:cad_pass")


@login_required
@never_cache
@require_GET
def payment_return(request):
    order = get_object_or_404(_orders(), utilisateur=request.user, ref_operateur=request.GET.get("session_id") or None)
    if _configured() and order.statut != "succes":
        import stripe

        try:
            _accept(_stripe_session(order.ref_operateur))
        except stripe.StripeError:
            pass
    order.refresh_from_db()
    if order.statut == "succes":
        messages.success(request, "Ton pass E-Shelle Canada est actif.")
    else:
        messages.info(request, "La confirmation du paiement est en cours.")
    return redirect("canada_journey:cad_pass")


@csrf_exempt
@require_POST
def webhook(request):
    if not _configured():
        return HttpResponse(status=503)
    import stripe

    try:
        event = stripe.Webhook.construct_event(request.body, request.headers.get("Stripe-Signature", ""),
                                               settings.IMMIGRATION97_STRIPE_WEBHOOK_SECRET)
    except (ValueError, stripe.SignatureVerificationError):
        return HttpResponseBadRequest()
    if event.type in {"checkout.session.completed", "checkout.session.async_payment_succeeded", "checkout.session.expired"}:
        session = event.data.object
        if session.get("metadata", {}).get("product") in PASS_PRODUCTS and not _accept(session):
            return HttpResponseBadRequest()
    return HttpResponse(status=200)
