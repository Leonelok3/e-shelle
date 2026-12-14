from collections import Counter

from django.db.models import Count, Exists, OuterRef, Q
from django.templatetags.static import static
from django.utils.translation import get_language

from .locations import country_code, country_label, location_key
from .models import BusinessCatalogItem
from .oasis_showcase import OASIS_SLUG
from .product_seo import offer_path
from .public_directory import DIRECTORY_COUNTRY_CODES, country_directory_path, discoverable_providers, provider_card


def home_recent_listings():
    profiles = discoverable_providers().order_by("-created_at", "-pk")[:8]
    return [provider_card(profile) for profile in profiles]


def home_country_directories():
    counts = Counter()
    rows = discoverable_providers().order_by().values("country").annotate(total=Count("pk"))
    for row in rows:
        value = row["country"]
        # The directory matches stored aliases without trimming database values.
        if value != value.strip():
            continue
        code = country_code(value)
        if code in DIRECTORY_COUNTRY_CODES:
            counts[code] += row["total"]

    directories = [
        {"label": country_label(code), "count": count, "url": country_directory_path(code)}
        for code, count in counts.items()
    ]
    return sorted(directories, key=lambda entry: (-entry["count"], location_key(entry["label"])))[:6]


def home_listing_example():
    """Pick a still-published listing for the homepage and use its actual contact."""
    providers = discoverable_providers()
    business = providers.filter(public_slug=OASIS_SLUG).first()
    if business is None:
        items = BusinessCatalogItem.objects.filter(business_id=OuterRef("pk"), is_active=True)
        candidates = providers.filter(Exists(items)).exclude(city="").filter(~Q(whatsapp="") | ~Q(phone=""))
        business = next((row for row in candidates.order_by("-updated_at", "pk")[:24] if row.clean_whatsapp_number), None)
    if business is None:
        return None

    items = list(business.catalog_items.filter(is_active=True).order_by("order", "pk")[:8])
    offer = next((item for item in items if item.image_url), items[0] if items else None)
    image_url = offer.image_url if offer else ""
    if not image_url:
        image = business.promo_image or business.logo
        if image:
            image_url = image.url
        elif business.public_slug == OASIS_SLUG:
            image_url = static("img/oasis-lounge/spot.webp")

    english = get_language() == "en"
    message = f"Hello {business.display_name}, I found your listing on E-Shelle." if english else (
        f"Bonjour {business.display_name}, j’ai découvert votre fiche sur E-Shelle."
    )
    return {
        "name": business.display_name, "location": business.display_location, "image_url": image_url,
        "url": business.get_absolute_url(), "whatsapp_url": business.whatsapp_url(message),
        "offer_title": offer.display_title if offer else "", "price": offer.display_price_label if offer else "",
        "offer_url": offer_path(business.public_slug, offer.pk) if offer else "",
    }
