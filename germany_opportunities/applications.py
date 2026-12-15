from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .availability import available_offers
from .models import AusbildungOffer, GermanyApplication, UserOpportunityBookmark


class ApplicationForm(forms.ModelForm):
    class Meta:
        model = GermanyApplication
        fields = ("kind", "title", "organization", "status", "deadline", "follow_up", "next_action", "notes")
        labels = {
            "kind": "Type de candidature",
            "title": "Poste ou formation",
            "organization": "Employeur ou établissement",
            "status": "Statut",
            "deadline": "Date limite de candidature",
            "follow_up": "Date de la prochaine action",
            "next_action": "Prochaine action",
            "notes": "Notes personnelles",
        }
        widgets = {
            "deadline": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "follow_up": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "notes": forms.Textarea(attrs={"rows": 4}),
        }


@never_cache
@login_required
@require_safe
def dashboard(request):
    applications = GermanyApplication.objects.filter(user=request.user)
    status = request.GET.get("statut", "")
    if status not in GermanyApplication.Status.values:
        status = ""
    page = Paginator(applications.filter(status=status) if status else applications, 15).get_page(request.GET.get("page"))

    open_applications = applications.exclude(status__in=[GermanyApplication.Status.ACCEPTED, GermanyApplication.Status.CLOSED])
    deadlines = open_applications.filter(status=GermanyApplication.Status.PREPARING, deadline__isnull=False)
    follow_ups = open_applications.filter(follow_up__isnull=False)
    reminders = [
        (item.deadline, "Date limite de candidature", item)
        for item in deadlines.order_by("deadline", "pk")[:6]
    ] + [
        (item.follow_up, item.next_action or "Relancer ou vérifier la candidature", item)
        for item in follow_ups.order_by("follow_up", "pk")[:6]
    ]
    reminders.sort(key=lambda reminder: reminder[0])

    available_ids = set(available_offers().filter(
        pk__in=[item.offer_id for item in page if item.offer_id],
    ).values_list("pk", flat=True))
    favorites = UserOpportunityBookmark.objects.filter(user=request.user, offer__isnull=False).exclude(
        offer_id__in=applications.filter(offer__isnull=False).values("offer_id"),
    ).select_related("offer")
    favorites_page = Paginator(favorites, 8).get_page(request.GET.get("favoris"))
    return render(request, "germany_opportunities/applications.html", {
        "page_obj": page,
        "statuses": GermanyApplication.Status.choices,
        "status": status,
        "today": timezone.localdate(),
        "reminders": reminders[:6],
        "favorites_page": favorites_page,
        "available_ids": available_ids,
    })


@never_cache
@login_required
@require_http_methods(["GET", "HEAD", "POST"])
def edit(request, pk=None):
    application = None
    if pk is not None:
        application = get_object_or_404(GermanyApplication, user=request.user, pk=pk)
    kind = request.GET.get("type")
    initial = {"kind": kind} if application is None and kind in GermanyApplication.Kind.values else {}
    form = ApplicationForm(request.POST if request.method == "POST" else None, instance=application, initial=initial)
    if request.method == "POST" and form.is_valid():
        item = form.save(commit=False)
        item.user = request.user
        item.save()
        messages.success(request, "Votre candidature a été enregistrée.")
        return redirect("allemagne_applications")
    return render(request, "germany_opportunities/application_form.html", {"form": form, "application": application})


@never_cache
@login_required
@require_POST
def track_offer(request, pk):
    bookmark = UserOpportunityBookmark.objects.filter(user=request.user, offer_id=pk).first()
    with transaction.atomic():
        offers = AusbildungOffer.objects.all() if bookmark else available_offers()
        offer = get_object_or_404(offers.select_for_update(), pk=pk)
        application, created = GermanyApplication.objects.get_or_create(user=request.user, offer=offer, defaults={
            "kind": GermanyApplication.Kind.TRAINING,
            "title": offer.title,
            "organization": offer.company,
            "status": GermanyApplication.Status.SENT if bookmark and bookmark.applied else GermanyApplication.Status.PREPARING,
            "notes": bookmark.notes[:2000] if bookmark else "",
        })
    if created:
        messages.success(request, "L’offre a été ajoutée à vos candidatures.")
    return redirect("allemagne_application_edit", pk=application.pk)


@never_cache
@login_required
@require_POST
def delete(request, pk):
    application = get_object_or_404(GermanyApplication, user=request.user, pk=pk)
    application.delete()
    messages.success(request, "La candidature a été supprimée.")
    return redirect("allemagne_applications")
