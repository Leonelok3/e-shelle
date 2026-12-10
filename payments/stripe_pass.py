"""Stripe card checkout for prepaid application access."""
from dataclasses import dataclass, field
from datetime import timedelta
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db import transaction
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone

from accounts.models import AppPlan, AppSubscription
from .models import Transaction


@dataclass(frozen=True)
class StripePass:
    product: str
    app_key: str
    currency: str
    name: str
    pricing_route: str
    return_route: str
    legacy_products: tuple = ()
    plan_defaults: dict = field(default_factory=dict)

    @property
    def products(self):
        return (self.product, *self.legacy_products)

    @property
    def available(self):
        return bool(settings.IMMIGRATION97_STRIPE_SECRET_KEY and settings.IMMIGRATION97_STRIPE_WEBHOOK_SECRET)

    def orders(self):
        return Transaction.objects.filter(methode="carte", devise=self.currency, metadata__product__in=self.products)

    def retrieve(self, session_id):
        import stripe

        return stripe.checkout.Session.retrieve(session_id, api_key=settings.IMMIGRATION97_STRIPE_SECRET_KEY)

    @transaction.atomic
    def accept(self, session):
        reference = session.get("client_reference_id")
        metadata = session.get("metadata") or {}
        order = self.orders().filter(reference=reference).first()
        if order is None or order.utilisateur_id is None:
            return False
        user = get_user_model().objects.select_for_update().filter(pk=order.utilisateur_id).first()
        if user is None:
            return False
        order = self.orders().select_for_update().get(pk=order.pk)
        session_id = session.get("id")
        if (
            session.get("currency") != self.currency.lower() or session.get("mode") != "payment"
            or metadata.get("product") != order.metadata.get("product") or metadata.get("reference") != order.reference
            or not session_id or (order.ref_operateur and order.ref_operateur != session_id)
        ):
            return False
        if session.get("status") == "expired":
            if order.statut != "succes":
                order.statut = "expire"
                order.save(update_fields=["statut", "updated_at"])
            return True
        if (session.get("status") != "complete" or session.get("payment_status") != "paid"
                or session.get("amount_total") != int(order.montant * 100)):
            return False
        if order.statut == "succes":
            return True

        if not self.grant(user, order):
            return False
        order.ref_operateur = session_id
        order.statut = "succes"
        order.save(update_fields=["ref_operateur", "statut", "updated_at"])
        return True

    def grant(self, user, order):
        plan, _ = AppPlan.objects.get_or_create(slug=self.product, defaults={
            "app_key": self.app_key, "name": self.name, "level": "pro", "duration_days": 30,
            "is_active": False, **self.plan_defaults,
        })
        now = timezone.now()
        expiry = AppSubscription.objects.filter(
            user=user, plan__app_key=self.app_key, plan__is_free=False, status="active", expires_at__gt=now,
        ).order_by("-expires_at").values_list("expires_at", flat=True).first()
        AppSubscription.objects.create(
            user=user, plan=plan, payment_ref=order.reference,
            expires_at=(expiry or now) + timedelta(days=30), auto_renew=False,
        )
        return True

    def checkout(self, request, quote, *, scope=None, route_kwargs=None):
        scope = scope or {}
        orders = self.orders().filter(**{f"metadata__{key}": value for key, value in scope.items()})
        pricing_url = reverse(self.pricing_route, kwargs=route_kwargs)
        if not self.available:
            messages.error(request, "Le paiement par carte est momentanément indisponible.")
            return redirect(pricing_url)
        import stripe

        try:
            pending = orders.filter(utilisateur=request.user, statut="en_attente").exclude(ref_operateur="").first()
            if pending:
                session = self.retrieve(pending.ref_operateur)
                if session.get("status") == "complete":
                    self.accept(session)
                    return redirect(reverse(self.return_route, kwargs=route_kwargs, query={"session_id": pending.ref_operateur}))
                if session.get("status") == "expired":
                    self.accept(session)
            with transaction.atomic():
                user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
                order = orders.filter(utilisateur=user, statut="en_attente").first()
                if order is None:
                    order = Transaction.objects.create(
                        utilisateur=user, type_tx="abonnement", methode="carte", statut="en_attente",
                        devise=self.currency, montant=quote(user), metadata={
                            **scope, "product": self.product, "origin": request.build_absolute_uri("/").rstrip("/"),
                        },
                    )
            if order.payment_link:
                return redirect(order.payment_link)
            origin = order.metadata["origin"]
            return_url = origin + reverse(self.return_route, kwargs=route_kwargs)
            session = stripe.checkout.Session.create(
                api_key=settings.IMMIGRATION97_STRIPE_SECRET_KEY, idempotency_key=order.reference,
                mode="payment", payment_method_types=["card"], adaptive_pricing={"enabled": False},
                client_reference_id=order.reference,
                metadata={"product": order.metadata["product"], "reference": order.reference},
                line_items=[{"quantity": 1, "price_data": {"currency": self.currency.lower(),
                            "unit_amount": int(order.montant * 100), "product_data": {"name": self.name}}}],
                success_url=f"{return_url}?session_id={{CHECKOUT_SESSION_ID}}",
                cancel_url=origin + pricing_url,
            )
            url = urlsplit(session.url or "")
            if url.scheme != "https" or url.netloc != "checkout.stripe.com":
                return HttpResponseBadRequest("Session de paiement invalide.")
            orders.filter(pk=order.pk, statut="en_attente").update(ref_operateur=session.id, payment_link=session.url)
            return redirect(session.url)
        except stripe.StripeError:
            messages.error(request, "Le paiement est indisponible. Réessaie dans quelques instants.")
            return redirect(pricing_url)

    def payment_return(self, request, *, scope=None, route_kwargs=None):
        scope = scope or {}
        orders = self.orders().filter(**{f"metadata__{key}": value for key, value in scope.items()})
        order = get_object_or_404(orders, utilisateur=request.user, ref_operateur=request.GET.get("session_id") or None)
        if self.available and order.statut != "succes":
            import stripe

            try:
                self.accept(self.retrieve(order.ref_operateur))
            except stripe.StripeError:
                pass
        order.refresh_from_db()
        if order.statut == "succes":
            messages.success(request, "Ton pass est actif.")
        else:
            messages.info(request, "La confirmation du paiement est en cours.")
        return redirect(self.pricing_route, **(route_kwargs or {}))


def stripe_pass_webhook(request, *passes):
    if not settings.IMMIGRATION97_STRIPE_WEBHOOK_SECRET or not settings.IMMIGRATION97_STRIPE_SECRET_KEY:
        return HttpResponse(status=503)
    import stripe

    try:
        event = stripe.Webhook.construct_event(request.body, request.headers.get("Stripe-Signature", ""),
                                               settings.IMMIGRATION97_STRIPE_WEBHOOK_SECRET)
    except (ValueError, stripe.SignatureVerificationError):
        return HttpResponseBadRequest()
    if event.type in {"checkout.session.completed", "checkout.session.async_payment_succeeded", "checkout.session.expired"}:
        session = event.data.object
        product = (session.get("metadata") or {}).get("product")
        for offer in passes:
            if product in offer.products and not offer.accept(session):
                return HttpResponseBadRequest()
    return HttpResponse(status=200)
