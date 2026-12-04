from datetime import timedelta
from urllib.parse import urlsplit

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from jobs.canada_validation import parse_deadline
from jobs.models import CanadaJobOffer, CanadaScholarship, CanadaVisitorOpportunity

from .models import SavedCanadaOpportunity


SOURCES = {
    SavedCanadaOpportunity.Kind.JOB: CanadaJobOffer,
    SavedCanadaOpportunity.Kind.SCHOLARSHIP: CanadaScholarship,
    SavedCanadaOpportunity.Kind.EVENT: CanadaVisitorOpportunity,
}


def upcoming_opportunities(user):
    today = timezone.localdate()
    return SavedCanadaOpportunity.objects.filter(
        Q(remind=True, status=SavedCanadaOpportunity.Status.SAVED, deadline__range=(today, today + timedelta(days=7)))
        | Q(kind=SavedCanadaOpportunity.Kind.JOB, status__in=("applied", "interview"),
            follow_up_on__lte=today + timedelta(days=7)),
        user=user,
    ).order_by("follow_up_on", "deadline", "pk")


def record_opportunity(user, kind, source):
    try:
        url = urlsplit(source.url_apply)
    except ValueError:
        return None
    if url.scheme not in {"http", "https"} or not url.hostname or url.username is not None:
        return None
    row, _ = SavedCanadaOpportunity.objects.update_or_create(
        user=user, kind=kind, source_id=source.pk,
        defaults={"title": source.title, "source_url": source.url_apply, "deadline": parse_deadline(source.deadline)},
    )
    return row


@login_required
@never_cache
@require_GET
def tracking(request):
    rows = SavedCanadaOpportunity.objects.filter(user=request.user)
    return render(request, "canada_resume/journey/opportunities.html", {
        "rows": rows, "choices": SavedCanadaOpportunity.Status.choices,
        "today": timezone.localdate(), "reminders": upcoming_opportunities(request.user),
        "job_ids": set(CanadaJobOffer.objects.filter(
            pk__in=rows.filter(kind=SavedCanadaOpportunity.Kind.JOB).values("source_id"), is_active=True,
        ).values_list("pk", flat=True)),
    })


@login_required
@require_POST
def save_opportunity(request, kind, source_id):
    model = SOURCES.get(kind)
    if model is None:
        raise Http404
    source = get_object_or_404(model, pk=source_id, is_active=True)
    if record_opportunity(request.user, kind, source) is None:
        messages.error(request, "Le lien de cette annonce est indisponible.")
    else:
        messages.success(request, "Opportunité enregistrée dans votre suivi.")
    return redirect("canada_journey:opportunities")


@login_required
@require_POST
def update_opportunity(request, pk):
    row = get_object_or_404(SavedCanadaOpportunity, user=request.user, pk=pk)
    status = request.POST.get("status")
    if status in SavedCanadaOpportunity.Status.values and (status != "interview" or row.kind == "job"):
        if row.kind == "job" and status in {"applied", "interview"}:
            if "follow_up_on" in request.POST:
                raw_date = request.POST.get("follow_up_on", "").strip()
                try:
                    follow_up = parse_date(raw_date) if raw_date else None
                except ValueError:
                    follow_up = None
                if raw_date and follow_up is None:
                    messages.error(request, "La date de relance est invalide.")
                    return redirect("canada_journey:opportunities")
                row.follow_up_on = follow_up
        else:
            row.follow_up_on = None
        row.status = status
        row.remind = request.POST.get("remind") == "on" and row.deadline is not None
        row.save(update_fields=["status", "remind", "follow_up_on", "updated_at"])
        messages.success(request, "Votre suivi a été mis à jour.")
    return redirect("canada_journey:opportunities")
