"""Installable mobile workspace and public offer finder."""
from io import BytesIO
import re
from urllib.parse import urlencode

from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import Case, IntegerField, Q, Value, When
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe
from PIL import Image, ImageOps

from .locations import country_filter, directory_countries
from .product_seo import catalogue_price, offer_path
from .public_directory import discoverable_providers, published_catalogue_items


@require_safe
def manifest(request):
    return JsonResponse({
        "name": "E-Shelle · Mon activité", "short_name": "E-Shelle", "lang": "fr",
        "id": "/mobile/", "start_url": "/mobile/", "scope": "/", "display": "standalone",
        "background_color": "#091c19", "theme_color": "#102c26",
        "icons": [{"src": f"/mobile/icon-{size}.png", "sizes": f"{size}x{size}", "type": "image/png"}
                  for size in (192, 512)],
    }, content_type="application/manifest+json")


@require_safe
def icon(request, size):
    if size not in (192, 512):
        raise Http404
    with Image.open(settings.BASE_DIR / "static/img/logo.png") as source:
        image = ImageOps.pad(source.convert("RGB"), (size, size), color="#102c26")
        buf = BytesIO()
        image.save(buf, "PNG")
    return HttpResponse(buf.getvalue(), content_type="image/png")


@require_safe
def worker(request):
    # Only scoped navigations. Never cache sessions, conversations or financial data.
    return HttpResponse("""
self.addEventListener('fetch', event => {
  if(event.request.mode !== 'navigate' || event.request.method !== 'GET') return;
  event.respondWith(fetch(event.request).catch(() => new Response(
    '<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>E-Shelle</title><body style="background:#102c26;color:white;font:18px system-ui;padding:2rem"><h1>E-Shelle</h1><p>Connexion indisponible. Tes données restent sur le serveur.</p><a style="color:#9fffc9" href="/mobile/">Réessayer</a></body></html>',
    {headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store'}})));
});""", content_type="application/javascript", headers={"Cache-Control": "no-cache"})


@never_cache
@require_safe
def home(request):
    from .views import _provider_profiles
    profiles = _provider_profiles(request.user).order_by("name") if request.user.is_authenticated else []
    return render(request, "business/mobile.html", {"profiles": profiles})


@require_safe
def search(request):
    query = request.GET.get("q", "").strip()[:90]
    city = request.GET.get("city", "").strip()[:60]
    country = request.GET.get("country", "")[:3]
    currency = request.GET.get("currency", "XAF")
    currencies = ["XAF", "XOF", "EUR", "CAD", "USD"]
    if currency not in currencies:
        currency = "XAF"
    budget = request.GET.get("budget", "").strip()
    invalid = bool(budget and not re.fullmatch(r"[0-9]{1,10}", budget))
    providers = discoverable_providers()
    countries = directory_countries(providers)
    if country:
        providers = providers.filter(country_filter(country))
    if city:
        providers = providers.filter(city__icontains=city)
    offers = published_catalogue_items().filter(business__in=providers).exclude(stock_quantity=0)
    score = Value(0, output_field=IntegerField())
    aliases = {"cv": ["curriculum", "lebenslauf"], "job": ["emploi"], "boulot": ["emploi"],
               "tcf": ["tcf"], "formation": ["cours"], "cours": ["formation"]}
    for word in re.findall(r"\w+", query.lower())[:6]:
        if word in {"un", "une", "le", "la", "des", "de", "pour", "du", "en", "je", "cherche"}:
            continue
        title = Q(title__icontains=word) | Q(title_en__icontains=word)
        for synonym in aliases.get(word, []):
            title |= Q(title__icontains=synonym)
        category = Q(category__icontains=word) | Q(business__name__icontains=word)
        offers = offers.filter(title | category | Q(description__icontains=word) | Q(description_en__icontains=word))
        score += Case(When(title, then=Value(4)), When(category, then=Value(2)), default=Value(1))
    rows = offers.select_related("business").annotate(relevance=score).order_by("-relevance", "-pk")
    if invalid:
        rows = rows.none()
    if budget and not invalid:
        def matches(row):
            price = catalogue_price(row.price_label or row.price_label_en)
            return price and price[1] == currency and price[0] <= int(budget)
        ids = [item.pk for item in rows.select_related(None).only(
            "pk", "price_label", "price_label_en",
        ).iterator() if matches(item)]
        rows = rows.filter(pk__in=ids)
    page = Paginator(rows, 16).get_page(request.GET.get("page"))
    for item in page:
        item.link = offer_path(item.business.public_slug, item.pk)
    params = dict(q=query, city=city, country=country, currency=currency, budget=budget[:10])
    return render(request, "business/market.html", {
        **params, "params": urlencode(params), "currencies": currencies, "countries": countries,
        "page": page, "invalid": invalid, "providers": providers.filter(name__icontains=query)[:6] if query and not budget else [],
    })
