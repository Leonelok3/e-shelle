from django.conf import settings
from core.branding import CANADA_PHONE
from core.whatsapp import whatsapp_url


def eshelle_public_urls(request):
    """Expose les URLs publiques des modules externes dans les templates."""
    return {
        "FORMATIONS_PUBLIC_URL": getattr(settings, "FORMATIONS_PUBLIC_URL", "/formations/"),
        "BOUTIQUE_PUBLIC_URL": getattr(settings, "BOUTIQUE_PUBLIC_URL", "/boutique/"),
        "SERVICES_PUBLIC_URL": getattr(settings, "SERVICES_PUBLIC_URL", "/services/"),
        "MATHS_PUBLIC_URL": getattr(settings, "MATHS_PUBLIC_URL", "/maths/"),
        "LANGUES_PUBLIC_URL": getattr(settings, "LANGUES_PUBLIC_URL", "/langues/"),
        "ANGLAIS_PUBLIC_URL": getattr(settings, "ANGLAIS_PUBLIC_URL", "/anglais/"),
        "ALLEMAND_PUBLIC_URL": getattr(settings, "ALLEMAND_PUBLIC_URL", "/allemand/"),
        "GERMANY_IMMIGRATION_WHATSAPP_URL": whatsapp_url("Immigration Allemagne", number=CANADA_PHONE),
        "ITALIEN_PUBLIC_URL": getattr(settings, "ITALIEN_PUBLIC_URL", "/italien/"),
        "PREP_PUBLIC_URL": getattr(settings, "PREP_PUBLIC_URL", "/prep/"),
        "IMMOBILIER_PUBLIC_URL": getattr(settings, "IMMOBILIER_PUBLIC_URL", "/immobilier/"),
        "AUTO_PUBLIC_URL": getattr(settings, "AUTO_PUBLIC_URL", "/auto/"),
        "ANNONCES_PUBLIC_URL": getattr(settings, "ANNONCES_PUBLIC_URL", "/annonces/"),
        "MARKET_PUBLIC_URL": getattr(settings, "MARKET_PUBLIC_URL", getattr(settings, "ANNONCES_PUBLIC_URL", "/annonces/")),
        "LOVE_PUBLIC_URL": getattr(settings, "LOVE_PUBLIC_URL", "/rencontres/"),
        "AGRO_PUBLIC_URL": getattr(settings, "AGRO_PUBLIC_URL", "/agro/"),
        "RESTO_PUBLIC_URL": getattr(settings, "RESTO_PUBLIC_URL", "/resto/"),
        "NJANGI_PUBLIC_URL": getattr(settings, "NJANGI_PUBLIC_URL", "/njangi/"),
        "ADGEN_PUBLIC_URL": getattr(settings, "ADGEN_PUBLIC_URL", "/pub/"),
        "GAZ_PUBLIC_URL": getattr(settings, "GAZ_PUBLIC_URL", "/gaz/"),
        "PHARMA_PUBLIC_URL": getattr(settings, "PHARMA_PUBLIC_URL", "/pharma/"),
        "PRESSING_PUBLIC_URL": getattr(settings, "PRESSING_PUBLIC_URL", "/pressing/"),
        "AI_PUBLIC_URL": getattr(settings, "AI_PUBLIC_URL", "/ai/"),
        "JOBS_PUBLIC_URL": getattr(settings, "JOBS_PUBLIC_URL", "/jobs/"),
        "TRANSPORT_PUBLIC_URL": getattr(settings, "TRANSPORT_PUBLIC_URL", "/transport/"),
        "SANTE_PUBLIC_URL": getattr(settings, "SANTE_PUBLIC_URL", "/sante/"),
        "TCHASLUCPAY_PUBLIC_URL": getattr(settings, "TCHASLUCPAY_PUBLIC_URL", "/tchaslucpay/"),
        "SIMPLO_PUBLIC_URL": getattr(settings, "SIMPLO_PUBLIC_URL", "/simplo/"),
        "MAPEX_PUBLIC_URL": getattr(settings, "MAPEX_PUBLIC_URL", "/edu/"),
        "EXPROD_PUBLIC_URL": getattr(settings, "EXPROD_PUBLIC_URL", "/lebelage-importer/"),
        "OCD_LIVE_PUBLIC_URL": getattr(settings, "OCD_LIVE_PUBLIC_URL", "/ocd-live/"),
        "SALONHUB_PUBLIC_URL": getattr(settings, "SALONHUB_PUBLIC_URL", "/salons/"),
        "GOOGLE_SITE_VERIFICATION": getattr(settings, "GOOGLE_SITE_VERIFICATION", ""),
        "GOOGLE_ANALYTICS_ID": getattr(settings, "GOOGLE_ANALYTICS_ID", ""),
        "META_TECH_PROVIDER_LABEL": getattr(settings, "META_TECH_PROVIDER_LABEL", ""),
        "SHOW_PARTNER_LOGOS": getattr(settings, "SHOW_PARTNER_LOGOS", False),
        "SHOW_TESTIMONIALS": getattr(settings, "SHOW_TESTIMONIALS", False),
        "SHOW_HOME_WHATSAPP_ACADEMY": getattr(settings, "SHOW_HOME_WHATSAPP_ACADEMY", False),
        "SHOW_HOME_APPLICATION_GRID": getattr(settings, "SHOW_HOME_APPLICATION_GRID", False),
        "HOME_TESTIMONIALS": getattr(settings, "HOME_TESTIMONIALS", []),
    }


def seo_canonical_context(request):
    """
    Expose les variables canoniques et signaux d'indexation pour le SEO :
    - clean_canonical_url : URL absolue canonique sans aucun query string (?produit=, etc.)
    - is_product_modal_url : True si ?produit est présent (pour noindex, follow)
    """
    if not request:
        return {}

    path = request.path
    if path.startswith("/business/@"):
        path = "/b/" + path[len("/business/@"):]

    host = request.get_host()
    if host in ("localhost", "127.0.0.1") or host.startswith("localhost:"):
        scheme = request.scheme or "http"
        domain = f"{scheme}://{host}"
    else:
        domain = getattr(settings, "SITE_URL", "https://e-shelle.com").rstrip("/")

    canonical_url = f"{domain}{path}"
    has_produit_param = bool(request.GET.get("produit"))

    return {
        "clean_canonical_url": canonical_url,
        "is_product_modal_url": has_produit_param,
    }
