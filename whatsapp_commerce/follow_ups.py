"""Open WhatsApp cases backed by messages, bookings and existing payment records."""

from datetime import timedelta

from django.db.models import Exists, F, OuterRef, Q
from django.utils import timezone

from .checkout import verified_order_payment
from .models import BusinessWhatsAppMessage, BusinessWhatsAppReplyJob, WhatsAppDraftOrder


def payment_cases(business):
    return WhatsAppDraftOrder.objects.filter(
        business=business, contact__business=business, status=WhatsAppDraftOrder.Status.CONFIRMED,
        boutique_order__isnull=False, follow_up_closed_at__isnull=True,
    ).exclude(boutique_order__statut="annulee").exclude(
        Q(payment_transaction__commande_id=F("boutique_order__pk"))
        & (verified_order_payment() | Q(payment_transaction__statut="rembourse"))
    )


def open_jobs(business):
    return BusinessWhatsAppReplyJob.objects.filter(
        connection__business=business, message__contact__business=business,
        activation_code="", message__is_activation_test=False, follow_up_closed_at__isnull=True,
        message__contact__opted_out_at__isnull=True,
    )


def review_cases(business):
    reviews = open_jobs(business).filter(status=BusinessWhatsAppReplyJob.Status.REVIEW, booking_help="")
    later_review = BusinessWhatsAppReplyJob.objects.filter(
        message__contact_id=OuterRef("message__contact_id"), connection_id=OuterRef("connection_id"),
        activation_code="", booking_help="", status=BusinessWhatsAppReplyJob.Status.REVIEW,
        message_id__gt=OuterRef("message_id"),
    )
    return reviews.filter(~Exists(later_review))


def booking_cases(business):
    return open_jobs(business).exclude(booking_help="")


def conversation_cases(business):
    return open_jobs(business).filter(
        Q(pk__in=review_cases(business).values("pk")) | ~Q(booking_help=""),
    )


def customer_context(case):
    """Return the trigger and nearby customer messages between open cases."""
    contact = case.message.contact
    neighbors = conversation_cases(contact.business).filter(connection_id=case.connection_id, message__contact=contact)
    before_case = neighbors.filter(message_id__lt=case.message_id).order_by("-message_id").values_list("message_id", flat=True).first()
    after_case = neighbors.filter(message_id__gt=case.message_id).order_by("message_id").values_list("message_id", flat=True).first()
    messages = contact.messages.filter(
        direction=BusinessWhatsAppMessage.Direction.INBOUND, is_activation_test=False,
        message_type__in=("text", "interactive", "button", "audio"),
        created_at__gte=case.message.created_at - timedelta(hours=24),
    ).exclude(body="")
    if before_case is not None:
        messages = messages.filter(pk__gt=before_case)
    if after_case is not None:
        messages = messages.filter(pk__lt=after_case)
    before = messages.filter(pk__lt=case.message_id).order_by("-pk")[:3]
    after = messages.filter(pk__gt=case.message_id).order_by("-pk")[:4]
    return [*reversed(before), case.message, *reversed(after)]


def close_booking_cases(contact, appointment, listing, *, reply_message_id):
    if reply_message_id is None:
        return
    subject = (
        Q(follow_up_property_id=listing.pk) if listing else
        Q(follow_up_property__isnull=True, follow_up_service_id=appointment.service_id, follow_up_service__isnull=False)
    )
    booking_cases(contact.business).filter(
        message__contact=contact, message_id__lt=reply_message_id,
    ).filter(
        Q(follow_up_appointment=appointment) | (Q(follow_up_appointment__isnull=True) & subject)
    ).update(follow_up_closed_at=timezone.now())
