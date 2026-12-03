from datetime import timedelta
from urllib.parse import urlsplit

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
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
        user=user, remind=True, status=SavedCanadaOpportunity.Status.SAVED,
        deadline__range=(today, today + timedelta(days=7)),
    ).order_by("deadline", "pk")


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
    url = urlsplit(source.url_apply)
    if url.scheme not in {"http", "https"} or not url.hostname or url.username is not None:
        messages.error(request, "Le lien de cette annonce est indisponible.")
    else:
        SavedCanadaOpportunity.objects.update_or_create(
            user=request.user, kind=kind, source_id=source_id,
            defaults={"title": source.title, "source_url": source.url_apply, "deadline": parse_deadline(source.deadline)},
        )
        messages.success(request, "Opportunité enregistrée dans votre suivi.")
    return redirect("immigration97:opportunities")


@login_required
@require_POST
def update_opportunity(request, pk):
    row = get_object_or_404(SavedCanadaOpportunity, user=request.user, pk=pk)
    status = request.POST.get("status")
    if status in SavedCanadaOpportunity.Status.values:
        row.status = status
        row.remind = request.POST.get("remind") == "on" and row.deadline is not None
        row.save(update_fields=["status", "remind", "updated_at"])
        messages.success(request, "Votre suivi a été mis à jour.")
    return redirect("immigration97:opportunities")
