"""Routes between Business profiles and their sector applications."""

from dataclasses import dataclass

from django.urls import reverse

from .locations import market_country_filter
from .models import BusinessProfile


@dataclass(frozen=True)
class Sector:
    module: str
    label: str
    public_pages: tuple[str, ...]


SECTORS = {
    "resto": Sector("resto", "Restaurant", ("resto:home", "resto:restaurant_list")),
    "immobilier": Sector("immobilier", "Immobilier", ("immobilier:liste_biens", "immobilier:offres_agences")),
    "gaz": Sector("gaz", "Gaz", ("gaz:accueil", "gaz:catalogue")),
    "pressing": Sector("pressing", "Pressing", ("pressing:accueil", "pressing:catalogue")),
    "sante": Sector("sante", "Santé", ("sante:accueil", "sante:professionnels", "sante:produits")),
    "pharma": Sector("pharma", "Pharmacie", ("pharma:accueil", "pharma:catalogue")),
    "jobs": Sector("jobs", "Emploi", ("jobs:accueil", "jobs:catalogue")),
    "artisans": Sector("services", "Services et artisans", ("artisans:accueil", "services:index")),
    "formations": Sector("formation", "Formation", ("formations:catalogue",)),
    "boutique": Sector("boutique", "Boutique", ("boutique:index", "boutique:catalogue")),
    "annonces": Sector("market", "Petites annonces", ("annonces:liste_annonces",)),
    "agro": Sector("agro", "Agro", ("agro:accueil", "agro:annuaire")),
    "auto": Sector("auto", "Auto", ("auto:liste_vehicules",)),
    "transport": Sector("transport", "Transport", ("transport:accueil", "transport:catalogue")),
    "njangi": Sector("njangi", "Njangi", ("njangi:landing",)),
    "pub": Sector("adgen", "Studio publicitaire", ()),
    "centres-de-soutien": Sector("edu", "Éducation et soutien scolaire", ("education_landing", "edu:landing")),
    "quincaillerie": Sector("quincaillerie", "Quincaillerie", ()),
}
SECTOR_BY_MODULE = {sector.module: key for key, sector in SECTORS.items()}
SECTOR_BY_PAGE = {name: key for key, sector in SECTORS.items() for name in sector.public_pages}


def sector_directory_url(key):
    if key == "resto":
        return reverse("restaurant_directory")
    return reverse("sector_provider_directory", args=[key])


def inventory_url(business, *, add=False):
    key = SECTOR_BY_MODULE.get(getattr(business, "module", None))
    if key == "immobilier" and business.is_active and not (business.content_type_id or business.object_id):
        route = "immobilier:publier_bien" if add else "immobilier:mes_biens"
        return reverse(route, query={"agence": business.pk})
    route = (
        reverse("sector_catalog_manage", args=[key, business.pk])
        if key and key != "immobilier" and not (business.content_type_id or business.object_id)
        else reverse("business:catalog_manage", args=[business.pk])
    )
    return route + "#catalog-add" if add else route


def public_sector_profiles(key):
    return BusinessProfile.publicly_visible().filter(
        module=SECTORS[key].module,
        content_type__isnull=True,
        object_id__isnull=True,
    ).filter(market_country_filter()).exclude(public_slug="").exclude(public_slug__isnull=True)
