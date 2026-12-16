from datetime import timedelta
from itertools import islice

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from business.models import BusinessProfile
from whatsapp_commerce.bookings import HORIZON

from .editorial import seed_channels
from .models import Channel, EditorialBrief, SocialPost, Stage
from .offers import current_offer, find_offer, photo_urls, public_url
from .opportunities import RESTOCK, VISIT, check_opportunity, describe, discoveries, opportunity_key, read_token, token_for
from .reporting import activity


class DiscoveryForm(forms.Form):
    fiche = forms.ModelChoiceField(label="Fiche", required=False, queryset=BusinessProfile.objects.none(), empty_label="Toutes les fiches")
    jour = forms.DateField(label="Jour des rendez-vous", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))

    def __init__(self, *args, owner, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["fiche"].queryset = BusinessProfile.publicly_visible().filter(owner=owner).order_by("name")

    def clean_jour(self):
        day = self.cleaned_data["jour"]
        today = timezone.localdate()
        if day and not today <= day < today + timedelta(days=HORIZON):
            raise forms.ValidationError("Choisis une date dans les deux prochaines semaines.")
        return day


def recent_campaigns(owner):
    posts = SocialPost.objects.filter(brief__owner=owner, brief__opportunity_key__gt="")
    briefs = list(EditorialBrief.objects.filter(owner=owner, opportunity_key__gt="").annotate(
        has_publication=Exists(posts.filter(brief_id=OuterRef("pk")).with_stage().filter(display_stage=Stage.PUBLISHED)),
    ).order_by("-created_at", "-pk")[:12])
    if not briefs:
        return []
    since = min(brief.created_at for brief in briefs)
    posts = posts.filter(brief_id__in=[brief.pk for brief in briefs])
    records = activity(posts, since, timezone.now())
    by_brief = {}
    for post_id, brief_id in posts.values_list("pk", "brief_id"):
        totals = by_brief.setdefault(brief_id, {"bookings": 0, "paid": 0})
        row = records.get(post_id)
        if row:
            totals["bookings"] += row["bookings"]
            totals["paid"] += row["paid"]
    return [
        {
            "brief": brief,
            "warning": "" if brief.has_publication else check_opportunity(current_offer(brief), brief.opportunity),
            **by_brief.get(brief.pk, {"bookings": 0, "paid": 0}),
        }
        for brief in briefs
    ]


@login_required
@require_safe
@never_cache
def index(request):
    filters = request.GET.copy()
    private_profile = None
    selected = filters.get("fiche", "")
    if selected.isascii() and selected.isdecimal() and len(selected) <= 18:
        profile = BusinessProfile.objects.filter(owner=request.user, pk=int(selected)).first()
        if profile and not profile.is_published:
            private_profile = profile
            filters.pop("fiche")
    form = DiscoveryForm(filters, owner=request.user)
    today = timezone.localdate()
    cards = []
    offer_key = request.GET.get("offre", "")[:30]
    if form.is_valid() and not private_profile:
        day = form.cleaned_data["jour"]
        business = form.cleaned_data["fiche"]
        days = (day,) if day else [today + timedelta(days=offset) for offset in range(1, 8)]
        found = list(islice(discoveries(request.user, days, getattr(business, "pk", None), offer_key), 24))
        keys = [opportunity_key(payload) for _, payload in found]
        previous = {brief.opportunity_key: brief for brief in EditorialBrief.objects.filter(owner=request.user, opportunity_key__in=keys)}
        for (offer, payload), key in zip(found, keys):
            label, detail = describe(payload)
            cards.append({
                "offer": offer, "label": label, "detail": detail, "token": token_for(request.user, payload),
                "brief": previous.get(key), "photo": next(iter(photo_urls(offer)), ""),
            })
    return render(request, "social_studio/opportunities.html", {
        "private_profile": private_profile, "form": form, "cards": cards, "campaigns": recent_campaigns(request.user),
        "offer_key": offer_key, "studio_timezone": timezone.get_current_timezone_name(),
    })


@login_required
@require_POST
@never_cache
def prepare(request):
    try:
        payload = read_token(request.user, request.POST.get("opportunity", "")[:1024])
    except signing.BadSignature:
        messages.error(request, "Cette proposition a expiré. Actualise les opportunités pour en choisir une.")
        return redirect("social_studio:opportunities")
    offer = find_offer(request.user, payload["offer"])
    warning = check_opportunity(offer, payload)
    if warning:
        messages.error(request, warning)
        return redirect("social_studio:opportunities")
    label, detail = describe(payload)
    if payload["kind"] == RESTOCK:
        body = "De nouveau disponible. Écris-nous pour commander ou en savoir plus."
    else:
        action = "visite" if payload["kind"] == VISIT else "rendez-vous"
        body = f"Créneaux proposés le {detail}. Écris-nous pour réserver ton {action} selon les disponibilités."
    with transaction.atomic():
        brief, created = EditorialBrief.objects.get_or_create(
            owner=request.user, opportunity_key=opportunity_key(payload),
            defaults={
                "opportunity": payload, "business": offer.business, "offer_id": offer.pk, "offer_kind": offer.kind,
                "title": f"{label} · {offer.title}"[:160], "objective": label, "message": body,
                "target_url": public_url(offer.path),
            },
        )
        if created:
            seed_channels(brief, (Channel.FACEBOOK, Channel.INSTAGRAM, Channel.WHATSAPP))
            messages.success(request, "Campagne préparée. Relis les contenus et vérifie le prix avant diffusion.")
    return redirect("social_studio:brief", pk=brief.pk)
