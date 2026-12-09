import re
from urllib.parse import urlencode

from django import forms
from django.conf import settings
from django.core import signing
from django.db import transaction
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from whatsapp_commerce.services import normalize_phone

from .models import ContactWhatsApp


SOURCES = ("accueil", "formations", "boutique", "campagnes", "direct")
SOURCE_PREFIX = "site_opt_in:v1:"
CONFIRMED_SOURCE = "website_confirmed"
TOKEN_SALT = "whatsapp-agent.website-marketing-v1"
MARKER = "E-SHELLE OPTIN "
DECLARATIONS = {
    "fr": "J’accepte de recevoir les offres et nouveautés d’E-Shelle sur WhatsApp.",
    "en": "I agree to receive offers and updates from E-Shelle on WhatsApp.",
}


class WebsiteOptInForm(forms.Form):
    phone = forms.CharField(
        label=_("Votre numéro WhatsApp"),
        max_length=32,
        widget=forms.TextInput(attrs={
            "type": "tel", "autocomplete": "tel", "placeholder": _("Ex. +234…, +221… ou +33…"),
        }),
    )
    consent = forms.BooleanField(label=_(
        "J’accepte de recevoir les offres et nouveautés d’E-Shelle sur WhatsApp."
    ))
    source = forms.ChoiceField(choices=[(source, source) for source in SOURCES], widget=forms.HiddenInput)

    def clean_phone(self):
        raw = self.cleaned_data["phone"]
        number = normalize_phone(raw)
        digits = re.sub(r"[^0-9]", "", raw)
        if not (
            re.fullmatch(r"\+?[0-9 ().-]+", raw) and number
            and (raw.startswith(("+", "00")) or re.fullmatch(r"(?:237)?6[0-9]{8}", digits))
        ):
            raise forms.ValidationError(_("Saisissez un numéro valide avec son indicatif international."))
        return number


def opt_in_number():
    if not (settings.WHATSAPP_PHONE_ID and settings.WHATSAPP_APP_SECRET):
        return ""
    return normalize_phone(getattr(settings, "WHATSAPP_MARKETING_OPT_IN_NUMBER", ""))


def is_platform_inbox(waba_id, phone_id):
    return bool(
        phone_id and phone_id == settings.WHATSAPP_PHONE_ID
        and (not settings.WHATSAPP_WABA_ID or str(waba_id) == settings.WHATSAPP_WABA_ID)
    )


def is_opt_in_inbox(waba_id, phone_id):
    return bool(opt_in_number() and is_platform_inbox(waba_id, phone_id))


def _phone_fingerprint(number):
    return salted_hmac(TOKEN_SALT, number, algorithm="sha256").hexdigest()


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def website_opt_in(request):
    target = opt_in_number()
    if not target:
        raise Http404
    source = request.GET.get("source", "direct")
    form = WebsiteOptInForm(initial={"source": source if source in SOURCES else "direct"})
    confirmation_url = ""
    status = 200
    if request.method == "POST":
        form = WebsiteOptInForm(request.POST)
        if form.is_valid():
            language = "en" if getattr(request, "LANGUAGE_CODE", "fr").startswith("en") else "fr"
            token = signing.dumps({
                "phone": _phone_fingerprint(form.cleaned_data["phone"]),
                "source": form.cleaned_data["source"],
                "language": language,
                "issued_at": timezone.now().timestamp(),
                "inbox": settings.WHATSAPP_PHONE_ID,
            }, salt=TOKEN_SALT)
            text = f"{DECLARATIONS[language]}\n{MARKER}{token}"
            confirmation_url = f"https://wa.me/{target.lstrip('+')}?{urlencode({'text': text})}"
        else:
            status = 400
    response = render(request, "whatsapp_agent/website_opt_in.html", {
        "form": form, "confirmation_url": confirmation_url,
    }, status=status)
    response["Referrer-Policy"] = "no-referrer"
    return response


def handle_confirmation(raw_sender, text, profile_name, *, expected_inbox):
    """Return None for ordinary messages, True for a new consent, or False for other confirmations."""
    declaration, separator, command = text.rpartition("\n")
    if not separator:
        command = text
    if not command.startswith(MARKER):
        return None
    if not expected_inbox or len(command) > 768 or not re.fullmatch(r"[1-9][0-9]{7,14}", raw_sender or ""):
        return False

    try:
        proof = signing.loads(command.removeprefix(MARKER), salt=TOKEN_SALT, max_age=900)
    except signing.BadSignature:
        return False

    number = f"+{raw_sender}"
    if (
        proof["inbox"] != settings.WHATSAPP_PHONE_ID
        or DECLARATIONS.get(proof["language"]) != declaration.strip()
        or proof["source"] not in SOURCES
        or not constant_time_compare(proof["phone"], _phone_fingerprint(number))
    ):
        return False

    with transaction.atomic():
        contact, _created = ContactWhatsApp.objects.select_for_update().get_or_create(
            numero=number, defaults={"nom": profile_name[:180]},
        )
        if contact.desinscrit and (
            contact.desinscrit_le is None or proof["issued_at"] <= contact.desinscrit_le.timestamp()
        ):
            return False
        if (
            not contact.desinscrit and contact.consent_marketing
            and contact.consentement_source == CONFIRMED_SOURCE
        ):
            return False
        now = timezone.now()
        contact.consentement_confirme = True
        contact.consentement_source = CONFIRMED_SOURCE
        contact.consentement_le = now
        contact.consent_marketing = True
        contact.consent_date = now
        contact.consent_source = f"{SOURCE_PREFIX}{proof['source']}:{proof['language']}"
        contact.desinscrit = False
        contact.save(update_fields=[
            "consentement_confirme", "consentement_source", "consentement_le",
            "consent_marketing", "consent_date", "consent_source", "desinscrit", "mis_a_jour_le",
        ])
    return True
