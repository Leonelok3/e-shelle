from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static


register = template.Library()


@lru_cache(maxsize=32)
def _fingerprint(asset):
    source = finders.find(asset)
    if source:
        return sha256(Path(source).read_bytes()).hexdigest()[:12]
    return None


@register.simple_tag
def versioned_static(asset):
    url = static(asset)
    fingerprint = _fingerprint(asset)
    if fingerprint is None:
        return url
    return f"{url}?v={fingerprint}"
