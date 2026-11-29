from datetime import datetime, time, timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .editorial import owned_briefs, seed_channels
from .models import Channel, EditorialBrief
from .offers import current_offer
from .opportunities import check_opportunity


SLOTS = (
    ("offre", "Offre", time(9), "Présente l’offre et indique comment en profiter."),
    ("demo", "Démonstration", time(12), "Montre l’offre ou la prestation en action."),
    ("rappel", "Relance", time(16), "Rappelle le bénéfice principal et donne une action simple."),
)
RHYTHMS = {"mon": ((0, 2, 4), "Lundi, mercredi et vendredi"), "tue": ((1, 3, 5), "Mardi, jeudi et samedi")}


class WeeklyForm(forms.Form):
    starts_on = forms.DateField(label="Lundi de la semaine", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    rhythm = forms.ChoiceField(label="Rythme", choices=[(key, label) for key, (_, label) in RHYTHMS.items()])
    offre = forms.ChoiceField(label="Réseau pour l’offre à 09 h", choices=Channel.choices)
    demo = forms.ChoiceField(label="Réseau pour la démonstration à 12 h", choices=Channel.choices)
    rappel = forms.ChoiceField(label="Réseau pour la relance à 16 h", choices=Channel.choices)

    def clean_starts_on(self):
        day = self.cleaned_data["starts_on"]
        if day.weekday() != 0:
            raise forms.ValidationError("Choisis le lundi de la semaine à préparer.")
        if not 2 <= day.year <= 9998:
            raise forms.ValidationError("Cette date est hors du calendrier.")
        return day


def build_week(source, values):
    offsets = RHYTHMS[values["rhythm"]][0]
    created = 0
    for (slot, label, clock, objective), offset in zip(SLOTS, offsets):
        date = values["starts_on"] + timedelta(days=offset)
        scheduled = timezone.make_aware(datetime.combine(date, clock))
        brief, is_new = EditorialBrief.objects.get_or_create(
            weekly_source=source, week_start=values["starts_on"], week_slot=slot,
            defaults={
                "owner": source.owner, "business": source.business,
                "offer_kind": source.offer_kind, "offer_id": source.offer_id,
                "opportunity": source.opportunity,
                "title": f"{label} · {source.title}"[:160], "objective": objective, "audience": source.audience,
                "message": source.message, "target_url": source.target_url, "call_to_action": source.call_to_action,
            },
        )
        if is_new:
            seed_channels(brief, (values[slot],))
            post = brief.posts.get(channel=values[slot], version="A")
            post.scheduled_at = scheduled
            post.save(update_fields=["scheduled_at", "updated_at"])
            created += 1
    return created


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def week(request, pk):
    source = get_object_or_404(owned_briefs(request), pk=pk)
    today = timezone.localdate()
    monday = today + timedelta(days=7 - today.weekday())
    form = WeeklyForm(
        request.POST if request.method == "POST" else None,
        initial={"starts_on": monday, "offre": Channel.FACEBOOK, "demo": Channel.INSTAGRAM, "rappel": Channel.WHATSAPP},
    )
    if request.method == "POST" and form.is_valid():
        values = form.cleaned_data
        offsets = RHYTHMS[values["rhythm"]][0]
        date = values["starts_on"] + timedelta(days=offsets[0])
        last_day = values["starts_on"] + timedelta(days=offsets[-1])
        last_slot = timezone.make_aware(datetime.combine(last_day, SLOTS[-1][2]))
        with transaction.atomic():
            source = get_object_or_404(owned_briefs(request).select_for_update(), pk=pk)
            created_week = source.weekly_briefs.filter(week_start=values["starts_on"]).exists()
            offer = current_offer(source)
            if created_week:
                messages.info(request, "Ce brief a déjà un programme pour cette semaine.")
            elif timezone.make_aware(datetime.combine(date, SLOTS[0][2])) <= timezone.now():
                form.add_error("starts_on", "Le premier créneau doit être dans le futur.")
            elif source.offer_id and not offer:
                form.add_error(None, "L’offre de ce brief doit être publiée avant de préparer une semaine.")
            elif warning := check_opportunity(offer, source.opportunity, last_slot):
                form.add_error(None, warning)
            else:
                created = build_week(source, values)
                messages.success(request, f"{created} brouillons datés sont à relire dans le planning.")
        if not form.errors:
            return redirect(reverse("social_studio:index", query={"vue": "semaine", "date": values["starts_on"]}))
    return render(request, "social_studio/week.html", {
        "brief": source, "form": form, "studio_timezone": timezone.get_current_timezone_name(),
    })
