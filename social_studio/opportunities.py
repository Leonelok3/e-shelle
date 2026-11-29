from datetime import date, datetime, time, timedelta
from hashlib import sha256
import json

from django.core import signing
from django.db.models import F
from django.utils import formats, timezone

from business.models import BusinessCatalogItem, BusinessProfile
from immobilier_cameroun.agency import is_estate_agency, public_agency_properties
from salonhub.bookings.utils import get_available_slots
from whatsapp_commerce.bookings import HORIZON, booking_service_for_item, owner_services
from whatsapp_commerce.models import WhatsAppCatalogChange
from whatsapp_commerce.offer_tracking import offer_connection

from .offers import find_offer


SALT = "social-studio-opportunity"
RESTOCK_WINDOW = timedelta(days=7)
RESTOCK = "stock"
VISIT = "visite"
BOOKING = "rdv"


def opportunity_key(payload):
    return sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def available_agenda(offer, connection=None):
    connection = connection or offer_connection(offer.business)
    if not connection or not connection.activation.booking_service_id:
        return None
    activation = connection.activation
    if offer.kind == "bien" and is_estate_agency(offer.business):
        return owner_services(offer.business.owner_id).select_related("salon").filter(pk=activation.booking_service_id).first()
    item = offer.business.catalog_items.filter(pk=offer.pk, item_type=BusinessCatalogItem.ItemType.SERVICE).first()
    return booking_service_for_item(activation, offer.business, item) if item else None


def bookable_times(service, day):
    return [slot for slot in get_available_slots(service.salon, day, service) if not (slot.second or slot.microsecond)]


def selected_times(service, day):
    times = []
    for hour in bookable_times(service, day):
        when = datetime.combine(day, hour)
        if times and when < times[-1] + timedelta(minutes=service.duration_minutes):
            continue
        times.append(when)
        if len(times) == 2:
            break
    return [when.strftime("%H:%M") for when in times]


def agenda_payload(offer, service, day, slots):
    return {
        "kind": VISIT if offer.kind == "bien" else BOOKING, "offer": offer.key,
        "day": day.isoformat(), "service": service.pk, "duration": service.duration_minutes, "slots": slots,
    }


def restock_changes(owner):
    return WhatsAppCatalogChange.objects.filter(
        business__owner=owner, item__business__owner=owner, item__stock_quantity__gt=0,
        item__is_active=True, changes__Stock__0=0, changes__Stock__1__gt=0,
        item__item_type__in=(BusinessCatalogItem.ItemType.PRODUCT, BusinessCatalogItem.ItemType.MENU),
        created_at__gte=timezone.now() - RESTOCK_WINDOW,
    ).filter(item__business_id=F("business_id")).order_by("-created_at", "-pk")


def live_restock(owner, offer_id):
    return restock_changes(owner).filter(item_id=offer_id).first()


def check_opportunity(offer, payload, scheduled_at=None):
    if not payload:
        return ""
    if not offer or offer.key != payload.get("offer"):
        return "L’offre de cette opportunité doit être publiée pour continuer."
    kind = payload.get("kind")
    if kind == RESTOCK and offer.kind == "article":
        event = live_restock(offer.business.owner, offer.pk)
        if not event or event.pk != payload.get("event"):
            return "Le retour en stock a expiré ou le produit n’est plus disponible. Cherche une nouvelle opportunité."
        if scheduled_at and scheduled_at >= event.created_at + RESTOCK_WINDOW:
            return "Planifie la diffusion dans les sept jours suivant ce retour en stock."
        return ""
    if kind not in (VISIT, BOOKING) or (kind == VISIT) != (offer.kind == "bien"):
        return "Cette opportunité doit être recréée."
    service = available_agenda(offer)
    if not service or service.pk != payload.get("service") or service.duration_minutes != payload.get("duration"):
        return "L’agenda associé a changé. Recrée la campagne depuis les opportunités."
    day = date.fromisoformat(payload["day"])
    live = {slot.strftime("%H:%M") for slot in bookable_times(service, day)}
    advertised = payload["slots"]
    if not advertised or not set(advertised) <= live:
        return "Un créneau annoncé a été pris ou est passé. Prépare une nouvelle campagne avec les disponibilités actuelles."
    if scheduled_at:
        first = timezone.make_aware(datetime.combine(day, time.fromisoformat(min(advertised))))
        if scheduled_at >= first:
            return "Planifie la diffusion avant le premier créneau annoncé."
    return ""


def candidate_agendas(business, offer_key=""):
    if offer_key:
        offer = find_offer(business.owner, offer_key)
        if offer and offer.business.pk == business.pk:
            yield offer
    elif is_estate_agency(business):
        for listing in public_agency_properties(business).order_by("-created_at", "-pk")[:1]:
            offer = find_offer(business.owner, f"bien-{listing.pk}")
            if offer:
                yield offer
    else:
        items = business.catalog_items.filter(item_type=BusinessCatalogItem.ItemType.SERVICE, is_active=True)
        for item in items.order_by("order", "pk")[:12]:
            offer = find_offer(business.owner, f"article-{item.pk}")
            if offer:
                yield offer


def discoveries(owner, days, business_id=None, offer_key=""):
    profiles = BusinessProfile.publicly_visible().filter(owner=owner).exclude(public_slug="")
    if business_id:
        profiles = profiles.filter(pk=business_id)
    used = set()
    for business in profiles.order_by("pk")[:20]:
        connection = offer_connection(business)
        if not connection or not connection.activation.booking_service_id:
            continue
        for offer in candidate_agendas(business, offer_key):
            service = available_agenda(offer, connection)
            if not service or service.salon_id in used:
                continue
            for day in days:
                slots = selected_times(service, day)
                if slots:
                    used.add(service.salon_id)
                    yield offer, agenda_payload(offer, service, day, slots)
                    break
            if service.salon_id in used:
                break
    changes = restock_changes(owner).filter(business__in=profiles)
    seen = set()
    for change in changes[:100]:
        if change.item_id in seen:
            continue
        seen.add(change.item_id)
        offer = find_offer(owner, f"article-{change.item_id}")
        if offer and (not offer_key or offer.key == offer_key):
            yield offer, {"kind": RESTOCK, "offer": offer.key, "event": change.pk}


def describe(payload):
    if payload["kind"] == RESTOCK:
        return "Retour en stock", "L’offre est de nouveau disponible."
    day = date.fromisoformat(payload["day"])
    hours = " et ".join(payload["slots"])
    label = "Visites à proposer" if payload["kind"] == VISIT else "Rendez-vous à proposer"
    return label, f"{formats.date_format(day, 'l j F')} à {hours}"


def token_for(owner, payload):
    return signing.dumps({"owner": owner.pk, "opportunity": payload}, salt=SALT)


def read_token(owner, token):
    data = signing.loads(token, salt=SALT, max_age=3600)
    if data["owner"] != owner.pk:
        raise signing.BadSignature("Wrong account")
    payload = data["opportunity"]
    if payload["kind"] != RESTOCK:
        day = date.fromisoformat(payload["day"])
        today = timezone.localdate()
        if not today <= day < today + timedelta(days=HORIZON):
            raise signing.BadSignature("Day no longer available")
    return payload
