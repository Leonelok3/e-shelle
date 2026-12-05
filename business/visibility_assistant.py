"""Prioritize factual catalogue improvements for one provider."""

from django.db.models import Exists, OuterRef
from django.urls import reverse

from auto_cameroun.models import PhotoVehicule, StatutVehicule, Vehicule
from immobilier_cameroun.agency import public_agency_properties
from immobilier_cameroun.models import PhotoBien
from resto.models import Dish, Restaurant

from .models import BusinessCatalogItemImage
from .product_seo import catalogue_issues


ISSUES = {
    "title": ("Give the offer a specific name", "Préciser le nom de l’offre", 8),
    "contact": ("Add a public WhatsApp number to the profile", "Renseigner le numéro WhatsApp public de la fiche", 6),
    "publication": ("Check that the offer and the profile are public", "Vérifier la publication de l’offre et de la fiche", 5),
    "photo": ("Add a representative photo", "Ajouter une photo représentative", 4),
    "description": ("Describe the offer with details customers can verify", "Décrire l’offre avec des détails vérifiables", 3),
    "price": ("Add the price and currency if known", "Renseigner le prix et sa devise si connus", 2),
    "menu_price": ("Add the dish price and currency if known", "Renseigner le prix du plat et sa devise si connus", 2),
    "location": ("Specify the location or service area", "Préciser la localisation ou la zone desservie", 3),
    "stock": ("Add stock if you track it", "Indiquer le stock si tu le suis", 1),
    "english": ("Add an English description", "Ajouter une description en anglais", 1),
}


def catalogue_guidance(business, item, *, english, has_photo=None):
    edit = reverse("business:catalog_item_edit", args=[business.pk, item.pk])
    profile = reverse("business:business_edit", args=[business.pk])
    anchors = {"title": "catalog-title", "photo": "catalog-image", "description": "catalog-description",
               "price": "catalog-price", "menu_price": "catalog-price", "stock": "catalog-stock", "english": "catalog-description-en"}
    destinations = {"location": profile + "#business-city", "contact": profile + "#business-whatsapp",
                    "publication": reverse("business:catalog_manage" if business.is_published else "business:business_progress", args=[business.pk])}
    guidance = []
    for code in catalogue_issues(business, item, has_photo=has_photo):
        en, fr, score = ISSUES[code]
        link = destinations[code] if code in destinations else f"{edit}#{anchors[code]}"
        guidance.append({"label": en if english else fr, "url": link, "score": score})
    return guidance


def _priority(title, url, english, checks):
    issues = [ISSUES[key] for key, ok in checks.items() if not ok]
    labels = [issue[0 if english else 1] for issue in issues]
    return {"title": title, "url": url, "issues": labels,
            "next_action": {"label": labels[0], "url": url} if labels else None,
            "score": sum(issue[2] for issue in issues)}


def _native_priorities(business, english):
    source = business.content_type
    if not source or not business.object_id:
        return
    if (source.app_label, source.model) == ("auto_cameroun", "vehicule"):
        photos = PhotoVehicule.objects.filter(vehicule_id=OuterRef("pk"))
        vehicle = Vehicule.objects.filter(pk=business.object_id, proprietaire=business.owner,
                                         statut=StatutVehicule.PUBLIE).annotate(has_photo=Exists(photos)).first()
        if vehicle:
            yield _priority(vehicle.titre, reverse("auto:modifier_vehicule", args=[vehicle.slug]), english, {
                "photo": vehicle.has_photo, "price": vehicle.prix > 0 and vehicle.devise,
                "description": len(vehicle.description.split()) >= 12,
                "location": business.country.strip() and vehicle.ville.strip() and vehicle.quartier.strip(),
            })
    if (source.app_label, source.model) == ("resto", "restaurant"):
        restaurants = Restaurant.objects.visible().filter(pk=business.object_id, owner=business.owner)
        for dish in Dish.objects.filter(restaurant__in=restaurants, is_active=True).iterator():
            yield _priority(dish.localized_name, reverse("resto:dashboard_menu"), english, {
                "photo": dish.image, "description": len(dish.description.split()) >= 12,
                "price": dish.price > 0, "location": business.country.strip() and business.city.strip() and business.district.strip(),
            })


def offer_priorities(business, *, estate, english):
    photos = BusinessCatalogItemImage.objects.filter(item_id=OuterRef("pk"))
    items = business.catalog_items.filter(is_active=True).annotate(extra_photo=Exists(photos))
    priorities = list(_native_priorities(business, english))
    for item in items.iterator():
        guidance = catalogue_guidance(business, item, english=english, has_photo=bool(item.image or item.extra_photo))
        if guidance:
            priorities.append({"title": item.display_title, "url": reverse("business:catalog_item_edit", args=[business.pk, item.pk]),
                               "issues": [action["label"] for action in guidance], "next_action": guidance[0],
                               "score": sum(action["score"] for action in guidance)})
    if estate:
        photos = PhotoBien.objects.filter(bien_id=OuterRef("pk"))
        for listing in public_agency_properties(business).annotate(has_photo=Exists(photos)).iterator():
            priorities.append(_priority(listing.titre, reverse("immobilier:modifier_bien", args=[listing.slug]), english, {
                "photo": listing.has_photo,
                "description": len(listing.description.split()) >= 12,
                "price": listing.prix > 0 and listing.devise,
                "location": business.country.strip() and listing.ville.strip() and listing.quartier.strip(),
            }))
    priorities = sorted((row for row in priorities if row["score"]), key=lambda row: (-row["score"], row["title"].casefold()))
    return {"count": len(priorities), "offers": priorities[:6]}
