import re
from datetime import date, timedelta
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import Avg, Count, F, Q
from django.utils import timezone

from .hospitality_models import StayRequest


def stays_holding(unit):
    return unit.requests.filter(
        Q(status=StayRequest.Status.CONFIRMED) | Q(status=StayRequest.Status.OFFER, deposit_amount__gt=0)
    )


def is_available(unit, arrival, departure, *, exclude_stay=None):
    overlaps = {"arrival__lt": departure, "departure__gt": arrival}
    holds = stays_holding(unit).filter(**overlaps)
    if exclude_stay:
        holds = holds.exclude(pk=exclude_stay)
    return not (holds.exists() or unit.calendar_blocks.filter(**overlaps).exists())


def activity_summary(profile):
    cutoff = timezone.now() - timedelta(days=30)
    recent = profile.requests.filter(created_at__gte=cutoff)
    summary = recent.aggregate(
        requests=Count("pk"),
        first_response=Avg(F("first_response_at") - F("created_at")),
    )
    confirmed = profile.requests.filter(status=StayRequest.Status.CONFIRMED, confirmed_at__gte=cutoff)
    summary["confirmed"] = confirmed.count()
    summary["nights"] = sum((departure - arrival).days for arrival, departure in confirmed.values_list("arrival", "departure"))
    duration = summary["first_response"]
    summary["response_minutes"] = max(0, round(duration.total_seconds() / 60)) if duration is not None else None
    return summary


def checkout_enabled(business_id):
    allowed = str(getattr(settings, "HOSPITALITY_CAMPAY_BUSINESS_IDS", "")).split(",")
    base = urlsplit(getattr(settings, "CAMPAY_PUBLIC_BASE_URL", ""))
    return (
        getattr(settings, "CAMPAY_MODE", "sandbox") == "production"
        and str(business_id) in {value.strip() for value in allowed}
        and base.scheme == "https"
        and bool(base.hostname)
    )


def verified_deposit(payment, amount):
    if payment is None or not amount or payment.montant != amount or payment.devise != "XAF" or payment.methode != "campay":
        return False
    verification = payment.metadata.get("campay", {})
    return (
        payment.statut in {"succes", "pending_awaiting_manual_validation"}
        and verification.get("mode") == "production"
        and verification.get("provider_status") == "SUCCESSFUL"
        and bool(verification.get("verified_at"))
    )


def latest_payment(stay):
    deposit = stay.payments.select_related("payment").order_by("-pk").first()
    return deposit.payment if deposit else None


def import_calendar_dates(content, today):
    """Read the all-day date intervals used for accommodation availability."""
    try:
        text = content.decode("utf-8-sig").replace("\r\n", "\n")
        text = re.sub(r"\n[ \t]", "", text).strip()
        if not text.startswith("BEGIN:VCALENDAR\n") or not text.endswith("\nEND:VCALENDAR"):
            raise ValueError
        events = re.findall(r"^BEGIN:VEVENT\n(.*?)\nEND:VEVENT$", text, re.MULTILINE | re.DOTALL)
        if len(events) > 2000 or len(events) != text.splitlines().count("BEGIN:VEVENT"):
            raise ValueError
        dates = set()
        for event in events:
            if re.search(r"^(?:RRULE|RDATE|RECURRENCE-ID)(?:;|:)", event, re.MULTILINE):
                raise ValueError
            if "STATUS:CANCELLED" in event.splitlines():
                continue
            start = re.search(r"^DTSTART(?:;VALUE=DATE)?:(\d{8})$", event, re.MULTILINE)
            end = re.search(r"^DTEND(?:;VALUE=DATE)?:(\d{8})$", event, re.MULTILINE)
            if not start or not end:
                raise ValueError
            arrival, departure = date.fromisoformat(start[1]), date.fromisoformat(end[1])
            if departure <= arrival:
                raise ValueError
            if departure > today:
                dates.add((arrival, departure))
        return sorted(dates)
    except (UnicodeError, ValueError) as exc:
        raise ValidationError("Importe un fichier iCalendar valide avec des séjours en journées entières.") from exc
