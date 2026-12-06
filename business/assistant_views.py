import logging
from hashlib import sha256

from django import forms
from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.db import DatabaseError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from core.whatsapp import whatsapp_url
from whatsapp_commerce.offer_tracking import direct_catalogue_whatsapp_url, offer_connection, offer_whatsapp_url
from whatsapp_commerce.services import normalize_phone

from .customer_assistant import confirmed_empty_area, interpret_request, provider_is_primary, search_public_offers
from .locations import PROFILE_COUNTRY_CODES, country_code, country_label, market_country_choices
from .models import BusinessProfile
from .product_seo import offer_path
from .public_directory import published_providers
from .public_languages import localized_public_page


logger = logging.getLogger(__name__)

CURRENCIES = ("XAF", "XOF", "NGN", "GHS", "KES", "ZAR", "EUR", "USD", "CAD", "GBP")
DRAFT_SALT = "business.assisted-contact"
SECTORS_EN = {"resto": "Restaurants and catering", "auto": "Vehicles", "immobilier": "Real estate",
              "services": "Services and artisans", "boutique": "Shops", "market": "Classified listings",
              "pressing": "Laundry", "sante": "Health", "pharma": "Pharmacy", "formation": "Training",
              "edu": "Education", "transport": "Transport", "general": "Other"}


def _word(english, en, fr):
    return en if english else fr


class DiscoveryForm(forms.Form):
    question = forms.CharField(max_length=320)
    sector = forms.ChoiceField(required=False)
    country = forms.ChoiceField(required=False)
    city = forms.CharField(max_length=100, required=False)
    district = forms.CharField(max_length=120, required=False)
    budget = forms.DecimalField(max_digits=12, decimal_places=2, min_value=1, required=False)
    currency = forms.ChoiceField(choices=[("", "—"), *((code, code) for code in CURRENCIES)], required=False)

    def __init__(self, *args, english=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.english = english
        self.fields["sector"].choices = [("", _word(english, "All sectors", "Tous les secteurs")), *(
            (value, SECTORS_EN.get(value, label) if english else label) for value, label in BusinessProfile.Module.choices
        )]
        countries = market_country_choices(english=english)
        self.fields["country"].choices = [("", _word(english, "Any country", "Tous les pays")), *countries]
        for field, en, fr in (
            ("question", "What are you looking for?", "Que cherches-tu ?"), ("sector", "Sector", "Secteur"),
            ("country", "Country", "Pays"), ("city", "City", "Ville"), ("district", "Neighbourhood", "Quartier"),
            ("budget", "Maximum budget", "Budget maximum"), ("currency", "Currency", "Devise"),
        ):
            self.fields[field].label = _word(english, en, fr)
        self.fields["question"].widget.attrs["placeholder"] = _word(
            english, "A caterer for 30 people in Yaba, Nigeria", "Un traiteur pour 30 personnes à Yaba, Nigeria",
        )

    def clean(self):
        values = super().clean()
        if values.get("budget") is not None and not values.get("currency"):
            self.add_error("currency", _word(self.english, "Choose a currency for the budget.", "Choisis la devise du budget."))
        return values


def _style_fields(fields):
    for field in fields.values():
        field.widget.attrs["class"] = "form-select" if isinstance(field.widget, forms.Select) else "form-control"


def _can_parse_with_ai(request, question):
    # Identical requests within a short interval still get database results.
    peer = request.META.get("REMOTE_ADDR", "")
    client = request.headers.get("X-Real-IP", peer) if peer in {"", "127.0.0.1", "::1"} else peer
    key = f"user:{request.user.pk}" if request.user.is_authenticated else f"visitor:{client}"
    bucket = sha256(str(key).encode()).hexdigest()
    return bool(question) and cache.add(f"business:discovery:{bucket}", True, timeout=8)


@never_cache
@require_http_methods(["GET", "POST"])
def discover(request):
    english = request.LANGUAGE_CODE == "en"
    initial = {field: request.GET.get(field, "")[:120] for field in ("sector", "country", "city", "district")}
    chosen_country = country_code(initial["country"])
    initial["country"] = chosen_country if chosen_country in PROFILE_COUNTRY_CODES else ""
    initial["question"] = request.GET.get("question", "")[:320]
    form = DiscoveryForm(request.POST if request.method == "POST" else None, initial=initial, english=english)
    location = [str(form[field].value() or "").strip()[:120] for field in ("country", "city", "district")]
    location[0] = country_label(location[0])
    selected_location = ", ".join(value for value in location[1:] + location[:1] if value)
    if selected_location:
        form.fields["question"].widget.attrs["placeholder"] = _word(
            english, "e.g. Gas delivery to my home", "Ex. Livraison de gaz à domicile",
        )
    context = {"form": form, "selected_location": selected_location}
    if form.is_valid():
        values = form.cleaned_data
        try:
            criteria = interpret_request(values, use_ai=_can_parse_with_ai(request, values["question"]))
            offers, providers = search_public_offers(criteria)
            empty_area = not (offers or providers) and confirmed_empty_area(criteria)
        except (DatabaseError, RuntimeError):
            logger.exception("Assisted search failed")
            context["search_error"] = True
            return render(request, "business/discovery_assistant.html", context, status=503)
        context.update(searched=True, offers=offers, providers=providers, criteria=criteria,
                       matched_country=country_label(criteria.country), empty_area=empty_area)
        groups = [
            {"label": _word(english, "Published offers", "Offres publiées"), "rows": offers, "is_offer": True},
            {"label": _word(english, "Providers", "Prestataires"), "rows": providers, "is_offer": False},
        ]
        context["result_groups"] = list(reversed(groups)) if provider_is_primary(criteria, providers) else groups
    return render(request, "business/discovery_assistant.html", context)


class ContactDraftForm(forms.Form):
    intent = forms.ChoiceField()
    details = forms.CharField(max_length=550, widget=forms.Textarea(attrs={"rows": 4}))
    quantity = forms.IntegerField(min_value=1, max_value=9999, required=False)
    location = forms.CharField(max_length=120, required=False)
    date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    budget = forms.CharField(max_length=60, required=False)

    def __init__(self, *args, english=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["intent"].choices = (
            ("quote", _word(english, "Get a quote", "Demander un devis")),
            ("order", _word(english, "Ask to order", "Faire une demande de commande")),
        )
        for field, en, fr in (
            ("intent", "Request type", "Type de demande"), ("details", "What do you need?", "Que souhaites-tu ?"),
            ("quantity", "Quantity or number of people", "Quantité ou nombre de personnes"),
            ("location", "Delivery city or neighbourhood", "Ville ou quartier de livraison"),
            ("date", "Preferred date", "Date souhaitée"), ("budget", "Budget and currency", "Budget et devise"),
        ):
            self.fields[field].label = _word(english, en, fr)
        _style_fields(self.fields)


def _draft_text(form, business, item, english):
    data = form.cleaned_data
    if data["intent"] == "order":
        opening = _word(english, "I'd like to ask about ordering", "Je souhaite passer commande auprès de")
    else:
        opening = _word(english, "Could I get a quote from", "Puis-je obtenir un devis auprès de")
    lines = [f"{_word(english, 'Hello', 'Bonjour')}, {opening} {business.display_name}."]
    if item:
        lines.append(f"{_word(english, 'Offer', 'Offre')} · {item.display_title}")
    for field in ("details", "quantity", "location", "date", "budget"):
        if data[field]:
            lines.append(f"{form.fields[field].label} · {data[field]}")
    path = offer_path(business.public_slug, item.pk) if item else business.get_absolute_url()
    lines.append(settings.SITE_URL.rstrip("/") + path)
    return "\n".join(lines)


@never_cache
@require_http_methods(["GET", "POST"])
@localized_public_page
def contact_draft(request, public_slug, item_id=None):
    business = get_object_or_404(published_providers(), public_slug=public_slug)
    item = get_object_or_404(business.catalog_items.filter(is_active=True), pk=item_id) if item_id else None
    connection = offer_connection(business)
    number = normalize_phone(connection.display_phone_number).lstrip("+") if connection else business.clean_whatsapp_number
    if not number:
        raise Http404
    english = request.LANGUAGE_CODE == "en"
    token = request.POST.get("preview_token") if request.method == "POST" else None
    if token:
        try:
            pk, offer_id, message = signing.loads(token, salt=DRAFT_SALT, max_age=900)
        except signing.BadSignature as error:
            raise Http404 from error
        if (pk, offer_id) != (business.pk, item_id):
            raise Http404
        if connection and item:
            url = offer_whatsapp_url(request, connection, item=item, message=message)
        elif item:
            url = direct_catalogue_whatsapp_url(request, business, item, message)
        else:
            url = whatsapp_url(message, number)
        return redirect(url)
    form = ContactDraftForm(request.POST if request.method == "POST" else None, english=english)
    context = {"form": form, "business": business, "item": item,
               "back_url": offer_path(public_slug, item_id) if item else business.get_absolute_url()}
    if form.is_valid():
        draft = _draft_text(form, business, item, english)
        context.update(draft=draft, preview_token=signing.dumps((business.pk, item_id, draft), salt=DRAFT_SALT))
    return render(request, "business/contact_assistant.html", context)
