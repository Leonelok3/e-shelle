from django import template
from django.conf import settings

from social_studio.creator_forms import tr

register = template.Library()
register.simple_tag(tr)


@register.simple_tag
def creator_studio_enabled():
    return settings.CREATOR_STUDIO_ENABLED


@register.simple_tag
def finance_label(value):
    pairs = {
        "PENDING": ("En attente", "Pending"), "PAID": ("Versée", "Paid"), "CANCELED": ("Annulée", "Canceled"),
        "refund": ("Remboursement", "Refund"), "cancel": ("Annulation", "Cancellation"), "dispute": ("Litige", "Dispute"),
    }
    return tr(*pairs.get(value, (value, value)))
