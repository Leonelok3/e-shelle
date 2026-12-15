"""Operational checks and publishable figures for a WhatsApp call pilot."""

from datetime import timedelta

from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_date

from salonhub.bookings.models import Appointment

from .models import BusinessWhatsAppBooking, BusinessWhatsAppVoiceCall, BusinessWhatsAppVoiceProfile
from .order_operations import orders_for_business, paid_orders


Call = BusinessWhatsAppVoiceCall
PILOT_DAYS = 7


def recent_calls(connection, now=None):
    since = (now or timezone.now()) - timedelta(days=PILOT_DAYS)
    return Call.objects.filter(
        connection=connection, phone_number_id=connection.phone_number_id, waba_id=connection.waba_id,
        created_at__gte=since, browser_outgoing=False,
    )


def calls_to_review(connection):
    return recent_calls(connection).filter(pilot_language="", follow_up_closed_at__isnull=True).filter(
        Q(status=Call.Status.FAILED) | Q(status=Call.Status.ENDED, answered_at__isnull=True)
        | (~Q(follow_up_kind="") & Q(status=Call.Status.ENDED)),
    )


def publish_snapshot(profile):
    """Freeze a dated summary while the business has given permission."""
    connection, now = profile.connection, timezone.now()
    business = connection.business
    if not profile.publication_consent_at or not business.is_published:
        return False
    since = now - timedelta(days=PILOT_DAYS)
    calls = recent_calls(connection, now).filter(created_at__lte=now)
    verified = calls.filter(status=Call.Status.ENDED, answered_at__isnull=False).exclude(pilot_language="")
    languages = set(verified.values_list("pilot_language", flat=True))
    if not languages:
        return False
    paid = paid_orders(orders_for_business(business)).filter(
        confirmed_at__range=(since, now),
    ).exclude(boutique_order__statut__in=["annulee", "remboursee"])
    bookings = BusinessWhatsAppBooking.objects.filter(
        contact__business=business, appointment__created_at__range=(since, now),
        appointment__status__in=[Appointment.Status.CONFIRMED, Appointment.Status.DONE],
    )
    snapshot = {
        "start": timezone.localtime(since).date().isoformat(),
        "end": timezone.localtime(now).date().isoformat(),
        "languages": [code for code in Call.PilotLanguage.values if code in languages],
        "calls": calls.filter(answered_at__isnull=False, pilot_language="").count(),
        "orders": paid.count(),
        "bookings": bookings.count(),
    }
    # Revoking consent while staff calculates the figures must win.
    return bool(BusinessWhatsAppVoiceProfile.objects.filter(
        pk=profile.pk, publication_consent_at=profile.publication_consent_at,
    ).update(public_results=snapshot))


def public_snapshots():
    profiles = BusinessWhatsAppVoiceProfile.objects.filter(
        publication_consent_at__isnull=False,
    ).exclude(public_results={}).select_related("connection__business").order_by("-pk")
    results = []
    for profile in profiles.iterator():
        business = profile.connection.business
        if business.is_published:
            results.append({
                **profile.public_results, "business": business,
                "start": parse_date(profile.public_results["start"]),
                "end": parse_date(profile.public_results["end"]),
            })
            if len(results) == 6:
                break
    return results
