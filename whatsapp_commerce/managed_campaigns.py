from uuid import uuid4

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from business.models import BusinessCatalogItem
from business.services import get_audience_for_campaign

from .business_campaigns import MAX_CAMPAIGN_RECIPIENTS, _active_connection, _owned_business
from .campaign_market import audience_for_market, country_choices
from .models import ManagedCampaignRequest


class ManagedCampaignForm(forms.ModelForm):
    country = forms.ChoiceField(label=gettext_lazy("Pays du marché ciblé"))
    daily_target = forms.IntegerField(label=gettext_lazy("Objectif de contacts par jour"), min_value=1, max_value=100000)
    submission_key = forms.UUIDField(widget=forms.HiddenInput)

    class Meta:
        model = ManagedCampaignRequest
        fields = ("catalogue_item", "offer_name", "offer_url", "country", "language", "objective", "daily_target", "brief")
        labels = {
            "catalogue_item": gettext_lazy("Offre de votre catalogue (facultatif)"),
            "offer_name": gettext_lazy("Nom du produit ou service"),
            "offer_url": gettext_lazy("Lien public vers l’offre (facultatif)"),
            "language": gettext_lazy("Langue de la campagne"),
            "objective": gettext_lazy("Résultat recherché"),
            "brief": gettext_lazy("Prix, zone de livraison ou précisions (facultatif)"),
        }
        widgets = {"brief": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, business, locale, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["catalogue_item"].queryset = BusinessCatalogItem.objects.filter(business=business, is_active=True)
        self.fields["offer_name"].required = False
        self.fields["country"].choices = [("", "---------"), *country_choices(locale)]

    def clean(self):
        data = super().clean()
        if not data.get("offer_name") and "offer_name" not in self.errors:
            if data.get("catalogue_item"):
                data["offer_name"] = data["catalogue_item"].display_title
            elif "catalogue_item" not in self.errors:
                self.add_error("offer_name", _("Indiquez le nom de l’offre ou choisissez un article du catalogue."))
        if data.get("offer_url") and not data["offer_url"].startswith(("https://", "http://")):
            self.add_error("offer_url", _("Indiquez un lien HTTP ou HTTPS."))
        return data


def _capacity(business, data):
    consented = get_audience_for_campaign(business).filter(consented_at__isnull=False)
    audience = audience_for_market(business, data["country"], data["language"]).count()
    connection = _active_connection(business)
    raw_limit = connection.meta_messaging_limit if connection else ""
    raw_limit = raw_limit.removeprefix("TIER_")
    tiers = {"2K": 2000, "10K": 10000, "100K": 100000}
    meta_limit = int(raw_limit) if raw_limit.isascii() and raw_limit.isdecimal() else tiers.get(raw_limit)
    possible = None
    if meta_limit is not None or raw_limit == "UNLIMITED":
        limits = [audience, data["daily_target"], MAX_CAMPAIGN_RECIPIENTS]
        if meta_limit is not None:
            limits.append(meta_limit)
        possible = min(limits)
    return {
        "country": data["country"],
        "language": data["language"],
        "audience": audience,
        "total_consented": consented.count(),
        "meta_limit": meta_limit,
        "unlimited": raw_limit == "UNLIMITED",
        "last_sync": connection.last_meta_sync_at if connection else None,
        "batch_size": possible,
        "platform_limit": MAX_CAMPAIGN_RECIPIENTS,
    }


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def managed_campaigns(request, business_id):
    business = _owned_business(request, business_id)
    locale = "en" if getattr(request, "LANGUAGE_CODE", "fr").startswith("en") else "fr"
    form = ManagedCampaignForm(
        request.POST if request.method == "POST" else None,
        business=business,
        locale=locale,
        initial={"submission_key": uuid4(), "daily_target": 2000},
    )
    estimate = None
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        if request.POST.get("intent") == "submit":
            brief = form.save(commit=False)
            defaults = {
                field: getattr(brief, field)
                for field in form.Meta.fields
            }
            ManagedCampaignRequest.objects.get_or_create(
                business=business, submission_key=data["submission_key"],
                defaults={**defaults, "submitted_by": request.user},
            )
            messages.success(request, _("Votre demande est enregistrée. Vous trouverez ici la réponse de l’équipe."))
            return redirect("whatsapp_commerce:managed_campaigns", business_id=business.pk)
        estimate = _capacity(business, data)

    countries = dict(form.fields["country"].choices)
    requests = ManagedCampaignRequest.objects.filter(business=business).select_related("campaign")
    history = Paginator(requests, 10).get_page(request.GET.get("page"))
    for brief in history:
        brief.market_label = countries.get(brief.country, brief.country)
    return render(request, "whatsapp_commerce/managed_campaigns.html", {
        "business": business, "form": form, "estimate": estimate, "history": history,
    })
