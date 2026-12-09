from decimal import Decimal

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import CreatorBrand, CreatorMembership, CreatorResult, CreatorUsage


def month_start():
    return timezone.localdate().replace(day=1)


@transaction.atomic
def reserve_attempt(membership):
    current = CreatorMembership.objects.select_for_update().filter(
        pk=membership.pk, status=CreatorMembership.Status.APPROVED, user__is_active=True,
    ).first()
    if not current or not current.monthly_quota:
        return False
    usage, _ = CreatorUsage.objects.get_or_create(membership=current, month=month_start())
    return CreatorUsage.objects.filter(pk=usage.pk, attempts__lt=current.monthly_quota).update(attempts=F("attempts") + 1) == 1


def brand_data(brand):
    return {key: getattr(brand, key) for key in ("niche", "audience", "tone", "examples", "exclusions")}


def brand_is_current(brand):
    current = CreatorBrand.objects.filter(pk=brand.pk).first()
    return current and current.language == brand.language and brand_data(current) == brand_data(brand)


COACH_CHANGES = {
    "clicks": ("Rends l’appel à l’action plus précis.", "Make the call to action more specific."),
    "retention": ("Annonce le bénéfice dans les deux premières secondes.", "State the benefit in the first two seconds."),
    "inquiries": ("Demande une action simple pour lancer la conversation.", "Ask for one simple action to start the conversation."),
    "views": ("Teste une accroche qui nomme directement le problème.", "Test a hook that names the problem directly."),
}


def compare(result):
    content = result.content
    peer = CreatorResult.objects.filter(
        content__series=content.series, content__format=content.format,
        days_observed=result.days_observed,
    ).exclude(pk=result.pk).select_related("content").order_by("-updated_at", "-pk").first()
    if peer is None:
        return None
    metric = "views"
    left, right = result.views, peer.views
    for name in ("clicks", "inquiries"):
        if result.views and peer.views and getattr(result, name) is not None and getattr(peer, name) is not None:
            metric = name
            left = Decimal(getattr(result, name)) * 100 / result.views
            right = Decimal(getattr(peer, name)) * 100 / peer.views
            break
    else:
        if result.retention is not None and peer.retention is not None:
            metric = "retention"
            left, right = result.retention, peer.retention
    return {
        "peer": peer, "metric": metric, "left": left, "right": right,
        "change": COACH_CHANGES[metric],
    }


def latest_change(membership, brand):
    recent = CreatorResult.objects.filter(
        content__series__brief__owner_id=membership.user_id, content__series__brief__audience=brand.audience,
        content__series__language=brand.language, content__series__channel=brand.channel,
        content__format=brand.format,
    ).select_related("content").order_by("-updated_at", "-pk")[:30]
    for result in recent:
        comparison = compare(result)
        if comparison:
            return comparison["change"]
    return None
