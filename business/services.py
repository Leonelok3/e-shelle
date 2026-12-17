import re

from django.contrib.contenttypes.models import ContentType
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from .locations import country_code
from .models import BusinessCatalogItem, BusinessLeadEvent, BusinessProfile


MODULE_MODEL_MAP = {
    "gaz": ("gaz", "DepotGaz"),
    "resto": ("resto", "Restaurant"),
    "pressing": ("pressing", "Pressing"),
    "jobs": ("jobs", "OffreJob"),
    "sante_pro": ("sante", "ProfessionnelSante"),
    "sante_product": ("sante", "ProduitSante"),
    "annonces": ("annonces_cam", "ProfilVendeur"),
    "market": ("annonces_cam", "ProfilVendeur"),
    "agro": ("agro", "ActeurAgro"),
    "services": ("artisans", "ProfilArtisan"),
}

MODULE_ALIASES = {
    "sante_pro": BusinessProfile.Module.SANTE,
    "sante_product": BusinessProfile.Module.SANTE,
    "annonces": BusinessProfile.Module.MARKET,
    "market": BusinessProfile.Module.MARKET,
    "tibo": BusinessProfile.Module.BOUTIQUE,
    "artisans": BusinessProfile.Module.SERVICES,
}


def ensure_business_for_object(obj, module: str, defaults: dict | None = None) -> BusinessProfile:
    """Cree ou recupere le profil business global d'une fiche module."""
    defaults = defaults or {}
    module = _normalize_module(module)
    content_type = ContentType.objects.get_for_model(obj.__class__)
    source_country = (defaults.get("country") or _related_name(obj, "country", "pays")).strip()
    source_location = {}
    for field, names in (("city", ("city", "ville")), ("district", ("neighborhood", "quartier"))):
        if field in defaults:
            source_location[field] = defaults[field] or ""
        elif any(hasattr(obj, name) for name in names):
            source_location[field] = _related_name(obj, *names)
    profile, created = BusinessProfile.objects.get_or_create(
        content_type=content_type,
        object_id=obj.pk,
        defaults={
            "module": module,
            "name": defaults.get("name") or _read_attr(obj, "name", "nom", "titre", default=str(obj)),
            "slug": _read_attr(obj, "slug", default=""),
            "public_slug": defaults.get("public_slug") or "",
            **({"country": source_country} if source_country else {}),
            **source_location,
            "phone": defaults.get("phone") or _read_attr(obj, "phone", "telephone", default=""),
            "whatsapp": defaults.get("whatsapp") or _read_attr(obj, "whatsapp", default=""),
            "owner": defaults.get("owner") or _read_attr(obj, "owner", "gerant", default=None),
            "description": defaults.get("description") or _read_attr(obj, "description", default=""),
            "is_verified": bool(_read_attr(obj, "is_verified", default=False)),
            "is_active": bool(_read_attr(obj, "is_active", default=True)),
        },
    )
    if not created:
        changed = []
        sync_fields = {
            "name": defaults.get("name") or _read_attr(obj, "name", "nom", "titre", default=profile.name),
            "slug": _read_attr(obj, "slug", default=profile.slug),
            "phone": defaults.get("phone") or _read_attr(obj, "phone", "telephone", default=profile.phone),
            "whatsapp": defaults.get("whatsapp") or _read_attr(obj, "whatsapp", default=profile.whatsapp),
            "owner": defaults.get("owner") or _read_attr(obj, "owner", "gerant", default=profile.owner),
            "description": defaults.get("description") or _read_attr(obj, "description", default=profile.description),
            "is_verified": bool(_read_attr(obj, "is_verified", default=profile.is_verified)),
            "is_active": bool(_read_attr(obj, "is_active", default=profile.is_active)),
        }
        profile_country = country_code(profile.country)
        if source_country:
            if country_code(source_country) != profile_country:
                # Clear old locality data when the source moves to another country.
                sync_fields.update(country=source_country, city="", district="")
            sync_fields.update(source_location)
        elif profile_country in {"", "CM"}:
            # Legacy sector rows without a country carry Cameroon-specific locations.
            sync_fields.update(source_location)
        for field, value in sync_fields.items():
            if value is not None and getattr(profile, field) != value:
                setattr(profile, field, value)
                changed.append(field)
        if changed:
            changed.append("updated_at")
            profile.save(update_fields=changed)
    return profile


def _normalize_module(module: str) -> str:
    module = (module or BusinessProfile.Module.GENERAL).strip()
    if module in MODULE_ALIASES:
        return MODULE_ALIASES[module]
    valid = {choice[0] for choice in BusinessProfile.Module.choices}
    return module if module in valid else BusinessProfile.Module.GENERAL


def create_tracking_event(
    business: BusinessProfile,
    event_type: str,
    target_url: str,
    source: str = "chat",
    metadata: dict | None = None,
) -> BusinessLeadEvent:
    return BusinessLeadEvent.objects.create(
        business=business,
        event_type=event_type,
        target_url=target_url,
        source=source,
        metadata=metadata or {},
    )


@transaction.atomic
def create_lead_from_event(event, phone, consent=True):
    """Connecte un evenement business a ses contacts WhatsApp avec consentement trace."""
    from whatsapp_agent.models import ContactWhatsApp
    from whatsapp_commerce.models import BusinessWhatsAppContact

    digits = "".join(character for character in str(phone or "") if character.isdigit())
    if digits.startswith("00"):
        digits = digits[2:]
    national_number = digits[3:] if digits.startswith("237") else digits
    if len(national_number) != 9 or not national_number.startswith("6"):
        raise ValueError("Un numero camerounais valide est requis.")
    normalized_phone = f"+237{national_number}"

    metadata = event.metadata if isinstance(event.metadata, dict) else {}
    city = str(metadata.get("city") or event.business.city or "").strip()
    interest_value = metadata.get("interest", "")
    interests = interest_value if isinstance(interest_value, list) else [interest_value]
    tags = list(dict.fromkeys(value.strip() for value in [city, *map(str, interests)] if value and value.strip()))
    source = (event.source or "business_event")[:120]
    consent = bool(consent)

    business_contact, created = BusinessWhatsAppContact.objects.get_or_create(
        business=event.business,
        phone=normalized_phone,
        defaults={
            "marketing_opt_in": consent,
            "consent_marketing": consent,
            "consent_service": True,
            "consent_source": source if consent else "",
            "consented_at": timezone.now() if consent else None,
            "tags": tags,
        },
    )
    custom_fields = business_contact.custom_fields if isinstance(business_contact.custom_fields, dict) else {}
    custom_fields.update(
        {
            "source": source,
            "source_event_id": str(event.public_id),
            "city": city,
            "interest": interests,
        }
    )
    business_contact.custom_fields = custom_fields
    if not created:
        existing_tags = business_contact.tags if isinstance(business_contact.tags, list) else []
        business_contact.tags = list(dict.fromkeys([*existing_tags, *tags]))
        business_contact.consent_service = True
        if consent and not business_contact.opted_out_at:
            business_contact.marketing_opt_in = True
            business_contact.consent_marketing = True
            business_contact.consent_source = source
            business_contact.consented_at = timezone.now()
        business_contact.save(
            update_fields=[
                "tags",
                "custom_fields",
                "consent_service",
                "marketing_opt_in",
                "consent_marketing",
                "consent_source",
                "consented_at",
                "last_activity_at",
            ]
        )
    else:
        business_contact.save(update_fields=["custom_fields", "last_activity_at"])

    global_contact, global_created = ContactWhatsApp.objects.get_or_create(
        numero=normalized_phone,
        defaults={
            "ville": city,
            "groupe": ", ".join(str(value) for value in interests if value),
            "source": ContactWhatsApp.SOURCE_API,
            "consentement_confirme": consent,
            "consentement_source": source if consent else "",
            "consentement_le": timezone.now() if consent else None,
        },
    )
    if not global_created:
        if city and not global_contact.ville:
            global_contact.ville = city
        if tags:
            global_contact.groupe = ", ".join(
                dict.fromkeys(filter(None, [global_contact.groupe, *map(str, interests)]))
            )
        if consent and not global_contact.desinscrit:
            global_contact.consentement_confirme = True
            global_contact.consentement_source = source
            global_contact.consentement_le = timezone.now()
        global_contact.save()
    if global_contact.desinscrit and business_contact.opted_out_at is None:
        business_contact.opted_out_at = global_contact.desinscrit_le or timezone.now()
        business_contact.marketing_opt_in = False
        business_contact.consent_marketing = False
        business_contact.save(
            update_fields=["opted_out_at", "marketing_opt_in", "consent_marketing", "last_activity_at"]
        )
    return business_contact, global_contact


def handle_ai_phone_capture(user_message, business, lead_event=None):
    """Capture a Cameroon mobile number only when the user explicitly opts in."""
    phone_match = re.search(
        r"(?<!\d)(?:\+?237[\s().-]*)?6(?:[\s().-]*\d){8}(?!\d)",
        user_message or "",
    )
    if not phone_match:
        return None

    text = (user_message or "").casefold()
    explicit_yes = re.search(r"\b(?:oui|ok|d'accord|j'accepte|je confirme)\b", text)
    explicit_no = re.search(r"\b(?:non|stop|pas de promo|ne veux pas|ne souhaite pas)\b", text)
    if not explicit_yes or explicit_no:
        return None
    if lead_event is not None and lead_event.business_id != business.pk:
        raise ValueError("L'evenement de suivi ne correspond pas au business.")

    if lead_event is None:
        interests = [business.module, business.get_module_display().casefold(), business.name]
        if business.module == BusinessProfile.Module.RESTO:
            interests.append("restaurant")
        lead_event = create_tracking_event(
            business,
            BusinessLeadEvent.EventType.WHATSAPP,
            business.whatsapp_url(),
            source="e_shelle_ai",
            metadata={
                "city": business.city,
                "interest": interests,
                "consent": "marketing_opt_in",
            },
        )
    phone = phone_match.group(0)
    business_contact, _ = create_lead_from_event(lead_event, phone, consent=True)
    if not business_contact.marketing_opt_in:
        return "Ce numero est desinscrit des promotions et ne peut pas etre ajoute a la liste."
    return f"Parfait, j'ai bien noté {phone} pour les promos de {business.display_name}."


def iter_campaign_contacts(business, city="", interest=""):
    """Yield opted-in business contacts matching city and interest tags."""
    from whatsapp_commerce.models import BusinessWhatsAppContact

    contacts = BusinessWhatsAppContact.objects.filter(
        business=business,
        marketing_opt_in=True,
        consent_marketing=True,
        opted_out_at__isnull=True,
    ).order_by("-last_activity_at")
    city = (city or "").strip().casefold()
    interest = (interest or "").strip().casefold()
    for contact in contacts.iterator(chunk_size=1000):
        tags = contact.tags if isinstance(contact.tags, list) else []
        custom_fields = contact.custom_fields if isinstance(contact.custom_fields, dict) else {}
        searchable = " ".join(
            [*(str(tag) for tag in tags), str(custom_fields.get("city", ""))]
        ).casefold()
        if city and city not in searchable:
            continue
        if interest and interest not in searchable:
            continue
        yield contact


def get_audience_for_campaign(business, city="", interest=""):
    """Return only the selected business's filtered, consented audience."""
    from whatsapp_commerce.models import BusinessWhatsAppContact

    contacts = BusinessWhatsAppContact.objects.filter(
        business=business,
        marketing_opt_in=True,
        consent_marketing=True,
        opted_out_at__isnull=True,
    ).order_by("-last_activity_at")

    city = (city or "").strip().casefold()
    interest = (interest or "").strip().casefold()
    if city:
        contacts = contacts.filter(
            Q(custom_fields__city__icontains=city)
            | Q(display_name__icontains=city)
            | Q(tags__icontains=city)
        )
    if interest:
        contacts = contacts.filter(
            Q(tags__icontains=interest)
            | Q(custom_fields__interest__icontains=interest)
            | Q(custom_fields__city__icontains=interest)
        )
    return contacts


@transaction.atomic
def generate_campaign_links(campaign):
    """Create or reuse one tracked redirect link per consented audience contact."""
    import secrets
    import string

    from django.utils.text import slugify
    from whatsapp_agent.models import CampaignLinkClick

    if not campaign.business_id:
        raise ValueError("La campagne doit etre liee a un business.")

    base_slug = slugify(campaign.business.slug or campaign.business.name) or "biz"
    prefix = f"{base_slug[:3]}{campaign.pk}-"
    alphabet = string.ascii_lowercase + string.digits
    base_url = getattr(settings, "SITE_URL", "https://e-shelle.com").rstrip("/")
    links = []
    for contact in get_audience_for_campaign(
        campaign.business,
        campaign.filtre_ville,
        campaign.audience_interest,
    ):
        existing = CampaignLinkClick.objects.filter(campaign=campaign, contact=contact).first()
        if existing is None:
            for _ in range(20):
                short_code = prefix[:16] + "".join(secrets.choice(alphabet) for _ in range(4))
                if not CampaignLinkClick.objects.filter(short_code=short_code).exists():
                    existing = CampaignLinkClick.objects.create(
                        campaign=campaign,
                        contact=contact,
                        short_code=short_code,
                    )
                    break
            if existing is None:
                raise RuntimeError("Impossible de generer un code de suivi WhatsApp unique.")
        links.append(
            {
                "phone": contact.phone,
                "link": f"{base_url}/r/{existing.short_code}/",
                "contact": contact,
                "click": existing,
            }
        )
    return links


def record_business_impression(
    business: BusinessProfile,
    source: str = "chat",
    metadata: dict | None = None,
) -> None:
    """Compte une vue quand une fiche business est affichee dans l'agent."""
    event = create_tracking_event(
        business,
        BusinessLeadEvent.EventType.VIEW,
        "",
        source=source,
        metadata=metadata or {},
    )
    record_event_hit(event)


@transaction.atomic
def record_event_hit(event: BusinessLeadEvent, request=None) -> str:
    """Compte le clic puis retourne l'URL finale."""
    business = BusinessProfile.objects.select_for_update().get(pk=event.business_id)

    if event.event_type == BusinessLeadEvent.EventType.VIEW:
        business.views_count += 1
        fields = ["views_count", "updated_at"]
    elif event.event_type == BusinessLeadEvent.EventType.WHATSAPP:
        business.whatsapp_clicks += 1
        business.leads_count += 1
        fields = ["whatsapp_clicks", "leads_count", "updated_at"]
    elif event.event_type == BusinessLeadEvent.EventType.PHONE:
        business.phone_clicks += 1
        business.leads_count += 1
        fields = ["phone_clicks", "leads_count", "updated_at"]
    elif event.event_type == BusinessLeadEvent.EventType.DETAIL:
        business.detail_clicks += 1
        fields = ["detail_clicks", "updated_at"]
    else:
        business.leads_count += 1
        fields = ["leads_count", "updated_at"]

    business.save(update_fields=fields)
    if request:
        event.ip_address = _client_ip(request)
        event.user_agent = request.META.get("HTTP_USER_AGENT", "")[:300]
        event.save(update_fields=["ip_address", "user_agent"])
    return event.target_url or "/"


def build_tracked_actions(
    obj,
    module: str,
    urls: dict,
    source: str = "chat",
    metadata: dict | None = None,
    record_view: bool = False,
) -> dict:
    """Cree les evenements de tracking et retourne des URLs traquees."""
    profile = ensure_business_for_object(obj, module)
    if record_view:
        record_business_impression(profile, source=source, metadata=metadata)

    tracked = {}
    event_map = {
        "primary_url": BusinessLeadEvent.EventType.WHATSAPP,
        "secondary_url": BusinessLeadEvent.EventType.PHONE,
        "url": BusinessLeadEvent.EventType.DETAIL,
    }
    for key, event_type in event_map.items():
        target = urls.get(key)
        if target:
            event = create_tracking_event(profile, event_type, target, source=source, metadata=metadata)
            tracked[key] = event.tracking_url()
    return tracked


def collect_business_items(business: BusinessProfile, limit: int = 24) -> list[dict]:
    """Retourne les produits/services/offres affichables sur la vitrine publique."""
    from .product_seo import catalogue_price, catalogue_price_label, offer_path, offer_type, stock_schema

    manual_items = []
    queryset = business.catalog_items.filter(is_active=True).order_by("order", "-created_at")
    for item in queryset[:limit]:
        entry = item.to_public_item()
        price = catalogue_price(item.display_price_label)
        path = offer_path(business.public_slug, item.pk) if business.public_slug else ""
        entry.update({
            "detail_url": path, "schema_type": offer_type(item.item_type),
            "canonical_offer": settings.SITE_URL.rstrip("/") + path if path else "",
            "price": catalogue_price_label(item.display_price_label, price) or entry["price"],
            "price_raw": format(price[0], "f") if price else "", "price_currency": price[1] if price else "",
            "availability": stock_schema(item.stock_quantity) if item.item_type == "product" else "",
        })
        manual_items.append(entry)
    if not business.catalog_video_enabled:
        for item in manual_items:
            item["video"] = ""
    if business.module == BusinessProfile.Module.IMMOBILIER:
        from immobilier_cameroun.agency import agency_assistant_phone, agency_contact_path, public_agency_properties

        listings = list(public_agency_properties(business).prefetch_related("photos")[:limit])
        if listings:
            route_to_assistant = bool(agency_assistant_phone(business.pk))
            properties = []
            for listing in listings:
                item = _item_direct_listing(listing, "Bien immobilier", "Immobilier")
                if route_to_assistant:
                    item["contact_url"] = agency_contact_path(listing)
                properties.append(item)
            return properties + manual_items[:limit - len(properties)]
    remaining = max(limit - len(manual_items), 0)
    if remaining <= 0:
        return manual_items

    obj = business.content_object
    if not obj:
        return manual_items

    model_name = obj.__class__.__name__
    if model_name == "ActeurAgro":
        return manual_items + _items_agro_actor(obj, business, remaining)
    if model_name == "ProfilVendeur":
        return manual_items + _items_market_seller(obj, remaining)
    if model_name == "Annonce":
        return manual_items + [_item_announcement(obj)]
    if model_name == "Restaurant":
        return manual_items + _items_restaurant(obj, remaining)
    if model_name == "Pressing":
        return manual_items + _items_pressing(obj, remaining)
    if model_name == "DepotGaz":
        return manual_items + _items_gaz_depot(obj)[:remaining]
    if model_name == "ProfessionnelSante":
        return manual_items + _items_sante_pro(obj, business, remaining)
    if model_name == "ProduitSante":
        return manual_items + [_item_sante_product(obj)]
    if model_name == "OffreJob":
        return manual_items + [_item_job_offer(obj)]
    if model_name == "ProfilArtisan":
        return manual_items + _items_artisan(obj, remaining)
    if model_name == "Vehicule":
        return manual_items + [_item_direct_listing(obj, "Vehicule", "Auto")]
    if model_name == "Bien":
        from immobilier_cameroun.models import StatutBien

        if obj.statut != StatutBien.PUBLIE or obj.agence_id not in (None, business.pk):
            return manual_items
        return manual_items + [_item_direct_listing(obj, "Bien immobilier", "Immobilier")]
    if model_name == "Product":
        return manual_items + [_item_tibo_product(obj)]
    return manual_items


def _items_agro_actor(actor, business, limit):
    try:
        from agro.models import ProduitAgro
    except Exception:
        return []
    qs = (
        ProduitAgro.objects.filter(acteur=actor, statut="publie")
        .select_related("categorie")
        .order_by("-date_creation")[:limit]
    )
    return [
        {
            "type": "Produit agro",
            "title": p.nom,
            "description": p.description[:140],
            "price": _money(p.prix_unitaire, getattr(p, "devise", "XAF"), suffix=f"/{getattr(p, 'unite_mesure', '')}".rstrip("/")),
            "image": _image_url(p, "image_principale"),
            "url": _safe_url(p),
            "contact_url": business.whatsapp_url(f"Bonjour {business.name}, je suis interesse par {p.nom} vu sur E-Shelle."),
            "meta": getattr(p.categorie, "nom", ""),
        }
        for p in qs
    ]


def _items_market_seller(profile, limit):
    try:
        from annonces_cam.models import Annonce
    except Exception:
        return []
    qs = Annonce.objects.actives_du_vendeur(profile.user).order_by("-est_mise_en_avant", "-date_publication")[:limit]
    items = []
    for annonce in qs:
        photo = annonce.photo_principale()
        items.append(
            {
                "type": "Annonce",
                "title": annonce.titre,
                "description": annonce.description[:140],
                "price": annonce.prix_formate,
                "image": _image_url(photo, "image") if photo else "",
                "url": _safe_url(annonce),
                "contact_url": annonce.get_whatsapp_url(),
                "meta": annonce.ville,
            }
        )
    return items


def _item_announcement(annonce):
    photo = getattr(annonce, "photo_principale", None)
    if callable(photo):
        photo = photo()
    return {
        "type": "Annonce",
        "title": annonce.titre,
        "description": annonce.description[:140],
        "price": annonce.prix_formate,
        "image": _image_url(photo, "image") if photo else "",
        "url": _safe_url(annonce),
        "contact_url": annonce.get_whatsapp_url(),
        "meta": annonce.ville,
    }


def _items_restaurant(restaurant, limit):
    qs = restaurant.dishes.filter(is_active=True).select_related("category").order_by("-is_popular", "order", "name")[:limit]
    return [
        {
            "type": "Plat",
            "title": dish.name,
            "description": dish.description,
            "price": dish.formatted_price,
            "image": _image_url(dish, "image"),
            "url": reverse("resto:restaurant_detail", kwargs={"slug": restaurant.slug}),
            "contact_url": restaurant.whatsapp_url(dish.name),
            "meta": getattr(dish.category, "name", ""),
        }
        for dish in qs
    ]


def _items_pressing(pressing, limit):
    qs = pressing.services.filter(disponible=True).select_related("categorie").order_by("ordre", "nom")[:limit]
    return [
        {
            "type": "Service pressing",
            "title": service.nom,
            "description": getattr(service.categorie, "nom", "") or "Service disponible",
            "price": service.prix_display,
            "image": _image_url(pressing, "photo"),
            "url": reverse("pressing:detail", kwargs={"slug": pressing.slug}),
            "contact_url": pressing.whatsapp_commande_url(f"{service.nom} x1"),
            "meta": service.get_unite_display(),
        }
        for service in qs
    ]


def _items_gaz_depot(depot):
    items = []
    prices = [("Bouteille 6 kg", depot.prix_6kg), ("Bouteille 12 kg", depot.prix_12kg), ("Bouteille 15 kg", depot.prix_15kg)]
    for title, price in prices:
        if not price:
            continue
        items.append(
            {
                "type": "Gaz",
                "title": title,
                "description": depot.description or "Commande de gaz avec contact direct.",
                "price": f"{price:,} FCFA".replace(",", " "),
                "image": _image_url(depot, "photo"),
                "url": reverse("gaz:detail", kwargs={"slug": depot.slug}),
                "contact_url": depot.whatsapp_url,
                "meta": getattr(depot.ville, "nom", ""),
            }
        )
    if not items:
        items.append(
            {
                "type": "Service gaz",
                "title": "Commande de gaz",
                "description": depot.description or "Contactez le depot pour verifier les prix et la disponibilite.",
                "price": "Prix a confirmer",
                "image": _image_url(depot, "photo"),
                "url": reverse("gaz:detail", kwargs={"slug": depot.slug}),
                "contact_url": depot.whatsapp_url,
                "meta": getattr(depot.ville, "nom", ""),
            }
        )
    return items


def _items_sante_pro(pro, business, limit):
    try:
        from sante.models import ProduitSante
    except Exception:
        return []
    qs = ProduitSante.objects.filter(is_active=True)
    if pro.auteur_id:
        qs = qs.filter(auteur=pro.auteur)
    else:
        qs = qs.filter(telephone=pro.telephone)
    qs = qs.order_by("-is_featured", "-created_at")[:limit]
    items = [_item_sante_product(product) for product in qs]
    if items:
        return items
    return [
        {
            "type": "Service sante",
            "title": pro.get_type_pro_display(),
            "description": pro.description or "Contactez ce professionnel de sante depuis E-Shelle.",
            "price": "Sur rendez-vous",
            "image": "",
            "url": reverse("sante:detail_professionnel", kwargs={"slug": pro.slug}),
            "contact_url": business.whatsapp_url(),
            "meta": getattr(pro.ville, "nom", ""),
        }
    ]


def _item_sante_product(product):
    return {
        "type": "Produit sante",
        "title": product.titre,
        "description": product.description[:140],
        "price": product.prix_display,
        "image": _image_url(product, "image"),
        "url": _safe_url(product),
        "contact_url": product.commande_whatsapp_url,
        "meta": getattr(product.ville, "nom", ""),
    }


def _item_job_offer(offer):
    return {
        "type": "Offre d'emploi",
        "title": offer.titre,
        "description": offer.description[:140],
        "price": offer.salaire_display,
        "image": _image_url(offer, "logo"),
        "url": _safe_url(offer),
        "contact_url": offer.whatsapp_url,
        "meta": getattr(offer.ville, "nom", ""),
    }


def _items_artisan(artisan, limit):
    realisations = artisan.realisations.all()[:limit]
    items = [
        {
            "type": "Realisation",
            "title": realisation.titre,
            "description": realisation.description or artisan.description[:140],
            "price": "Devis sur demande",
            "image": _image_url(realisation, "image"),
            "url": _safe_url(artisan),
            "contact_url": artisan.whatsapp_url,
            "meta": getattr(artisan.ville, "nom", ""),
        }
        for realisation in realisations
    ]
    if items:
        return items
    metiers = ", ".join(artisan.metiers.values_list("nom", flat=True)[:3])
    return [
        {
            "type": "Service artisan",
            "title": metiers or "Travaux et services",
            "description": artisan.description or "Contactez cet artisan depuis E-Shelle.",
            "price": "Devis sur demande",
            "image": _image_url(artisan, "photo"),
            "url": _safe_url(artisan),
            "contact_url": artisan.whatsapp_url,
            "meta": getattr(artisan.ville, "nom", ""),
        }
    ]


def _item_direct_listing(obj, item_type, default_meta):
    title = _read_attr(obj, "titre", "nom", "name", default=str(obj))
    description = _read_attr(obj, "description", default="") or ""
    price = _read_attr(obj, "prix_formate", default="")
    contact = ""
    if hasattr(obj, "get_whatsapp_url"):
        try:
            contact = obj.get_whatsapp_url()
        except Exception:
            contact = ""
    return {
        "type": item_type,
        "title": title,
        "description": description[:140],
        "price": price or "Prix a discuter",
        "image": _primary_photo_url(obj),
        "url": _safe_url(obj),
        "contact_url": contact,
        "meta": _read_attr(obj, "ville", default=default_meta),
    }


def _item_tibo_product(product):
    image_obj = product.primary_image() if hasattr(product, "primary_image") else None
    return {
        "type": "Produit",
        "title": product.title,
        "description": getattr(product, "short_description", "") or getattr(product, "description", "")[:140],
        "price": _money(product.price),
        "image": image_obj.url if image_obj else "",
        "url": _safe_url(product),
        "contact_url": "",
        "meta": getattr(getattr(product, "category", None), "name", "Boutique"),
    }


def _safe_url(obj):
    if hasattr(obj, "get_absolute_url"):
        try:
            return obj.get_absolute_url()
        except Exception:
            return ""
    return ""


def _image_url(obj, field_name):
    image = getattr(obj, field_name, None) if obj else None
    if not image:
        return ""
    try:
        return image.url
    except Exception:
        return ""


def _primary_photo_url(obj):
    photo = getattr(obj, "photo_principale", None)
    if callable(photo):
        try:
            photo = photo()
        except Exception:
            photo = None
    if photo:
        return _image_url(photo, "image")
    return ""


def _money(value, currency="XAF", suffix=""):
    if value in (None, ""):
        return "Prix a discuter"
    try:
        amount = f"{float(value):,.0f}".replace(",", " ")
    except Exception:
        amount = str(value)
    return f"{amount} {currency}{suffix}".strip()


@transaction.atomic
def record_provider_plan_payment(
    business: BusinessProfile,
    plan,
    paid_by,
    amount_xaf: int,
    payment_method: str = "OTHER",
    *,
    test_mode: bool = False,
    manual_payment: dict | None = None,
    already_activated: bool = False,
):
    """
    Point d'integration paiement.
    A appeler quand un prestataire paie Pro/Business/Premium.
    Cree la transaction billing, active le plan business et genere la commission affilié.
    """
    from billing.affiliates import create_commission_for_transaction
    from billing.models import Transaction

    locked = BusinessProfile.objects.select_for_update().get(pk=business.pk, owner_id=paid_by.pk)
    for name in ("plan", "subscription_expires_at", "boost_expires_at"):
        setattr(business, name, getattr(locked, name))
    previous_payment = provider_subscription_payments(business).exists()

    tx = Transaction.objects.create(
        user=paid_by,
        amount=amount_xaf,
        currency="XAF",
        type="CREDIT",
        status="COMPLETED",
        payment_method=(
            payment_method
            if payment_method in dict(Transaction.PAYMENT_METHOD_CHOICES)
            else "MOBILE_MONEY"
            if payment_method in {"MOMO_MANUAL", "ONLINE"}
            else "OTHER"
        ),
        description=f"Abonnement prestataire E-Shelle - {plan.name}",
        metadata={
            "business_id": business.id,
            "business_name": business.name,
            "provider_plan": plan.code,
            "provider_plan_name": plan.name,
            "provider_country": business.country,
            "commission_base": str(amount_xaf),
            "product_type": "provider_subscription_test" if test_mode else "provider_subscription",
            "provider_payment_cycle": "renewal" if previous_payment else "activation",
            **({"provider_manual_payment": manual_payment} if manual_payment else {}),
        },
    )
    if not already_activated:
        business.activate_plan(
            plan.plan_level,
            plan.duration_days,
            ai_credits=plan.included_ai_credits,
        )
        if plan.included_boost_days:
            business.activate_boost(plan.included_boost_days)
    update_fields = ["updated_at"]
    if plan.monthly_price_xaf > 0:
        # Un vrai paiement confirme -> badge Verifie, ce n'est plus un essai gratuit.
        business.is_verified = True
        business.is_trial = False
        update_fields += ["is_verified", "is_trial"]
    business.save(update_fields=update_fields)
    if amount_xaf > 0 and not test_mode:
        create_commission_for_transaction(tx)
    return tx


def provider_subscription_payments(business):
    from billing.models import Transaction

    return Transaction.objects.filter(
        user_id=business.owner_id, status="COMPLETED", amount__gt=0,
        metadata__business_id=business.pk, metadata__product_type="provider_subscription",
    )


def claim_manual_provider_reference(business, reference):
    from .models import ManualProviderPaymentReference

    normalized = reference.strip().lower()
    if normalized:
        _, created = ManualProviderPaymentReference.objects.get_or_create(business=business, reference=normalized)
        if not created:
            raise ValueError("Cette référence d’encaissement a déjà été utilisée pour cette fiche.")


def activate_provider_whatsapp_payment(payment):
    """Activate a provider subscription only after its CamPay payment is verified."""
    from decimal import Decimal, InvalidOperation
    from .models import ProviderPlan

    with transaction.atomic():
        from payments.models import Transaction

        payment = Transaction.objects.select_for_update().get(pk=payment.pk)
        metadata = payment.metadata or {}
        if metadata.get("product_type") not in {
            "provider_whatsapp_onboarding",
            "provider_subscription",
        }:
            return False

        business_id = metadata.get("provider_whatsapp_business_id")
        plan_code = metadata.get("provider_whatsapp_plan_code") or metadata.get("provider_plan_code")
        if (
            not isinstance(business_id, int)
            or isinstance(business_id, bool)
            or not isinstance(plan_code, str)
            or payment.utilisateur_id is None
        ):
            return False
        plan = ProviderPlan.objects.filter(
            code=plan_code,
            is_active=True,
            plan_level__in=[
                BusinessProfile.Plan.PRO,
                BusinessProfile.Plan.BUSINESS,
                BusinessProfile.Plan.PREMIUM,
            ],
        ).first()
        if plan is None:
            return False
        try:
            expected_amount = Decimal(str(metadata.get("provider_whatsapp_amount_xaf")))
        except (InvalidOperation, TypeError, ValueError):
            return False
        verification = metadata.get("campay") or {}
        if (
            payment.devise != "XAF"
            or payment.montant != expected_amount
            or payment.montant != plan.monthly_price_xaf
            or payment.statut not in {"pending_awaiting_manual_validation", "succes"}
            or payment.methode != "campay"
            or verification.get("provider_status") != "SUCCESSFUL"
            or not verification.get("verified_at")
            or verification.get("mode") not in {"production", "sandbox"}
            or (getattr(settings, "CAMPAY_MODE", "sandbox").lower() == "production" and verification.get("mode") != "production")
        ):
            return False
        if metadata.get("provider_subscription_activated_at"):
            return True

        business = BusinessProfile.objects.select_for_update().filter(
            pk=business_id,
            owner_id=payment.utilisateur_id,
        ).first()
        if business is None:
            return False

        billing_transaction = record_provider_plan_payment(
            business=business,
            plan=plan,
            paid_by=payment.utilisateur,
            amount_xaf=int(payment.montant),
            payment_method="MOBILE_MONEY",
            test_mode=verification.get("mode") == "sandbox",
        )
        if getattr(settings, "CREATOR_STUDIO_ENABLED", False) and verification.get("mode") == "production":
            from social_studio.creator_affiliation import record_capture

            record_capture(payment, billing_transaction)

        metadata["provider_subscription_activated_at"] = timezone.now().isoformat()
        if metadata.get("product_type") == "provider_whatsapp_onboarding":
            metadata["provider_whatsapp_activated_at"] = metadata["provider_subscription_activated_at"]
        payment.metadata = metadata
        payment.save(update_fields=["metadata", "updated_at"])
    return True


def verified_provider_whatsapp_payment(business):
    """Return a successful CamPay payment or an admin-issued manual activation code."""
    from payments.models import Transaction

    matches = Transaction.objects.filter(
        utilisateur_id=business.owner_id,
        type_tx="abonnement",
        statut__in=("pending_awaiting_manual_validation", "succes"),
        metadata__product_type="provider_whatsapp_onboarding",
        metadata__provider_whatsapp_business_id=business.pk,
        metadata__provider_whatsapp_activated_at__isnull=False,
    ).filter(
        Q(methode="campay", metadata__campay__provider_status="SUCCESSFUL")
        | (
            Q(
                methode="manual",
                metadata__provider_whatsapp_manual_approved_at__isnull=False,
            )
            & (
                Q(metadata__provider_whatsapp_activation_code_id__isnull=False)
                | Q(metadata__provider_whatsapp_payment_request_id__isnull=False)
            )
        )
    )
    if settings.CAMPAY_MODE == "production":
        matches = matches.filter(Q(metadata__campay__mode__isnull=True) | ~Q(methode="campay", metadata__campay__mode="sandbox"))
    return matches.order_by("-created_at").first()


def _read_attr(obj, *names, default=None):
    for name in names:
        if hasattr(obj, name):
            value = getattr(obj, name)
            return value() if callable(value) and name.startswith("get_") else value
    return default


def _related_name(obj, *names):
    for name in names:
        value = getattr(obj, name, None)
        if value is None:
            continue
        if isinstance(value, str):
            return value
        return getattr(value, "name", getattr(value, "nom", str(value)))
    return ""


def _client_ip(request):
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")
