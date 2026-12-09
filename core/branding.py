"""Public identities for the shared application, selected per request."""
import re

CANADA_BRAND = "E-Shelle Canada"
CANADA_ORIGIN = "https://e-shelle.com"
CANADA_PHONE = "237693649944"
ESHELLE_WHATSAPP_NUMBER = "237687156257"

def public_text(value, brand="E-Shelle"):
    if brand != CANADA_BRAND:
        return value
    if isinstance(value, dict):
        return {key: public_text(item, brand) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(public_text(item, brand) for item in value)
    if not isinstance(value, str):
        return value
    value = re.sub(r"\b(?:www\.)?immigration97\.com\b", "e-shelle.com", value, flags=re.I)
    value = re.sub(r"\bimmigration97\b", CANADA_BRAND, value, flags=re.I)
    value = re.sub(r"(?<![\w@.-])e[- ]shelle(?![\w-]|\.[a-z]{2,}\b|\s+canada\b)", CANADA_BRAND, value, flags=re.I)
    value = value.replace(ESHELLE_WHATSAPP_NUMBER, CANADA_PHONE)
    value = value.replace("+237 687 156 257", "+237 693 649 944")
    return value

def request_brand(request):
    return getattr(request, "site_brand", "E-Shelle")


def canada_from_email(default_sender):
    from email.utils import formataddr, parseaddr

    return formataddr((CANADA_BRAND, parseaddr(default_sender)[1]))
