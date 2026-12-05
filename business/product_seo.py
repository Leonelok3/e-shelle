"""Public offer facts shared by search metadata and the merchant's audit."""

import json
import re
import unicodedata
from decimal import Decimal
from urllib.parse import urljoin, urlsplit

from django.conf import settings
from django.urls import reverse
from django.utils.safestring import mark_safe
from django.utils.text import slugify
from django.utils.translation import get_language

from whatsapp_commerce.catalog_messages import PRICE, format_price

from .locations import country_code
from .public_languages import language_urls, localized_canonical


ADDITIONAL_CATALOGUE_CURRENCIES = re.compile(r"(\d{1,3}(?: \d{3})+|\d{1,10})(?:[.,](\d{1,2}))?\s+(XOF|NGN|GHS|KES|ZAR|GBP)", re.I)


def catalogue_price(label):
    clean = unicodedata.normalize("NFKC", label or "").strip()
    if re.fullmatch(r"(?:\d{1,3}(?: \d{3})+|\d{1,10})", clean):
        clean += " XAF"
    match = PRICE.fullmatch(clean)
    if not match:
        additional = ADDITIONAL_CATALOGUE_CURRENCIES.fullmatch(clean)
        if additional:
            whole, fraction, currency = additional.groups()
            amount = Decimal(whole.replace(" ", "") + "." + (fraction or "0"))
            if 0 < amount < Decimal("10000000000"):
                return amount, currency.upper()
        return None
    whole = match["amount"] or match["euro"]
    fraction = match["decimal"] or match["euro_decimal"] or ""
    amount = Decimal(whole.replace(" ", "") + fraction.replace(",", "."))
    token = (match["currency"] or "EUR").upper().replace(" ", "")
    currency = {"FCFA": "XAF", "€": "EUR"}.get(token, token)
    if 0 < amount < Decimal("10000000000") and (currency != "XAF" or amount == amount.to_integral_value()):
        return amount, currency
    return None


def offer_path(public_slug, item_id):
    return reverse("whatsapp_commerce:catalogue_offer", args=[public_slug, item_id])


def catalogue_price_label(label, price):
    return format_price(*price) if price else (label or "").strip()


def offer_type(item_type):
    return {"product": "Product", "menu": "MenuItem", "service": "Service", "delivery": "Service"}.get(item_type, "Thing")


def stock_schema(quantity):
    if quantity is None:
        return ""
    return "https://schema.org/InStock" if quantity else "https://schema.org/OutOfStock"


def catalogue_images(item):
    base = settings.SITE_URL.rstrip("/") + "/"
    urls = [item.image_url, *(photo.image.url for photo in item.images.all() if photo.image)]
    return list(dict.fromkeys(
        urljoin(base, url) for url in urls if url and urlsplit(url).scheme in {"", "http", "https"}
    ))


def json_ld(schema):
    return mark_safe(json.dumps(schema).translate(str.maketrans({"<": "\\u003C", ">": "\\u003E", "&": "\\u0026"})))


def catalogue_offer_facts(business, item):
    base = settings.SITE_URL.rstrip("/")
    offer_url = base + offer_path(business.public_slug, item.pk)
    languages = language_urls(offer_url, item.description, item.description_en)
    canonical = localized_canonical(offer_url, languages)
    location = business.display_location
    title = item.display_title
    price = catalogue_price(item.display_price_label)
    price_label = catalogue_price_label(item.display_price_label, price)
    description = " ".join(item.display_description.split())
    summary = description or " · ".join(part for part in (title, business.display_name, location, price_label) if part)
    images = catalogue_images(item)
    profile_url = base + business.get_absolute_url()
    seller = {"@type": "Organization", "name": business.display_name, "url": profile_url}
    if location:
        seller["address"] = {"@type": "PostalAddress", **{
            name: value for name, value in {"addressLocality": business.city, "addressCountry": country_code(business.country)}.items() if value
        }}
    schema = {"@context": "https://schema.org", "@type": offer_type(item.item_type), "name": title, "url": canonical}
    if description:
        schema["description"] = description
    if images:
        schema["image"] = images
    if item.sku and schema["@type"] == "Product":
        schema["sku"] = item.sku
    if item.category and schema["@type"] in {"Product", "Service"}:
        schema["category"] = item.category
    if schema["@type"] == "Service":
        schema["provider"] = seller
    if price and schema["@type"] != "Thing":
        amount, currency = price
        offer = {"@type": "Offer", "url": canonical, "price": format(amount, "f"), "priceCurrency": currency, "seller": seller}
        availability = stock_schema(item.stock_quantity) if item.item_type == "product" else ""
        if availability:
            offer["availability"] = availability
        schema["offers"] = offer
    catalogue_url = base + reverse("business_public_catalogue", args=[business.public_slug])
    breadcrumbs = {
        "@context": "https://schema.org", "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": position, "name": name, "item": url}
            for position, (name, url) in enumerate((
                (business.display_name, profile_url),
                ("Full catalogue" if get_language() == "en" else "Catalogue complet", catalogue_url),
                (title, canonical),
            ), start=1)
        ],
    }
    return {
        "canonical": canonical, "languages": languages, "location": location, "summary": summary, "price_label": price_label,
        "images": images, "title": " · ".join(dict.fromkeys(part for part in (title, business.display_name, location) if part)),
        "schema": json_ld(schema), "breadcrumbs": json_ld(breadcrumbs),
    }


def offer_uses_quote(item):
    label = slugify(item.price_label or item.price_label_en)
    return item.item_type == "service" and (
        not label or "sur-devis" in label or "quote" in label or "prix-sur-demande" in label
    )


def catalogue_issues(business, item, *, has_photo=None):
    issues = []
    if slugify(item.title) in {"", "produit", "product", "plat", "service", "article", "offre", "offer"}:
        issues.append("title")
    if not business.country.strip() or not business.city.strip():
        issues.append("location")
    if not business.clean_whatsapp_number:
        issues.append("contact")
    if not item.is_active or not business.is_published:
        issues.append("publication")
    if len(item.description.split()) < 12:
        issues.append("description")
    if has_photo is None:
        has_photo = bool(item.image_url or item.images.exists())
    if not has_photo:
        issues.append("photo")
    if not catalogue_price(item.price_label or item.price_label_en) and not offer_uses_quote(item):
        issues.append("menu_price" if item.item_type == "menu" else "price")
    if item.item_type == "product" and item.stock_quantity is None:
        issues.append("stock")
    if not item.description_en.strip():
        issues.append("english")
    return issues
