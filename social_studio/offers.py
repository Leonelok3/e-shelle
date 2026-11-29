from urllib.parse import urlencode, urljoin

from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError
from django.db.models import F

from adgen.services.studio_offers import owned_offers

from .models import SocialPost


SOCIAL_OFFER_SALT = "eshelle-social-post-offer"


def find_offer(owner, key):
    return next(iter(owned_offers(owner, key)), None) if key else None


def current_offer(brief):
    if not brief.offer_id or not brief.business_id:
        return None
    offer = find_offer(brief.owner, f"{brief.offer_kind}-{brief.offer_id}")
    return offer if offer and offer.business.pk == brief.business_id else None


def public_url(path):
    return urljoin(settings.SITE_URL.rstrip("/") + "/", path)


def photo_urls(offer):
    return [public_url(photo.url) for photo in offer.photos if photo] if offer else []


def offer_warning(post, offer, scheduled_at=None):
    if not post.brief.offer_id:
        return ""
    if not offer:
        return "Cette offre n’est plus disponible sur ta fiche publique. Rétablis-la avant de diffuser ce contenu."
    if post.brief.opportunity:
        from .opportunities import check_opportunity

        warning = check_opportunity(offer, post.brief.opportunity, scheduled_at)
        if warning:
            return warning
    if not post.reviewed_price:
        return f"Vérifie le prix actuel ({offer.price}) avant de diffuser ce contenu."
    if post.reviewed_price != offer.price:
        return f"Le prix de l’offre a changé. Vérifie le texte et le visuel avec le prix actuel ({offer.price})."
    return ""


def check_offer_before_publication(post, scheduled_at=None):
    offer = current_offer(post.brief)
    warning = offer_warning(post, offer, scheduled_at)
    if warning:
        raise ValidationError(warning)
    return offer


def tracked_url(post, offer):
    token = signing.dumps({"post": post.pk, "kind": offer.kind, "offer": offer.pk}, salt=SOCIAL_OFFER_SALT)
    return public_url(offer.path) + "?" + urlencode({"campagne": token})


def resolve_social_post_id(token, business_id, kind, offer_id):
    try:
        data = signing.loads(token, salt=SOCIAL_OFFER_SALT)
    except signing.BadSignature:
        return None
    if data.get("kind") != kind or data.get("offer") != offer_id:
        return None
    return SocialPost.objects.filter(
        pk=data.get("post"), brief__business_id=business_id, brief__offer_kind=kind, brief__offer_id=offer_id,
        brief__owner_id=F("brief__business__owner_id"),
    ).values_list("pk", flat=True).first()


def check_facebook_offer(draft):
    if draft.source_object_type != "social_studio":
        return
    post = SocialPost.objects.select_related("brief__owner").filter(facebook_draft=draft).first()
    if not post:
        raise ValidationError("Le contenu de ce brouillon a été retiré du Studio Social.")
    check_offer_before_publication(post, draft.scheduled_at)
