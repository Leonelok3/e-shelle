"""Read-only checks against Chariow. Never create a charge or log a licence."""
from decimal import Decimal, InvalidOperation
import re
import secrets

import requests
from django.conf import settings
from django.views.decorators.debug import sensitive_variables


@sensitive_variables()
def _fetch(resource, value):
    try:
        response = requests.get(
            f"https://api.chariow.com/v1/{resource}/{value}",
            headers={"Authorization": "Bearer " + settings.CHARIOW_API_KEY, "Accept": "application/json"},
            timeout=(3, 6), allow_redirects=False,
        )
        if response.status_code == 200:
            data = response.json().get("data")
            if isinstance(data, dict):
                return data
    except (requests.RequestException, ValueError, AttributeError):
        pass
    raise ValueError("Vérification Chariow indisponible. Vérifie tes références ou réessaie plus tard.")


@sensitive_variables()
def verify_purchase(row, key, reference):
    if not settings.CHARIOW_API_KEY:
        raise ValueError("Vérification indisponible. Contacte E-Shelle avant de réessayer.")
    if not re.fullmatch(r"sal_[A-Za-z0-9_-]{1,96}", reference):
        raise ValueError("Saisis l’identifiant de vente Chariow commençant par sal_.")
    if not re.fullmatch(r"ESH-C-[A-F0-9]{24}", key):
        raise ValueError("Clé incorrecte.")
    product = row.plan.chariow_product_id
    sale = _fetch("sales", reference)
    license = _fetch("licenses", key)
    try:
        valid = (
            sale["id"] == reference and sale["status"] == "completed"
            and sale["is_access_revoked"] is False and sale["completed_at"]
            and sale["amount"]["currency"] == "XAF"
            and Decimal(str(sale["amount"]["value"])) == row.price
            and sale["product"]["id"] == product == license["product"]["id"]
            and sale["customer"]["id"] and sale["customer"]["id"] == license["customer"]["id"]
            and license["status"] in ("pending_activation", "active")
            and (not license.get("sale_id") or license["sale_id"] == reference)
            and license["is_expired"] is False and license["revoked_at"] is None
            and license["can_activate"] is True
            and secrets.compare_digest(license["license"]["key"], key)
        )
    except (KeyError, TypeError, InvalidOperation, ValueError):
        valid = False
    if not valid:
        raise ValueError("La vente et la licence ne correspondent pas ou le paiement n’est pas confirmé.")
