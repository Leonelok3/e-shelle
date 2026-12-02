from django.urls import reverse
from django.utils.translation import get_language

from .models import BusinessProfile
from .product_seo import offer_path


OASIS_SLUG = "oasis-lounge-bafoussam-bafoussam"
OASIS_VISUALS = (
    ("menu", "poulet", "Poulet grillé et frites", "Grilled chicken and fries", 1050),
    ("milkshake", "milkshake", "Milkshake", "Milkshake", 840),
    ("anniversaire", "anniversaire", "Pack anniversaire et soirée", "Birthday and party package", 840),
)


def oasis_showcase():
    business = BusinessProfile.publicly_visible().filter(public_slug=OASIS_SLUG).first()
    offers = list(business.catalog_items.filter(is_active=True).values_list("pk", "title")) if business else []
    english = get_language() == "en"
    visuals = []
    for filename, keyword, french_title, english_title, height in OASIS_VISUALS:
        offer_id = next((pk for pk, title in offers if keyword in title.casefold()), None)
        visuals.append({
            "image": f"img/oasis-lounge/{filename}.webp",
            "title": english_title if english else french_title,
            "height": height,
            "url": offer_path(business.public_slug, offer_id) if offer_id is not None else "",
        })
    return {
        "visuals": visuals,
        "profile_url": business.get_absolute_url() if business else "",
        "catalogue_url": reverse("business_public_catalogue", args=[business.public_slug]) if business else "",
    }
