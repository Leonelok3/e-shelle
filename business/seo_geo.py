import json

from django.db.models import Count, Q
from django.http import Http404, HttpResponsePermanentRedirect
from django.shortcuts import render
from django.urls import reverse
from django.utils.text import slugify
from django.utils.translation import get_language

from .locations import country_code, country_filter, country_label
from .models import BusinessProfile
from .product_seo import json_ld

SEO_SERVICE_ALIASES = {
    "gaz": "livraison-gaz",
    "sante": "pharmacies",
    "pharma": "pharmacies",
    "jobs": "emplois",
    "salons": "salons-coiffure",
    "coiffure": "salons-coiffure",
}


SEO_SERVICE_MAP = {
    "restaurants": {
        "module": BusinessProfile.Module.RESTO,
        "singular": "restaurant",
        "plural": "restaurants",
        "intent": "manger, commander un plat, trouver un maquis ou un restaurant fiable",
        "faq": [
            ("Comment trouver un bon restaurant proche de moi ?", "Choisissez votre ville ou quartier, puis contactez directement les restaurants listés sur E-Shelle."),
            ("Puis-je commander sur WhatsApp ?", "Oui. Les fiches premium mettent en avant les contacts WhatsApp quand ils sont disponibles."),
        ],
    },
    "livraison-gaz": {
        "module": BusinessProfile.Module.GAZ,
        "singular": "fournisseur de gaz",
        "plural": "fournisseurs de gaz",
        "intent": "commander une bouteille de gaz, comparer les dépôts et contacter rapidement un livreur",
        "faq": [
            ("Comment commander du gaz rapidement ?", "Ouvrez une fiche fournisseur puis utilisez le bouton WhatsApp ou commande."),
            ("E-Shelle affiche-t-il les dépôts proches ?", "Oui, les pages locales priorisent la ville et les quartiers renseignés."),
        ],
    },
    "pressing": {
        "module": BusinessProfile.Module.PRESSING,
        "singular": "pressing",
        "plural": "pressings",
        "intent": "trouver un pressing, nettoyer des vêtements, demander une collecte ou livraison",
        "faq": [
            ("Comment contacter un pressing ?", "Les fiches affichent les boutons de contact, WhatsApp ou appel quand ils sont disponibles."),
            ("Puis-je chercher par quartier ?", "Oui. E-Shelle utilise les villes et quartiers des prestataires pour filtrer les résultats."),
        ],
    },
    "pharmacies": {
        "module": BusinessProfile.Module.SANTE,
        "singular": "pharmacie ou service santé",
        "plural": "pharmacies et services santé",
        "intent": "trouver une pharmacie, un produit santé ou un professionnel proche",
        "faq": [
            ("Les pharmacies peuvent-elles être contactées directement ?", "Oui, les prestataires renseignés peuvent être contactés depuis leur fiche."),
            ("Les résultats sont-ils locaux ?", "Oui, les pages sont construites par ville et peuvent être enrichies par quartier."),
        ],
    },
    "boutiques": {
        "module": BusinessProfile.Module.BOUTIQUE,
        "singular": "boutique",
        "plural": "boutiques",
        "intent": "acheter des produits, découvrir des boutiques et contacter des vendeurs",
        "faq": [
            ("Comment acheter un produit ?", "Ouvrez la fiche du vendeur ou demandez à E-Shelle AI de vous orienter."),
            ("Les boutiques premium sont-elles mises en avant ?", "Oui, les abonnements Business et Premium améliorent la visibilité."),
        ],
    },
    "agro": {
        "module": BusinessProfile.Module.AGRO,
        "singular": "acteur agro",
        "plural": "acteurs agro",
        "intent": "trouver des produits agricoles, producteurs, grossistes ou acheteurs",
        "faq": [
            ("Puis-je demander un devis agro ?", "Oui, contactez les acteurs listés ou passez par E-Shelle AI."),
            ("E-Shelle couvre-t-il le B2B ?", "Oui, la plateforme vise les usages B2B et B2C selon les secteurs."),
        ],
    },
    "immobilier": {
        "module": BusinessProfile.Module.IMMOBILIER,
        "singular": "prestataire immobilier",
        "plural": "prestataires immobiliers",
        "intent": "chercher un terrain, une maison, un appartement ou un service immobilier",
        "faq": [
            ("Comment trouver un bien immobilier ?", "Utilisez les pages locales ou demandez à E-Shelle AI avec votre ville/quartier."),
            ("Puis-je contacter directement un prestataire ?", "Oui, les fiches business affichent les actions disponibles."),
        ],
    },
    "emplois": {
        "module": BusinessProfile.Module.JOBS,
        "singular": "opportunité emploi",
        "plural": "opportunités emploi",
        "intent": "chercher un job, stage, mission ou recruteur local",
        "faq": [
            ("E-Shelle affiche-t-il les jobs locaux ?", "Oui, les fiches emploi peuvent être organisées par ville."),
            ("Comment postuler ?", "Ouvrez la fiche ou utilisez l'action proposée par le prestataire."),
        ],
    },
    "artisans": {
        "module": "services",
        "singular": "artisan ou technicien",
        "plural": "artisans et techniciens",
        "intent": "trouver un plombier, maçon, carreleur, électricien ou technicien fiable",
        "faq": [
            ("Puis-je contacter directement un artisan ?", "Oui, les profils référencés affichent des actions de contact rapide."),
            ("Les artisans Premium sont-ils priorisés ?", "Oui, les fiches Business et Premium gagnent en visibilité locale."),
        ],
    },
    "auto": {
        "module": BusinessProfile.Module.AUTO,
        "singular": "concessionnaire ou vendeur auto",
        "plural": "véhicules et pièces auto",
        "intent": "trouver un véhicule d'occasion, acheter des pièces auto ou un concessionnaire fiable",
        "faq": [
            ("Comment acheter un véhicule sur E-Shelle ?", "Consultez les offres auto locales ou contactez directement les vendeurs via WhatsApp."),
            ("Puis-je vendre ma voiture ?", "Oui, enregistrez votre business auto sur la plateforme pour lister vos véhicules."),
        ],
    },
    "auto-ecole": {
        "module": BusinessProfile.Module.AUTO,
        "singular": "auto-école",
        "plural": "auto-écoles",
        "intent": "trouver une auto-école, passer le permis de conduire ou suivre des cours de code de la route",
        "faq": [
            ("Comment s'inscrire dans une auto-école ?", "Contactez l'une des auto-écoles référencées sur la page de votre ville."),
            ("Proposez-vous des cours théoriques ?", "Oui, découvrez les formations au code de la route disponibles sur E-Shelle."),
        ],
    },
    "salons-coiffure": {
        "module": BusinessProfile.Module.GENERAL,
        "singular": "salon de coiffure ou beauté",
        "plural": "salons de coiffure et beauté",
        "intent": "trouver un salon de coiffure, faire une coiffure homme/femme, soins de beauté ou manucure",
        "faq": [
            ("Comment réserver dans un salon de coiffure ?", "Sélectionnez votre salon local et utilisez le contact WhatsApp direct pour réserver."),
            ("Quels services de beauté sont listés ?", "Coiffure, esthétique, onglerie et soins du visage selon les prestataires."),
        ],
    },
    "transport": {
        "module": BusinessProfile.Module.TRANSPORT,
        "singular": "agence de transport ou covoiturage",
        "plural": "agences de transport et covoiturage",
        "intent": "voyager en bus, trouver un trajet de covoiturage ou réserver un déplacement interurbain",
        "faq": [
            ("Comment réserver mon billet de bus ?", "Contactez directement les agences partenaires listées sur E-Shelle."),
            ("Comment fonctionne le covoiturage ?", "Proposez ou recherchez des trajets réguliers entre les grandes villes du Cameroun."),
        ],
    },
}


def geo_index(request):
    cities = _available_cities()
    services = SEO_SERVICE_MAP
    popular_pages = []
    for city in cities[:8]:
        for service_slug, service in services.items():
            count = _business_qs(city["slug"], service_slug, city["country_code"], city["name"]).count()
            if count:
                popular_pages.append({
                    "city": city, "label": _service_label(service), "count": count,
                    "url": reverse("business:geo_landing", args=[city["slug"], service_slug],
                                   query={"country": city["country_code"]} if city["country_code"] else None),
                })
    return render(
        request,
        "business/seo_geo_index.html",
        {
            "cities": cities,
            "services": services,
            "popular_pages": popular_pages[:24],
            "schema_json": json.dumps(_website_schema(request), ensure_ascii=False),
        },
    )


def geo_landing(request, city_slug, service_slug):
    country = country_code(request.GET.get("country", "").strip()[:100])
    query = {"country": country} if country else None
    if service_slug in SEO_SERVICE_ALIASES:
        return HttpResponsePermanentRedirect(
            reverse("business:geo_landing", args=[city_slug, SEO_SERVICE_ALIASES[service_slug]], query=query)
        )
    service = SEO_SERVICE_MAP.get(service_slug)
    if not service:
        raise Http404("Service SEO introuvable")

    city_name = _city_name_from_slug(city_slug, country)
    qs = _business_qs(city_slug, service_slug, country, city_name)
    districts = list(
        qs.exclude(district="")
        .values("district")
        .annotate(total=Count("id"))
        .order_by("-total", "district")[:16]
    )
    premium_businesses = qs.filter(plan__in=[BusinessProfile.Plan.BUSINESS, BusinessProfile.Plan.PREMIUM])
    related_pages = _related_pages(city_slug, service_slug, country, city_name)
    has_businesses = qs.exists()
    country_name = country_label(country)
    location = f"{city_name}, {country_name}" if country_name else city_name

    title = f"{service['plural'].capitalize()} à {location} - E-Shelle"
    description = (
        f"Trouvez des {service['plural']} à {location} sur E-Shelle. "
        "Consultez leurs offres et contactez les prestataires."
    )
    service_label = _service_label(service)
    if request.LANGUAGE_CODE == "en":
        title = f"{service_label} in {location} - E-Shelle"
        description = f"Find {service_label.lower()} in {location}, compare their offers and contact businesses on E-Shelle."
    canonical_path = reverse("business:geo_landing", args=[city_slug, service_slug], query=query)
    schema = _local_page_schema(request, city_name, service, qs[:12], canonical_path)

    return render(
        request,
        "business/seo_geo_landing.html",
        {
            "city_slug": city_slug,
            "city_name": city_name,
            "country_name": country_name,
            "assistant_country": country,
            "canonical_path": canonical_path,
            "service_slug": service_slug,
            "service": service,
            "service_label": service_label,
            "businesses": qs[:24],
            "has_businesses": has_businesses,
            "districts": districts,
            "premium_count": premium_businesses.count(),
            "related_pages": related_pages,
            "seo_title": title,
            "seo_description": description,
            "schema_json": json_ld(schema),
        },
    )


def _service_label(service):
    if get_language() == "en":
        return BusinessProfile(module=service["module"]).display_module
    return service["plural"]


def _business_qs(city_slug, service_slug, country="", city_name=""):
    service = SEO_SERVICE_MAP[service_slug]
    city_filter = Q(city__iexact=city_slug.replace("-", " ")) | Q(city__iexact=(city_name or _city_name_from_slug(city_slug, country)))
    profiles = (
        BusinessProfile.publicly_visible().filter(module=service["module"])
        .filter(city_filter)
        .order_by("-plan", "-boost_expires_at", "-leads_count", "-views_count", "name")
    )
    return profiles.filter(country_filter(country)) if country else profiles


def _available_cities():
    from .locations import market_country_filter

    rows = (
        BusinessProfile.publicly_visible().filter(market_country_filter())
        .exclude(city="")
        .values("city", "country")
        .annotate(total=Count("id"))
    )
    cities_map = {}
    for row in rows:
        raw_name = row["city"].strip()
        # Nettoyer les suffixes comme ", Cameroon" ou ", Cameroun"
        name = raw_name.split(",")[0].strip()
        # Normaliser en Title Case (ex: "douala" ou "DOUALA" -> "Douala")
        name = name.title()
        if not name:
            continue
        code = country_code((row["country"] or "").strip())
        
        # Clé unique combinant ville et pays pour éviter les doublons inter-pays
        key = (slugify(name), code)
        if key in cities_map:
            cities_map[key]["total"] += row["total"]
        else:
            cities_map[key] = {
                "name": name,
                "slug": slugify(name),
                "country": country_label(code),
                "country_code": code,
                "total": row["total"]
            }
            
    # Regrouper les villes par pays
    by_country = {}
    for city_info in cities_map.values():
        c = city_info["country_code"]
        if c not in by_country:
            by_country[c] = []
        by_country[c].append(city_info)
        
    # Trier les villes par total décroissant au sein de chaque pays
    for c in by_country:
        by_country[c] = sorted(by_country[c], key=lambda x: -x["total"])
        
    # Sélectionner au maximum 2 villes par pays
    diverse_cities = []
    for c in by_country:
        diverse_cities.extend(by_country[c][:2])
        
    # Trier la liste finale par nombre total de fiches
    return sorted(diverse_cities, key=lambda x: (-x["total"], x["name"]))


def _city_name_from_slug(city_slug, country=""):
    profiles = BusinessProfile.publicly_visible()
    if country:
        profiles = profiles.filter(country_filter(country))
    match = profiles.filter(city__iexact=city_slug.replace("-", " ")).values_list("city", flat=True).first()
    if not match and country:
        names = profiles.order_by().exclude(city="").values_list("city", flat=True).distinct()
        match = next((name for name in names if slugify(name) == city_slug), None)
    return match or city_slug.replace("-", " ").title()


def _related_pages(city_slug, current_service_slug, country="", city_name=""):
    pages = []
    for slug, service in SEO_SERVICE_MAP.items():
        if slug == current_service_slug:
            continue
        count = _business_qs(city_slug, slug, country, city_name).count()
        if count:
            url = reverse("business:geo_landing", args=[city_slug, slug], query={"country": country} if country else None)
            pages.append({"label": _service_label(service), "count": count, "url": url})
    return pages[:8]


def _absolute_url(request, path):
    return request.build_absolute_uri(path)


def _website_schema(request):
    return {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": "E-Shelle",
        "url": request.build_absolute_uri("/"),
        "potentialAction": {
            "@type": "SearchAction",
            "target": request.build_absolute_uri("/chat/?q={search_term_string}"),
            "query-input": "required name=search_term_string",
        },
    }


def _local_page_schema(request, city_name, service, businesses, canonical_path):
    page_url = _absolute_url(request, canonical_path)
    item_list = []
    for index, business in enumerate(businesses, start=1):
        country = country_code(business.country)
        address = {"@type": "PostalAddress", "addressLocality": business.city or city_name}
        if country:
            address["addressCountry"] = country
        item_list.append(
            {
                "@type": "ListItem",
                "position": index,
                "item": {
                    "@type": "Restaurant" if business.module == BusinessProfile.Module.RESTO else "LocalBusiness",
                    "name": business.display_name,
                    "description": business.display_description or business.display_promo_offer,
                    "address": address,
                    "telephone": business.phone or business.whatsapp,
                    "url": _absolute_url(request, business.get_absolute_url()),
                },
            }
        )
    return {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "CollectionPage",
                "name": f"{service['plural'].capitalize()} à {city_name}",
                "description": f"Page locale E-Shelle pour {service['intent']} à {city_name}.",
                "url": page_url,
            },
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "Accueil", "item": request.build_absolute_uri("/")},
                    {"@type": "ListItem", "position": 2, "name": "Local", "item": _absolute_url(request, reverse("business:geo_index"))},
                    {"@type": "ListItem", "position": 3, "name": city_name, "item": page_url},
                ],
            },
            {
                "@type": "ItemList",
                "name": f"Meilleurs {service['plural']} à {city_name}",
                "itemListElement": item_list,
            },
            {
                "@type": "FAQPage",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": question,
                        "acceptedAnswer": {"@type": "Answer", "text": answer},
                    }
                    for question, answer in service["faq"]
                ],
            },
        ],
    }
