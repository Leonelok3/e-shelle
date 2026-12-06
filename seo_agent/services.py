import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.db.models import Count, Q
from django.template.loader import get_template
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from business.models import BusinessNewsEdition, BusinessProfile
from business.locations import country_code, country_filter, country_label, market_country_filter
from business.public_directory import (
    DIRECTORY_COUNTRY_CODES, DIRECTORY_PAGE_SIZE, country_directory_path, directory_path,
    published_catalogue_items, published_providers,
)
from business.public_languages import language_urls
from business.sectors import SECTORS, sector_directory_url


@dataclass
class SEOIssue:
    level: str
    title: str
    detail: str
    file_path: str


PUBLIC_URLS = [
    ("/", "Accueil E-Shelle", "Page mère de conversion"),
    ("/business/local/", "GEO Local Business", "Pages ville + service déjà amorcées"),
    ("/resto/", "Restaurants", "Module restaurants"),
    ("/restaurants/", "Annuaire des restaurants", "Fiches publiques"),
    ("/gaz/", "Gaz", "Livraison gaz"),
    ("/pressing/", "Pressing", "Pressing et blanchisserie"),
    ("/immobilier/", "Immobilier", "Biens immobiliers"),
    ("/immobilier/agences/", "Agent WhatsApp pour agences immobilières", "Visites immobilières"),
    ("/auto/", "Auto", "Vente auto"),
    ("/annonces/", "Annonces & Marketplace", "Petites annonces et boutiques"),
    ("/agro/", "Agro", "Marketplace agro"),
    ("/sante/", "Santé", "Produits et professionnels santé"),
    ("/pharma/", "Pharmacies", "Annuaire pharmacies"),
    ("/salons/", "Salons de coiffure", "Gestion et réservation beauté"),
    ("/transport/", "Transport", "Trajets interurbains et covoiturage"),
    ("/jobs/", "Jobs", "Emplois et missions"),
    ("/presentation/", "Présentation", "Mission et écosystème E-Shelle"),
    ("/video-publicitaire/", "Vidéos publicitaires E-Shelle", "Production vidéo pour les entreprises"),
    ("/tarifs/", "Tarifs", "Abonnements et plans marchands"),
    ("/cgu/", "Mentions légales", "Conditions générales et mentions légales"),
    ("/seo/articles/marche-numerique-afrique-2025/", "Article marché numérique", "Contenu pilier SEO"),
]


GEO_CITIES = ["Douala", "Yaounde", "Bafoussam", "Garoua", "Bamenda", "Kribi", "Limbe"]
GEO_SERVICES = [
    ("restaurants", "restaurants proches, menus et commandes WhatsApp"),
    ("livraison-gaz", "livraison de gaz domestique"),
    ("pressing", "pressing, lavage, repassage et livraison"),
    ("pharmacies", "pharmacies, produits santé et professionnels"),
    ("immobilier", "appartements, studios, terrains et villas"),
    ("auto", "voitures d'occasion et annonces auto"),
    ("agro", "produits agricoles, grossistes et producteurs"),
    ("boutiques", "boutiques et commerces de proximité"),
    ("salons-coiffure", "salons de coiffure, esthétique et beauté"),
    ("emplois", "offres d'emploi, stages et missions"),
    ("artisans", "artisans, techniciens et dépannage"),
    ("transport", "agences de transport et covoiturage"),
]


class SEOAuditAgent:
    """Audit technique local des templates HTML E-Shelle."""

    def __init__(self, base_dir=None):
        self.base_dir = Path(base_dir or settings.BASE_DIR)

    def run(self, limit=120):
        files = self._template_files()
        issues = []
        pages_ok = 0
        core_signal_pages = 0
        for path in files[:limit]:
            text = path.read_text(encoding="utf-8", errors="ignore")
            rel = str(path.relative_to(self.base_dir))
            parent_text = self._parent_sources(text)
            found = self._inspect_template(text, rel, parent_text)
            issues.extend(found)
            if not found:
                pages_ok += 1
            if self._has_local_title(text) and self._has_local_description(text) and re.search(r"<h1[\s>]", text, re.I):
                core_signal_pages += 1
        critical = sum(1 for item in issues if item.level == "danger")
        warning = sum(1 for item in issues if item.level == "warning")
        scanned = min(len(files), limit)
        score = round(100 * core_signal_pages / scanned) if scanned else 0
        return {
            "score": score,
            "files_scanned": scanned,
            "pages_ok": pages_ok,
            "core_signal_pages": core_signal_pages,
            "critical": critical,
            "warning": warning,
            "issues": issues[:80],
        }

    def _template_files(self):
        candidates = []
        for root in [self.base_dir / "templates", *self.base_dir.glob("*/templates"), *self.base_dir.glob("apps/*/templates")]:
            if root.exists():
                candidates.extend(root.rglob("*.html"))
        non_pages = {
            "admin", "dashboard", "partials", "partial", "components", "component",
            "includes", "include", "widgets", "emails", "staff", "bureau", "member",
            "admin_custom", "inbox", "student", "teacher", "parent", "auth",
            "checkout", "commandes", "moderation", "messages", "ajax",
        }
        pages = set()
        for path in candidates:
            parts = {part.lower() for part in path.parts}
            stem = path.stem.lower()
            if (
                parts.intersection(non_pages)
                or stem.startswith("_")
                or stem == "base"
                or stem.startswith("base_")
                or stem.endswith("_base")
                or "videostory_local_ai" in path.parts
            ):
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            if "<html" not in text.lower() and not re.search(r"{%\s*extends\s+['\"]", text, re.I):
                continue
            pages.add(path)
        return sorted(pages)

    def _parent_sources(self, text):
        sources = []
        seen = set()
        current = text
        for _ in range(5):
            match = re.search(r"{%\s*extends\s+['\"]([^'\"]+)['\"]\s*%}", current)
            if not match or match.group(1) in seen:
                break
            name = match.group(1)
            seen.add(name)
            try:
                current = get_template(name).template.source
            except Exception:
                break
            sources.append(current)
        return "\n".join(sources)

    @staticmethod
    def _has_title(text, parent_text=""):
        return any(token in (text + "\n" + parent_text).lower() for token in ("{% block title", "<title"))

    @staticmethod
    def _has_description(text, parent_text=""):
        combined = (text + "\n" + parent_text).lower()
        return "meta_description" in combined or 'name="description"' in combined

    @staticmethod
    def _has_local_title(text):
        return "{% block title" in text.lower() or bool(re.search(r"<title[\s>]", text, re.I))

    @staticmethod
    def _has_local_description(text):
        lower = text.lower()
        return "meta_description" in lower or 'name="description"' in lower

    def _inspect_template(self, text, rel, parent_text=""):
        issues = []
        lower = text.lower()
        parts = {part.lower() for part in Path(rel).parts}
        private_parts = {
            "accounts", "dashboard", "admin", "mon_compte", "checkout", "commandes",
            "moderation", "bureau", "member", "inbox", "admin_custom", "student",
            "teacher", "parent",
        }
        public_like = not parts.intersection(private_parts)

        if public_like and not self._has_title(text, parent_text):
            issues.append(SEOIssue("danger", "Titre SEO absent", "Ajouter un block title ou une balise title claire.", rel))
        elif public_like and not self._has_local_title(text):
            issues.append(SEOIssue("warning", "Titre hérité non personnalisé", "Définir un titre unique pour cette page.", rel))
        if public_like and not self._has_description(text, parent_text):
            issues.append(SEOIssue("warning", "Meta description absente", "Ajouter une description persuasive entre 120 et 155 caracteres.", rel))
        elif public_like and not self._has_local_description(text):
            issues.append(SEOIssue("warning", "Meta description héritée", "Personnaliser la description pour cette page.", rel))
        if public_like and not re.search(r"<h1[\s>]", lower):
            issues.append(SEOIssue("warning", "H1 non detecte", "Chaque page indexable doit avoir un seul H1 utile.", rel))

        image_tags = re.findall(r"<img\b[^>]*>", text, flags=re.I)
        missing_alt = [tag for tag in image_tags if " alt=" not in tag.lower()]
        if public_like and missing_alt:
            issues.append(SEOIssue("warning", "Images sans alt", f"{len(missing_alt)} image(s) sans texte alternatif.", rel))
        if public_like and all(token not in lower for token in ["whatsapp", "demander", "commander", "reserver", "contacter", "s'inscrire"]):
            issues.append(SEOIssue("warning", "CTA faible", "Ajouter un appel a l'action clair vers WhatsApp, devis ou inscription.", rel))
        return issues


class LocalSEOAgent:
    """Propose des pages GEO a creer pour capter les recherches locales."""

    SERVICE_VALUE = {
        "immobilier": 10,
        "livraison-gaz": 8,
        "restaurants": 7,
        "pressing": 7,
        "pharmacies": 7,
        "agro": 7,
        "boutiques": 6,
        "artisans": 6,
        "emplois": 5,
    }

    def ideas(self):
        ideas = []
        for city in GEO_CITIES:
            for service, intent in GEO_SERVICES:
                slug_city = city.lower().replace(" ", "-")
                slug_service = service.lower().replace(" ", "-")
                ideas.append(
                    {
                        "title": f"{service.capitalize()} a {city}",
                        "url": f"/business/local/{slug_city}/{slug_service}/",
                        "intent": intent,
                        "cta": f"Trouver un prestataire {service} a {city}",
                    }
                )
        return ideas

    def prioritized_pages(self, request=None, limit=24, *, country="", module=""):
        """Classe les pages GEO selon l'intention commerciale et les donnees en base."""

        try:
            from business.models import BusinessProfile
            from business.seo_geo import SEO_SERVICE_MAP, _service_label
        except Exception:
            return self._fallback_priorities(request, limit)

        pages = []
        providers = BusinessProfile.publicly_visible().filter(market_country_filter())
        if country:
            providers = providers.filter(country_filter(country))
        if module:
            providers = providers.filter(module=module)
        locations = (
            providers
            .exclude(city="")
            .values("city", "country", "module")
            .annotate(total=Count("pk"))
            .order_by("city", "country", "module")
        )
        totals = defaultdict(int)
        names = {}
        for row in locations:
            city_slug = slugify(row["city"])
            if city_slug:
                key = (city_slug, country_code(row["country"]), row["module"])
                totals[key] += row["total"]
                names.setdefault(key, row["city"])
        for key, count in totals.items():
            city_slug, country, module = key
            city = names[key]
            for service_slug, service in SEO_SERVICE_MAP.items():
                if service["module"] != module:
                    continue
                value = self.SERVICE_VALUE.get(service_slug, 5)
                score = min(100, 35 + count * 8 + value * 4)
                path = reverse(
                    "business:geo_landing", args=[city_slug, service_slug],
                    query={"country": country} if country else None,
                )
                location = f"{city}, {country_label(country)}" if country else city
                pages.append(
                    {
                        "title": f"{service['plural'].capitalize()} à {location}",
                        "label": _service_label(service).capitalize(),
                        "location": location,
                        "url": request.build_absolute_uri(path) if request else path,
                        "path": path,
                        "city": city,
                        "service": service_slug,
                        "count": count,
                        "score": score,
                        "reason": f"{count} fiche(s) active(s), intention commerciale {value}/10",
                    }
                )
        pages.sort(key=lambda item: (-item["score"], -item["count"], item["title"]))
        return pages[:limit]

    def _fallback_priorities(self, request, limit):
        pages = []
        for item in self.ideas()[:limit]:
            pages.append({**item, "path": item["url"], "count": 0, "score": 50, "reason": "Page conseillee par defaut"})
        return pages


def audit_business_profile(business):
    """Review the public facts a business owner can edit on E-Shelle."""
    from immobilier_cameroun.agency import is_estate_agency, public_agency_properties

    estate = is_estate_agency(business)
    if estate:
        names = list(public_agency_properties(business).values_list("titre", flat=True)[:3])
        stock_advice = "Publie un bien disponible et rattache-le à cette fiche agence."
    else:
        names = list(business.catalog_items.filter(is_active=True).order_by("order", "pk").values_list("title", flat=True)[:3])
        stock_advice = "Ajoute au moins un produit ou service actif au catalogue."
    description = (business.description or "").strip()
    issues = [
        message for ok, message in (
            (business.city, "Indique la ville où tes clients peuvent te trouver."),
            (business.district, "Précise le quartier ou la zone desservie."),
            (business.whatsapp, "Ajoute un numéro WhatsApp à la fiche."),
            (len(description) >= 60, "Décris tes prestations et précise à qui elles s’adressent."),
            (names, stock_advice),
        ) if not ok
    ]
    location = ", ".join(part for part in (business.district, business.city) if part)
    heading = f"{business.name} — {business.get_module_display()}"
    if location:
        heading += f" à {location}"
    draft = f"{heading}."
    if names:
        draft += " À découvrir : " + ", ".join(names) + "."
    if business.whatsapp:
        draft += " Consultez la fiche pour nous contacter sur WhatsApp."
    return {"issues": issues, "title": heading, "draft": description if len(description) >= 60 else draft, "estate": estate}


class SchemaAgent:
    """Cartographie les schemas utiles par module."""

    def suggestions(self):
        return [
            {"module": "Accueil", "schema": "Organization + WebSite", "priority": "Haute"},
            {"module": "Business profiles", "schema": "LocalBusiness + BreadcrumbList", "priority": "Haute"},
            {"module": "Resto", "schema": "Restaurant + Menu + AggregateRating", "priority": "Haute"},
            {"module": "Gaz/Pressing/Sante", "schema": "Service + LocalBusiness", "priority": "Haute"},
            {"module": "Immobilier/Auto", "schema": "Product + Offer", "priority": "Moyenne"},
            {"module": "Articles SEO", "schema": "Article + FAQPage", "priority": "Haute"},
        ]


class CTAAgent:
    """Recommande les appels a l'action par intention."""

    def suggestions(self):
        return [
            {"page": "Pages service locales", "cta": "Voir les prestataires disponibles + Contacter sur WhatsApp"},
            {"page": "Fiches business", "cta": "Demander un devis / Ecrire sur WhatsApp / Voir itineraire"},
            {"page": "Articles SEO", "cta": "Publier mon business sur E-Shelle + Recevoir des clients"},
            {"page": "Modules marketplace", "cta": "Comparer les offres + Ajouter au panier + Appeler"},
            {"page": "Dashboard prestataire", "cta": "Booster ma fiche + Creer une campagne WhatsApp"},
        ]


class ContentSEOAgent:
    """Briefs d'articles utiles et non generiques."""

    def briefs(self):
        return [
            "Ou commander du gaz a Douala rapidement ?",
            "Comment trouver un bon pressing a Yaounde ?",
            "Prix d'un appartement meuble a Douala : quartiers et conseils",
            "Comment vendre plus avec WhatsApp Business au Cameroun ?",
            "Marketplace au Cameroun : comment les PME gagnent des clients en ligne",
            "Restaurants a Douala : comment etre visible sur Google et WhatsApp",
            "Guide SEO local pour prestataires camerounais",
        ]


class GoogleBusinessAgent:
    """Textes prets pour fiches Google Business Profile."""

    def drafts(self):
        return [
            {
                "type": "Description E-Shelle",
                "text": "E-Shelle aide les clients au Cameroun a trouver rapidement restaurants, gaz, pressing, immobilier, auto, sante, jobs et services locaux avec contact WhatsApp direct.",
            },
            {
                "type": "Post Google Business",
                "text": "Besoin de clients en ligne ? Publiez votre business sur E-Shelle et recevez des demandes via WhatsApp, Google et notre marketplace locale.",
            },
            {
                "type": "Reponse avis",
                "text": "Merci pour votre retour. L'equipe E-Shelle continue d'ameliorer la visibilite des business locaux et la mise en relation avec les clients.",
            },
        ]


class SEOCorrectionAgent:
    """Prepare des corrections SEO pretes a appliquer pour un template."""

    def __init__(self, base_dir=None):
        self.base_dir = Path(base_dir or settings.BASE_DIR).resolve()

    def plan_for(self, relative_path, issue_title=""):
        path = (self.base_dir / relative_path).resolve()
        if self.base_dir not in path.parents and path != self.base_dir:
            raise ValueError("Chemin refuse.")
        if not path.exists() or path.suffix.lower() != ".html":
            raise ValueError("Template introuvable.")

        text = path.read_text(encoding="utf-8", errors="ignore")
        page_name = self._page_name(relative_path)
        return {
            "file_path": relative_path,
            "issue_title": issue_title or "Optimisation SEO",
            "page_name": page_name,
            "has_title": "{% block title" in text.lower() or "<title" in text.lower(),
            "has_meta": "meta_description" in text.lower() or 'name="description"' in text.lower(),
            "has_h1": bool(re.search(r"<h1[\s>]", text, flags=re.I)),
            "has_schema": "schema.org" in text.lower() or "application/ld+json" in text.lower(),
            "title_block": f"{{% block title %}}{page_name} - E-Shelle Cameroun{{% endblock %}}",
            "meta_block": (
                "{% block meta_description %}"
                f"Decouvrez {page_name.lower()} sur E-Shelle, comparez les offres locales et contactez rapidement un prestataire au Cameroun."
                "{% endblock %}"
            ),
            "h1_example": f"<h1>{page_name} au Cameroun</h1>",
            "cta_block": (
                '<a class="btn btn-primary" href="/business/onboarding/?plan=free">'
                "Publier mon business sur E-Shelle"
                "</a>"
            ),
            "schema_block": self._schema_block(page_name),
        }

    def _page_name(self, relative_path):
        stem = Path(relative_path).stem.replace("_", " ").replace("-", " ")
        parts = [part.capitalize() for part in stem.split() if part]
        return " ".join(parts) or "Page E-Shelle"

    def _schema_block(self, page_name):
        return f'''<script type="application/ld+json">
{{
  "@context": "https://schema.org",
  "@type": "WebPage",
  "name": "{page_name} - E-Shelle",
  "description": "Page E-Shelle optimisee pour le referencement naturel au Cameroun.",
  "inLanguage": "fr-CM"
}}
</script>'''


def search_catalogue_status():
    now = timezone.now()
    free = Q(plan=BusinessProfile.Plan.FREE)
    expiry = (free & Q(free_visibility_expires_at__lte=now)) | (~free & Q(subscription_expires_at__lte=now))
    return {
        **BusinessProfile.objects.aggregate(total=Count("pk"), expired=Count("pk", filter=expiry)),
        "providers": published_providers().count(),
        "offers": published_catalogue_items().count(),
    }


def _provider_directory_entries(published, base):
    counts = defaultdict(int)
    sector_modules = set()
    for row in published.filter(market_country_filter()).order_by().values("country", "module").annotate(
        total=Count("pk"), standalone=Count("pk", filter=Q(content_type__isnull=True, object_id__isnull=True)),
    ):
        counts[country_code(row["country"])] += row["total"]
        if row["standalone"]:
            sector_modules.add(row["module"])

    for index in range(0, sum(counts.values()), DIRECTORY_PAGE_SIZE):
        yield {"loc": base + directory_path(index // DIRECTORY_PAGE_SIZE + 1), "label": "Annuaire des prestataires", "kind": "Fiches publiques"}
    for code in sorted(counts.keys() & DIRECTORY_COUNTRY_CODES):
        for index in range(0, counts[code], DIRECTORY_PAGE_SIZE):
            yield {"loc": base + country_directory_path(code, index // DIRECTORY_PAGE_SIZE + 1),
                   "label": f"Prestataires · {country_label(code)}", "kind": "Annuaire par pays"}
    for key, sector in SECTORS.items():
        if key != "resto" and sector.module in sector_modules:
            yield {"loc": base + sector_directory_url(key), "label": sector.label, "kind": "Annuaire par secteur"}


def build_sitemap_entries(request):
    base = settings.SITE_URL.rstrip("/")
    entries = [{"loc": f"{base}{url}", "label": label, "kind": kind} for url, label, kind in PUBLIC_URLS]
    news_date = BusinessNewsEdition.objects.values_list("date", flat=True).first()
    if news_date:
        entries.append({"loc": base + reverse("business_news"), "label": "Actualités IA et business",
                        "kind": "Veille quotidienne", "lastmod": news_date.isoformat()})
    from rencontres.seo_content import public_routes
    love_origin = getattr(settings, 'RENCONTRES_PUBLIC_ORIGIN', 'https://e-shelle.com').rstrip('/')
    for route in public_routes():
        entries.append({'loc': love_origin + reverse('rencontres:' + route),
                        'label': 'E-Shelle Love', 'kind': 'Rencontres locales et internationales',
                        'lastmod': '2026-10-03'})
    for page in LocalSEOAgent().prioritized_pages(limit=100):
        entries.append({"loc": base + page["path"], "label": page["title"], "kind": "GEO rentable"})

    published = published_providers()
    entries.extend(_provider_directory_entries(published, base))
    profiles = published.exclude(
        module=BusinessProfile.Module.RESTO, content_type__app_label="resto", content_type__model="restaurant",
    ).only("public_slug", "name", "updated_at", "description", "description_en")
    for business in profiles.iterator():
        url = base + business.get_absolute_url()
        entries.append({
            "loc": url, "label": business.name, "kind": "Fiche client",
            "lastmod": business.updated_at.isoformat(),
            "languages": language_urls(url, business.description, business.description_en),
        })

    try:
        from resto.models import Restaurant

        for restaurant in Restaurant.objects.visible().only("slug", "name", "updated_at"):
            path = reverse("resto:restaurant_detail", args=[restaurant.slug])
            entries.append({
                "loc": base + path, "label": restaurant.name, "kind": "Fiche restaurant",
                "lastmod": restaurant.updated_at.date().isoformat(),
            })
    except Exception:
        pass

    # Garder les URL locales par pays et écarter les autres filtres.
    cleaned_entries = []
    seen_locs = set()
    for entry in entries:
        loc = entry.get("loc", "")
        if "produit=" in loc or ("?" in loc and entry["kind"] != "GEO rentable"):
            continue
        if "/business/@" in loc:
            loc = loc.replace("/business/@", "/b/")
            entry["loc"] = loc
        if loc and loc not in seen_locs:
            seen_locs.add(loc)
            cleaned_entries.append(entry)

    return cleaned_entries
