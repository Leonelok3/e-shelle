import re
import secrets
from datetime import timedelta
from uuid import uuid4

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from business.models import BusinessProfile

from .activation import connection_blockers
from .campaigns import _template_catalog, validate_connection_campaign_template
from .entitlements import whatsapp_entitlements
from .models import (
    BusinessCampaignTrial, BusinessCampaignTrialSend, BusinessWhatsAppConnection,
    BusinessWhatsAppContact, BusinessWhatsAppMessage,
)
from .onboarding import MetaOnboardingError, _request_meta
from .services import normalize_phone


DURATION = timedelta(days=7)
CHALLENGE_DURATION = timedelta(minutes=30)
TEST_LIMIT = 10
PREFIX = "ESHELLE-ESSAI "
CHALLENGE_PATTERN = re.compile(r"ESHELLE-ESSAI ([0-9a-f]{24})", re.I)


class TrialPhoneForm(forms.Form):
    phone = forms.CharField(max_length=32, widget=forms.TextInput(attrs={
        "type": "tel", "autocomplete": "tel", "placeholder": "+234… / +237… / +33…",
    }))

    def clean_phone(self):
        raw = self.cleaned_data["phone"]
        number = normalize_phone(raw)
        if not raw.startswith(("+", "00")) or not re.fullmatch(r"[+0-9 .()\-]+", raw) or not number:
            raise forms.ValidationError(_("Saisissez votre numéro avec son indicatif international."))
        return number


class TrialSendForm(forms.Form):
    submission_key = forms.UUIDField(widget=forms.HiddenInput)
    template = forms.CharField(required=False, max_length=540)
    body = forms.CharField(required=False, max_length=500, widget=forms.Textarea(attrs={"rows": 3}))
    variables = forms.JSONField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def clean(self):
        data = super().clean()
        variables = data.get("variables")
        if variables is not None and (
            not isinstance(variables, list) or any(not isinstance(value, str) or len(value) > 500 for value in variables)
        ):
            self.add_error("variables", _("Indiquez une liste JSON de textes, par exemple [\"Mon offre\"]."))
        if not data.get("template") and not data.get("body"):
            self.add_error("body", _("Saisissez un texte de test ou choisissez un modèle."))
        return data


def trial_for(business):
    return BusinessCampaignTrial.objects.filter(business=business, owner_id=business.owner_id).first()


def trial_expiry(trial):
    return trial.started_at + DURATION if trial and trial.started_at else None


def can_connect_for_trial(business):
    if not settings.WHATSAPP_COMMERCE_ENABLED or not business.is_active:
        return False
    trial = trial_for(business)
    expiry = trial_expiry(trial)
    return bool(trial and (expiry is None or expiry > timezone.now()))


def connection_return_url(business):
    name = "business_dashboard" if whatsapp_entitlements(business)["can_connect"] else "campaign_trial"
    return reverse(f"whatsapp_commerce:{name}", args=[business.pk])


def handle_trial_confirmation(connection, message, received_at):
    if message.get("type") != "text":
        return False
    content = message.get("text")
    if not isinstance(content, dict):
        return False
    text = str(content.get("body") or "").strip()
    if not text.upper().startswith(PREFIX):
        return False
    match = CHALLENGE_PATTERN.fullmatch(text)
    sender = normalize_phone(message.get("from"))
    if not match or not sender or not settings.WHATSAPP_COMMERCE_ENABLED:
        return True

    now = timezone.now()
    try:
        with transaction.atomic():
            trial = BusinessCampaignTrial.objects.select_for_update().filter(
                business_id=connection.business_id, owner_id=connection.business.owner_id,
                challenge=match[1].lower(), test_phone=sender,
                challenge_phone_id=connection.phone_number_id, challenge_expires_at__gt=now,
            ).first()
            if not trial or connection_blockers(connection):
                return True
            expiry = trial_expiry(trial)
            if expiry and (expiry <= now or trial.phone_number_id != connection.phone_number_id):
                return True
            if received_at and received_at < trial.challenge_expires_at - CHALLENGE_DURATION - timedelta(seconds=1):
                return True
            trial.phone_number_id = connection.phone_number_id
            trial.started_at = trial.started_at or now
            trial.verified_at = min(received_at or now, now)
            trial.challenge = trial.challenge_phone_id = ""
            trial.challenge_expires_at = None
            trial.save(update_fields=[
                "phone_number_id", "started_at", "verified_at", "challenge", "challenge_phone_id", "challenge_expires_at",
            ])
    except IntegrityError:
        # Another trial already used this Meta number.
        return True
    return True


def _start_challenge(trial, connection, phone):
    now = timezone.now()
    if not connection or connection_blockers(connection):
        raise ValueError(_("Terminez d’abord la connexion à Meta."))
    if phone == normalize_phone(connection.display_phone_number):
        raise ValueError(_("Utilisez un téléphone de test différent du numéro professionnel connecté."))
    with transaction.atomic():
        trial = BusinessCampaignTrial.objects.select_for_update().get(pk=trial.pk)
        expiry = trial_expiry(trial)
        if expiry and (expiry <= now or trial.phone_number_id != connection.phone_number_id or trial.test_phone != phone):
            raise ValueError(_("Renouvelez la vérification avec le numéro de test et le compte Meta déjà associés à cet essai."))
        if BusinessCampaignTrial.objects.filter(phone_number_id=connection.phone_number_id).exclude(pk=trial.pk).exists():
            raise ValueError(_("Ce numéro professionnel a déjà utilisé un essai."))
        trial.test_phone = phone
        trial.challenge = secrets.token_hex(12)
        trial.challenge_phone_id = connection.phone_number_id
        trial.challenge_expires_at = now + CHALLENGE_DURATION
        trial.save(update_fields=["test_phone", "challenge", "challenge_phone_id", "challenge_expires_at"])


def _send_test(trial, connection, data):
    if not connection or connection_blockers(connection) or trial.phone_number_id != connection.phone_number_id:
        raise ValueError(_("Connectez le compte WhatsApp Business associé à cet essai."))
    expiry = trial_expiry(trial)
    if not expiry or expiry <= timezone.now() or not trial.verified_at:
        raise ValueError(_("Vérifiez le téléphone de test ou consultez la date de fin de votre essai."))

    template_key = data["template"]
    if template_key:
        name, separator, language = template_key.partition("|")
        if not separator or not name or not language:
            raise ValueError(_("Sélectionnez un modèle valide."))
        values = data["variables"] or []
        template = validate_connection_campaign_template(connection, name, language, values)
        components = [{"type": "body", "parameters": [{"type": "text", "text": value} for value in values]}] if values else []
        content = {"type": "template", "template": {
            "name": template["name"], "language": {"code": template["language"]},
            **({"components": components} if components else {}),
        }}
        description = template["name"][:180]
        body = template["body"]
    else:
        body = data["body"]
        description = body[:180]
        content = {"type": "text", "text": {"body": body, "preview_url": False}}

    with transaction.atomic():
        trial = BusinessCampaignTrial.objects.select_for_update().get(pk=trial.pk)
        now = timezone.now()
        if trial_expiry(trial) <= now or trial.phone_number_id != connection.phone_number_id:
            raise ValueError(_("Cet essai est terminé ou le compte connecté a changé."))
        if not template_key and trial.verified_at <= now - timedelta(hours=24):
            raise ValueError(_("Renvoyez le code de vérification pour rouvrir la fenêtre de test du texte libre."))
        if trial.test_sends.filter(submission_key=data["submission_key"]).exists():
            return False
        if trial.test_sends.count() >= TEST_LIMIT:
            raise ValueError(_("Le quota de tests de cet essai est atteint."))
        test = trial.test_sends.create(submission_key=data["submission_key"], description=description)

    try:
        if settings.WHATSAPP_DRY_RUN:
            message_id, status = f"trial-simulation-{uuid4()}", "simulation"
        else:
            response = _request_meta(
                "POST", f"{connection.phone_number_id}/messages", token=connection.get_access_token(),
                payload={"messaging_product": "whatsapp", "recipient_type": "individual",
                         "to": trial.test_phone.lstrip("+"), **content},
            )
            sent = response.get("messages")
            if not isinstance(sent, list) or not sent or not isinstance(sent[0], dict) or not sent[0].get("id"):
                raise MetaOnboardingError(_("Meta n’a pas confirmé la prise en charge du test."))
            message_id, status = str(sent[0]["id"]), "accepted"
    except MetaOnboardingError as exc:
        test.error = str(exc)[:300]
        test.save(update_fields=["error"])
        raise ValueError(test.error) from exc

    with transaction.atomic():
        contact, _created = BusinessWhatsAppContact.objects.get_or_create(business=trial.business, phone=trial.test_phone)
        test.message = BusinessWhatsAppMessage.objects.create(
            contact=contact, wa_message_id=message_id, is_activation_test=True,
            direction=BusinessWhatsAppMessage.Direction.OUTBOUND,
            message_type=content["type"], body=body, status=status,
        )
        test.save(update_fields=["message"])
    return True


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def campaign_trial(request, business_id):
    business = get_object_or_404(BusinessProfile, pk=business_id, owner=request.user)
    if whatsapp_entitlements(business)["can_use_crm"]:
        return redirect("whatsapp_commerce:business_campaigns", business_id=business.pk)
    available = settings.WHATSAPP_COMMERCE_ENABLED and business.is_active
    trial = trial_for(business)
    claimed_elsewhere = not trial and BusinessCampaignTrial.objects.filter(owner=request.user).exists()
    connection = BusinessWhatsAppConnection.objects.filter(business=business).first()
    expiry = trial_expiry(trial)
    active = bool(expiry and expiry > timezone.now())
    phone_form = TrialPhoneForm(initial={"phone": trial.test_phone if trial else ""})
    send_form = TrialSendForm(initial={"submission_key": uuid4()})

    if request.method == "POST":
        if not available:
            raise Http404
        action = request.POST.get("action")
        if action == "enroll" and not trial and not claimed_elsewhere:
            try:
                BusinessCampaignTrial.objects.get_or_create(owner=request.user, defaults={"business": business})
            except IntegrityError:
                messages.error(request, _("Cette entreprise a déjà utilisé un essai."))
            return redirect("whatsapp_commerce:campaign_trial", business_id=business.pk)
        if trial and action == "challenge":
            phone_form = TrialPhoneForm(request.POST)
            if phone_form.is_valid():
                try:
                    _start_challenge(trial, connection, phone_form.cleaned_data["phone"])
                except ValueError as exc:
                    phone_form.add_error("phone", str(exc))
                else:
                    return redirect("whatsapp_commerce:campaign_trial", business_id=business.pk)
        if trial and action == "send":
            send_form = TrialSendForm(request.POST)
            if send_form.is_valid():
                try:
                    sent = _send_test(trial, connection, send_form.cleaned_data)
                except (ValueError, MetaOnboardingError) as exc:
                    send_form.add_error(None, str(exc))
                else:
                    if sent:
                        messages.success(request, _("Test simulé.") if settings.WHATSAPP_DRY_RUN else _("Test transmis à Meta."))
                    return redirect("whatsapp_commerce:campaign_trial", business_id=business.pk)

    blockers = connection_blockers(connection)
    templates = []
    if available and active and not blockers and trial.phone_number_id == connection.phone_number_id:
        try:
            templates = [item for item in _template_catalog(connection) if item["supported"]]
        except MetaOnboardingError:
            pass
    verification_url = ""
    if trial and not blockers and trial.challenge and trial.challenge_expires_at > timezone.now() and trial.challenge_phone_id == connection.phone_number_id:
        verification_url = f"https://wa.me/{normalize_phone(connection.display_phone_number).lstrip('+')}?text=ESHELLE-ESSAI%20{trial.challenge}"
    remaining = TEST_LIMIT - trial.test_sends.count() if trial else TEST_LIMIT
    return render(request, "whatsapp_commerce/campaign_trial.html", {
        "business": business, "trial": trial, "expiry": expiry, "active": active, "available": available,
        "claimed_elsewhere": claimed_elsewhere, "connection": connection, "blockers": blockers,
        "verification_url": verification_url, "phone_form": phone_form, "send_form": send_form,
        "templates": templates, "remaining": remaining, "test_limit": TEST_LIMIT,
        "history": trial.test_sends.select_related("message")[:TEST_LIMIT] if trial else [],
    })
