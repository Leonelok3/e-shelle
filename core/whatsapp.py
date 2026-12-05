"""Helpers for E-Shelle WhatsApp contact links."""
import re
from urllib.parse import quote

from django.conf import settings
from core.branding import CANADA_BRAND, CANADA_PHONE, public_text


DEFAULT_SUPPORT_NUMBER = "237680625082"


def public_whatsapp_number(number, country=""):
    if not re.fullmatch(r"[+0-9\s().-]+", number or ""):
        return ""
    number = re.sub(r"[\s().-]", "", number)
    if number.startswith("00"):
        number = "+" + number[2:]
    if country.strip().casefold() in {"cm", "cameroun", "cameroon"}:
        if re.fullmatch(r"6[0-9]{8}", number):
            number = "+237" + number
        elif re.fullmatch(r"2376[0-9]{8}", number):
            number = "+" + number
    return number[1:] if re.fullmatch(r"\+[1-9][0-9]{7,14}", number) else ""


def support_whatsapp_number() -> str:
    raw = (
        getattr(settings, "WHATSAPP_SUPPORT", "")
        or getattr(settings, "AUTO_WHATSAPP_CONTACT", "")
        or getattr(settings, "IMMO_WHATSAPP_CONTACT", "")
        or DEFAULT_SUPPORT_NUMBER
    )
    number = "".join(ch for ch in str(raw) if ch.isdigit())
    if number.startswith("237"):
        return number
    return f"237{number}" if number else DEFAULT_SUPPORT_NUMBER


def whatsapp_url(message: str, number: str | None = None) -> str:
    target = number or support_whatsapp_number()
    return f"https://wa.me/{target}?text={quote(message)}"


def user_contact_label(user) -> str:
    if not getattr(user, "is_authenticated", False):
        return "Client non connecte"
    name = user.get_full_name() or user.get_username()
    email = getattr(user, "email", "") or "email non renseigne"
    return f"{name} ({email})"


def payment_request_url(*, service: str, amount=None, user=None, details: str = "", brand: str = "E-Shelle") -> str:
    service = public_text(service, brand)
    details = public_text(details, brand)
    amount_line = f"\nMontant affiche: {amount}" if amount not in (None, "", 0) else ""
    details_line = f"\nDetails: {details}" if details else ""
    message = (
        f"Bonjour {brand}, je veux activer/payer un service premium."
        f"\nService: {service}"
        f"{amount_line}"
        f"\nClient: {user_contact_label(user)}"
        f"{details_line}"
        "\nMerci de me confirmer le bon plan et de m'envoyer mon code d'acces apres validation."
    )
    return whatsapp_url(message, number=CANADA_PHONE if brand == CANADA_BRAND else None)
