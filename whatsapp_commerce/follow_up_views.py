from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST
from salonhub.bookings.models import Appointment

from .checkout import payment_status
from .entitlements import require_whatsapp_entitlement
from .follow_ups import booking_cases, payment_cases, review_cases
from .models import (
    BusinessWhatsAppBooking, BusinessWhatsAppConnection, BusinessWhatsAppMessage, BusinessWhatsAppReplyJob,
    WhatsAppDraftOrder, WhatsAppQuote,
)
from .order_operations import orders_for_business, paid_orders
from .quote_reminders import due_reminders
from .views import _owned_business
from .voice_pilot import calls_to_review, recent_calls

CASE_TYPES = (
    ("paiements", "Paiements"),
    ("rendez-vous", "Rendez-vous"),
    ("conversations", "Conversations"),
)


@login_required
@require_GET
@never_cache
def today(request, business_id):
    business = _owned_business(request, business_id)
    connection = BusinessWhatsAppConnection.objects.filter(business=business).first()
    calls = calls_to_review(connection).select_related("contact", "whatsappquote") if connection else None
    context = {
        "business": business, "can_use_crm": require_whatsapp_entitlement(business, "can_use_crm"),
        "calls": list(calls.order_by("created_at", "pk")[:10]) if calls is not None else [],
        "call_count": calls.count() if calls is not None else 0,
    }
    if not context["can_use_crm"]:
        return render(request, "whatsapp_commerce/today.html", context)
    date = timezone.localdate()
    quotes = WhatsAppQuote.objects.filter(
        contact__business=business, contact__opted_out_at__isnull=True,
        status__in=[WhatsAppQuote.Status.DRAFT, WhatsAppQuote.Status.SENT, WhatsAppQuote.Status.REVIEW],
        valid_until__gte=date,
    )
    pending_appointments = BusinessWhatsAppBooking.objects.filter(
        contact__business=business, appointment__date__gte=date, appointment__status=Appointment.Status.PENDING,
    ).select_related("appointment").order_by("appointment__date", "appointment__time")
    orders = orders_for_business(business).filter(confirmed_at__date=date).exclude(
        boutique_order__statut__in=["annulee", "remboursee"],
    )
    return render(request, "whatsapp_commerce/today.html", {
        **context,
        "quote_count": quotes.count(), "booking_case_count": booking_cases(business).count(),
        "reminder_count": due_reminders(quotes).count(),
        "appointments": list(pending_appointments[:5]), "appointment_count": pending_appointments.count(),
        "orders": list(orders.order_by("-confirmed_at")[:5]), "order_count": orders.count(),
        "paid_count": paid_orders(orders).count(),
    })


@login_required
@require_POST
def close_voice_follow_up(request, business_id, call_id):
    business = _owned_business(request, business_id)
    connection = get_object_or_404(BusinessWhatsAppConnection, business=business)
    call = get_object_or_404(recent_calls(connection), pk=call_id)
    if not call.follow_up_closed_at and not calls_to_review(connection).filter(pk=call.pk).update(
        follow_up_closed_at=timezone.now(),
    ):
        call.refresh_from_db(fields=["follow_up_closed_at"])
        if not call.follow_up_closed_at:
            raise Http404
    return redirect("whatsapp_commerce:today", business_id=business.pk)


@login_required
@require_GET
@never_cache
def follow_up_list(request, business_id):
    business = _owned_business(request, business_id)
    if not require_whatsapp_entitlement(business, "can_use_crm"):
        return redirect("tarifs")
    groups = {
        "paiements": payment_cases(business).select_related(
            "contact", "catalog_item", "boutique_order", "payment_transaction",
        ).order_by("confirmed_at", "pk"),
        "rendez-vous": booking_cases(business).select_related(
            "message__contact", "follow_up_item", "follow_up_property", "follow_up_service", "follow_up_appointment",
        ).order_by("message__created_at", "pk"),
        "conversations": review_cases(business).select_related(
            "message__contact", "follow_up_item", "follow_up_property", "follow_up_order__boutique_order",
        ).order_by("message__created_at", "pk"),
    }
    tabs = [(kind, label, groups[kind].count()) for kind, label in CASE_TYPES]
    first_open = next((kind for kind, _, total in tabs if total), "paiements")
    selected = request.GET.get("type", "")
    if selected not in groups:
        selected = first_open
    page = Paginator(groups[selected], 25).get_page(request.GET.get("page"))
    if selected == "paiements":
        for order in page:
            payment = getattr(order, "payment_transaction", None)
            order.payment_display = payment_status(payment) if payment else "Transaction à vérifier"
    else:
        for case in page:
            related = case.message.contact.messages.filter(
                direction=BusinessWhatsAppMessage.Direction.INBOUND, is_activation_test=False,
                message_type__in=("text", "interactive", "button", "audio"),
                created_at__gte=case.message.created_at - timedelta(hours=24),
            ).exclude(body="")
            before = related.filter(pk__lt=case.message_id).order_by("-pk").values_list("body", flat=True)[:3]
            after = related.filter(pk__gt=case.message_id).order_by("-pk").values_list("body", flat=True)[:4]
            case.customer_details = [*reversed(before), case.message.body, *reversed(after)]
    return render(request, "whatsapp_commerce/follow_ups.html", {
        "business": business, "tabs": tabs, "selected": selected, "page": page,
    })


@login_required
@require_POST
def close_follow_up(request, business_id, kind, case_id):
    business = _owned_business(request, business_id)
    if not require_whatsapp_entitlement(business, "can_use_crm"):
        return redirect("tarifs")
    if kind == "paiements":
        owned = WhatsAppDraftOrder.objects.filter(business=business, contact__business=business, pk=case_id)
        remaining = payment_cases(business)
    elif kind in {"rendez-vous", "conversations"}:
        owned = BusinessWhatsAppReplyJob.objects.filter(
            connection__business=business, message__contact__business=business,
            pk=case_id, activation_code="", message__is_activation_test=False,
        )
        remaining = booking_cases(business) if kind == "rendez-vous" else review_cases(business)
    else:
        raise Http404
    if not owned.exists():
        raise Http404
    remaining.filter(pk=case_id).update(follow_up_closed_at=timezone.now())
    base = reverse("whatsapp_commerce:follow_up_list", args=[business.pk])
    return redirect(f"{base}?type={kind}")
