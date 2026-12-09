import hashlib
import re
from urllib.parse import urlsplit

import requests
from django.conf import settings
from django.core.cache import cache

from core.branding import ESHELLE_WHATSAPP_NUMBER


def platform_message_endpoint():
    """The global Inbox and campaign sender must use the same Meta phone ID."""
    endpoint = urlsplit(settings.WHATSAPP_API_URL)
    match = re.fullmatch(r"/(v[0-9]+\.[0-9]+)/([0-9]+)/messages/?", endpoint.path)
    if (
        endpoint.scheme != "https" or endpoint.netloc != "graph.facebook.com"
        or endpoint.query or endpoint.fragment or not match or match[2] != settings.WHATSAPP_PHONE_ID
    ):
        raise ValueError("L’URL des messages Meta doit utiliser le WHATSAPP_PHONE_ID de l’Inbox E-Shelle.")
    return endpoint.geturl()


def verify_official_sender():
    """Verify the live Meta number before an E-Shelle audience campaign."""
    if settings.WHATSAPP_DRY_RUN:
        return
    endpoint = platform_message_endpoint()
    identity_url = endpoint.rstrip("/").rsplit("/", 1)[0]
    cache_key = "wa-official-sender:" + hashlib.sha256(
        f"{identity_url}|{settings.WHATSAPP_TOKEN}|{ESHELLE_WHATSAPP_NUMBER}".encode()
    ).hexdigest()
    error = cache.get(cache_key)
    if error is None:
        try:
            response = requests.get(
                identity_url, params={"fields": "id,display_phone_number"},
                headers={"Authorization": f"Bearer {settings.WHATSAPP_TOKEN}"}, timeout=6,
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("Réponse Meta inattendue.")
            phone = re.sub(r"\D", "", str(data.get("display_phone_number") or ""))
            if str(data.get("id")) == settings.WHATSAPP_PHONE_ID and phone == ESHELLE_WHATSAPP_NUMBER:
                error = ""
            else:
                error = f"Le numéro Meta d’expédition doit être le +{ESHELLE_WHATSAPP_NUMBER}."
        except (requests.RequestException, ValueError):
            error = "Meta n’a pas pu confirmer le numéro d’expédition E-Shelle."
        cache.set(cache_key, error, timeout=30 if error else 300)
    if error:
        raise ValueError(error)
