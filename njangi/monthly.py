import csv
from datetime import date

from dateutil.relativedelta import relativedelta
from django.db.models import F, Sum
from django.http import HttpResponse
from django.utils import timezone

from .models import Contribution, StatementReview


def month_start(value):
    try:
        start = date.fromisoformat(f"{value}-01")
        if date.min < start and start.year < date.max.year:
            return start
    except ValueError:
        pass
    return timezone.localdate().replace(day=1)


def monthly_summary(group, start):
    end = start + relativedelta(months=1)
    sessions = group.sessions.filter(date__gte=start, date__lt=end).exclude(status="cancelled").order_by("date", "pk")
    contributions = Contribution.objects.filter(
        session__in=sessions.values("pk"), membership__group=group,
    )
    confirmed = contributions.filter(session__status__in=("in_progress", "completed"))
    received_by_session = dict(confirmed.values("session_id").order_by().annotate(
        received=Sum("amount_paid"),
    ).values_list("session_id", "received"))
    outstanding = confirmed.filter(session__status="completed", amount_due__gt=F("amount_paid")).exclude(status="excused")
    due_by_member = list(outstanding.values("membership__user__first_name", "membership__user__last_name", "membership__user__username").annotate(
        balance=Sum(F("amount_due") - F("amount_paid")),
    ).order_by("-balance", "membership__user__username")[:10])
    pending_reviews = StatementReview.objects.filter(
        statement__session__in=sessions.values("pk"), statement__membership__group=group, answered_at__isnull=True,
    ).count()
    today = timezone.localdate()
    next_session = group.sessions.filter(status="in_progress").order_by("date", "pk").first()
    if next_session is None:
        next_session = group.sessions.filter(status="planned", date__gte=today).order_by("date", "pk").first()
    return {
        "period": start,
        "month_value": start.strftime("%Y-%m"),
        "previous_month": (start - relativedelta(months=1)).strftime("%Y-%m"),
        "next_month": end.strftime("%Y-%m"),
        "session_rows": [(session, received_by_session.get(session.pk, 0)) for session in sessions],
        "received": sum(received_by_session.values()),
        "outstanding": outstanding.aggregate(total=Sum(F("amount_due") - F("amount_paid"), default=0))["total"],
        "due_by_member": due_by_member,
        "pending_reviews": pending_reviews,
        "next_session": next_session,
    }


def monthly_csv(summary):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response.headers["Content-Disposition"] = f'attachment; filename="njangi-{summary["month_value"]}.csv"'
    response.write("\ufeff")
    writer = csv.writer(response, delimiter=";")
    writer.writerow(["Date", "Séance", "Statut", "Cotisations enregistrées (FCFA)"])
    for session, received in summary["session_rows"]:
        writer.writerow([session.date.isoformat(), session.session_number, session.get_status_display(), received])
    writer.writerow([])
    writer.writerow(["Total enregistré (FCFA)", summary["received"]])
    writer.writerow(["Reste dû sur les séances clôturées (FCFA)", summary["outstanding"]])
    writer.writerow(["Vérifications de relevés à traiter", summary["pending_reviews"]])
    return response
