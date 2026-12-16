from collections import defaultdict
from decimal import Decimal
from urllib.parse import urlencode

from django import forms
from django.conf import settings
from django.utils.translation import gettext_lazy as _
from django.core.paginator import InvalidPage, Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.text import Truncator
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from core.whatsapp import whatsapp_url
from whatsapp_commerce.catalog_messages import format_price

from .models import BusinessCatalogItem, BusinessProfile
from .locations import (
    PROFILE_COUNTRY_CODES, country_code, country_filter, country_label, directory_countries,
    market_country_choices, market_country_filter,
)
from .product_seo import catalogue_price, catalogue_price_label, json_ld, offer_path
from .restaurant_directory import public_whatsapp_number
from .sectors import SECTORS, public_sector_profiles, sector_directory_url


DIRECTORY_PAGE_SIZE = 24
DIRECTORY_COUNTRY_CODES = PROFILE_COUNTRY_CODES


def published_providers():
    return BusinessProfile.publicly_visible().exclude(public_slug="").exclude(public_slug__isnull=True)


def discoverable_providers():
    return published_providers().filter(market_country_filter())


def provider_card(profile):
    image = profile.promo_image or profile.logo
    return {
        "name": profile.display_name, "url": profile.get_absolute_url(),
        "description": profile.display_description, "module": profile.display_module,
        "location": profile.display_location, "image_url": image.url if image else "",
        "french_only_description": profile.french_only_description,
    }


def published_catalogue_items():
    return BusinessCatalogItem.objects.filter(is_active=True, business__in=published_providers())


def directory_path(page=1):
    return reverse("business:provider_directory_page", args=[page]) if page > 1 else reverse("business:provider_directory")


def country_directory_path(country, page=1):
    if page > 1:
        return reverse("business:provider_country_page", args=[country.lower(), page])
    return reverse("business:provider_country", args=[country.lower()])


def catalogue_path(slug, page=1):
    if page > 1:
        return reverse("business_public_catalogue_page", args=[slug, page])
    return reverse("business_public_catalogue", args=[slug])


def _render_directory(request, rows, page, path_for, business=None, order_url="", sector=None, directory_country=""):
    filters = {}
    countries = []
    published_countries = []
    filter_url = path_for(1)
    if business is None:
        filters = {
            field: request.GET.get(field, "").strip()[:limit]
            for field, limit in (("country", 100), ("city", 100), ("district", 120))
        }
        filters["country"] = directory_country or country_code(filters["country"])
        countries = market_country_choices(english=request.LANGUAGE_CODE == "en")
        if not sector and not directory_country:
            published_countries = directory_countries(rows)
        if filters["country"] and filters["country"] not in DIRECTORY_COUNTRY_CODES:
            rows = rows.none()
            filters["country"] = ""
        elif filters["country"]:
            rows = rows.filter(country_filter(filters["country"]))
        for field in ("city", "district"):
            if filters[field]:
                rows = rows.filter(**{f"{field}__iexact": filters[field]})
        original_path = path_for
        query = urlencode({field: value for field, value in filters.items() if value and not (directory_country and field == "country")})

        def path_for(number):
            path = original_path(number)
            separator = "&" if "?" in path else "?"
            return path + separator + query if query else path

    try:
        listing = Paginator(rows, DIRECTORY_PAGE_SIZE).page(page)
    except InvalidPage as error:
        raise Http404 from error
    entries = []
    for row in listing:
        if business:
            label = row.display_price_label
            entries.append({
                "share_item": row, "name": row.display_title, "url": offer_path(business.public_slug, row.pk),
                "description": row.display_description, "detail": catalogue_price_label(label, catalogue_price(label)),
                "image_url": row.image_url,
                "french_only_title": row.french_only_title, "french_only_description": row.french_only_description,
            })
        else:
            entries.append({**provider_card(row), "share_profile": row})
    context = {
        "business": business, "entries": entries, "page": listing, "canonical": settings.SITE_URL.rstrip("/") + path_for(listing.number),
        "previous": path_for(listing.previous_page_number()) if listing.has_previous() else "",
        "next": path_for(listing.next_page_number()) if listing.has_next() else "",
        "order_url": order_url,
        "sector": sector,
        "sector_application_url": reverse(sector.public_pages[0]) if sector and sector.public_pages else "",
        "filters": filters,
        "filter_url": filter_url,
        "countries": countries,
    }
    if business is not None:
        return render(request, "business/public_directory.html", context)
    context.update(_provider_directory_metadata(request, context, directory_country, published_countries))
    if directory_country:
        context["filter_url"] = directory_path()
    return render(request, "business/provider_directory.html", context)


def _provider_directory_metadata(request, context, directory_country, published_countries):
    from seo_agent.services import LocalSEOAgent

    english = request.LANGUAGE_CODE == "en"
    label = "Provider directory" if english else "Annuaire des prestataires"
    heading = label
    country = country_label(directory_country) if directory_country else ""
    sector = context["sector"]
    if country:
        heading = f"Providers in {country}" if english else f"Prestataires · {country}"
    elif sector:
        heading = f"{label} · {sector.label}"
    if country:
        description = (f"Explore public business profiles in {country}. Search by city or neighbourhood to find their offers and contact details."
                       if english else f"Découvre les entreprises et leurs offres · {country}. Cherche par ville ou quartier et consulte leurs coordonnées sur E-Shelle.")
    else:
        description = ("Find businesses and services in Africa and the diaspora. Search by country, city or neighbourhood and browse their offers."
                       if english else "Trouve des entreprises et services en Afrique et dans la diaspora. Cherche par pays, ville ou quartier et découvre leurs offres.")
    filtered = any(value for key, value in context["filters"].items() if not (directory_country and key == "country"))
    entries, page, canonical = context["entries"], context["page"], context["canonical"]
    indexable = bool(entries) and not filtered
    title = heading
    if not country and not sector:
        title += " · Africa and diaspora" if english else " · Afrique et diaspora"
    if page.number > 1:
        title += f" · Page {page.number}"
    base = settings.SITE_URL.rstrip("/")
    crumbs = [("E-Shelle", base + "/"), (label, base + directory_path())]
    if canonical != crumbs[-1][1]:
        crumbs.append((title, canonical))
    schema = ""
    if indexable:
        schema = json_ld({"@context": "https://schema.org", "@graph": [
            {"@type": "CollectionPage", "name": title, "url": canonical, "description": description,
             "inLanguage": "en" if english else "fr", "mainEntity": {
                 "@type": "ItemList", "numberOfItems": len(entries),
                 "itemListElement": [
                     {"@type": "ListItem", "position": position, "name": entry["name"], "url": base + entry["url"]}
                     for position, entry in enumerate(entries, start=1)
                 ],
             }},
            {"@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": position, "name": name, "item": url}
                for position, (name, url) in enumerate(crumbs, start=1)
            ]},
        ]})
    show_discovery = indexable and page.number == 1
    return {
        "heading": heading, "directory_label": label, "seo_title": title, "seo_description": Truncator(description).chars(160),
        "indexable": indexable, "directory_schema": schema, "directory_country": directory_country,
        "country_links": [(name, country_directory_path(code)) for code, name in published_countries] if show_discovery else [],
        "local_links": LocalSEOAgent().prioritized_pages(limit=8, country=directory_country, module=sector.module if sector else "")
        if show_discovery else [],
    }


@require_safe
def provider_directory(request, page=1):
    if page == 1 and request.resolver_match.url_name == "provider_directory_page":
        return redirect(directory_path() + ("?" + request.GET.urlencode() if request.GET else ""), permanent=True)
    return _render_directory(request, discoverable_providers().order_by("-pk"), page, directory_path)


@require_safe
def country_provider_directory(request, country, page=1):
    code = country.upper()
    if code not in DIRECTORY_COUNTRY_CODES or not published_providers().filter(country_filter(code)).exists():
        raise Http404
    if country != code.lower() or (page == 1 and request.resolver_match.url_name == "provider_country_page"):
        return redirect(country_directory_path(code, page) + ("?" + request.GET.urlencode() if request.GET else ""), permanent=True)
    return _render_directory(
        request, discoverable_providers().order_by("-pk"), page,
        lambda number: country_directory_path(code, number), directory_country=code,
    )


@require_safe
def sector_provider_directory(request, sector):
    if sector not in SECTORS:
        raise Http404
    if sector == "resto":
        return redirect(sector_directory_url(sector))
    path = sector_directory_url(sector)
    return _render_directory(
        request, public_sector_profiles(sector).order_by("-pk"), request.GET.get("page", 1),
        lambda page: f"{path}?page={page}" if page > 1 else path, sector=SECTORS[sector],
    )


@require_safe
def public_catalogue(request, public_slug, page=1):
    business = get_object_or_404(published_providers(), public_slug=public_slug)
    if page == 1 and request.resolver_match.url_name == "business_public_catalogue_page":
        return redirect(catalogue_path(public_slug), permanent=True)

    def page_path(number):
        return catalogue_path(public_slug, number)

    rows = business.catalog_items.filter(is_active=True).order_by("order", "pk")
    order_url = ""
    if (
        business.module == BusinessProfile.Module.RESTO
        and public_whatsapp_number(business.whatsapp, business.country)
        and rows.filter(item_type=BusinessCatalogItem.ItemType.MENU).exclude(price_label="").exists()
    ):
        order_url = reverse("business_restaurant_order", args=[public_slug])
    return _render_directory(request, rows, page, page_path, business, order_url)


@never_cache
@require_http_methods(["GET", "POST"])
def restaurant_order(request, public_slug):
    business = get_object_or_404(published_providers(), public_slug=public_slug, module=BusinessProfile.Module.RESTO)
    return render_restaurant_order(request, business)


@never_cache
@require_http_methods(["GET", "POST"])
def render_restaurant_order(request, business, *, back_url=""):
    demo = bool(back_url)
    number = public_whatsapp_number(business.whatsapp, business.country)
    if not demo and not number:
        raise Http404
    menu = business.catalog_items.filter(item_type=BusinessCatalogItem.ItemType.MENU).exclude(
        stock_quantity=0,
    ).order_by("order", "pk")
    if not demo:
        menu = menu.filter(is_active=True)
    form = forms.Form(request.POST if request.method == "POST" else None)
    offers = {}
    preview_message = ""
    for item in menu:
        price = catalogue_price(item.display_price_label)
        if price:
            key = f"qty-{item.pk}"
            offers[key] = price
            form.fields[key] = forms.IntegerField(
                label=item.display_title, help_text=format_price(*price), required=False,
                min_value=0, max_value=20,
            )
    if request.method == "POST" and form.is_valid():
        if any(key not in offers and request.POST[key] not in {"", "0"} for key in request.POST if key.startswith("qty-")):
            form.add_error(None, _("Un plat sélectionné est devenu indisponible. Vérifie la carte."))
        else:
            lines = []
            totals = defaultdict(Decimal)
            english = request.LANGUAGE_CODE == "en"
            for key, quantity in form.cleaned_data.items():
                if quantity:
                    amount, currency = offers[key]
                    totals[currency] += amount * quantity
                    lines.append(f"- {quantity} × {form.fields[key].label} · {format_price(amount * quantity, currency)}")
            total = " + ".join(format_price(amount, currency) for currency, amount in totals.items())
            intro = "Hello, I would like to order:" if english else "Bonjour, je souhaite commander :"
            closing = "Please confirm availability." if english else "Merci de me confirmer la disponibilité."
            total_label = f"Total: {total}" if english else f"Total : {total}"
            message = "\n".join([intro, *lines, "", total_label, closing])
            if not lines:
                form.add_error(None, _("Choisis une quantité pour au moins un plat."))
            elif demo:
                preview_message = message
            elif len(whatsapp_url(message, number)) > 4000:
                form.add_error(None, _("La commande est trop longue. Réduis le nombre de plats différents."))
            else:
                return redirect(whatsapp_url(message, number))
    return render(request, "business/restaurant_order.html", {
        "business": business, "form": form, "offers": offers, "demo": demo,
        "back_url": back_url or catalogue_path(business.public_slug),
        "preview_message": preview_message,
    })
