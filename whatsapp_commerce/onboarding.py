"""Server-side Meta Embedded Signup onboarding for E-Shelle business profiles."""

import re

import requests
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import (
    BusinessWhatsAppAudit,
    BusinessWhatsAppConnection,
    ScheduledBusinessWhatsAppMessage,
)


EXISTING_WABA_TARGET_PUBLIC_SLUG = "immigration-canada-douala"
EXISTING_WABA_TARGET_BUSINESS_ID = 44
EXISTING_WABA_ID = "1415282143385478"
COEXISTENCE_FINISH_EVENT = "FINISH_WHATSAPP_BUSINESS_APP_ONBOARDING"


class MetaOnboardingError(RuntimeError):
    def __init__(self, message, code=""):
        super().__init__(message)
        self.code = str(code or "")


def _graph_url(path):
    version = getattr(settings, "WHATSAPP_GRAPH_API_VERSION", "v25.0")
    if not re.fullmatch(r"v\d+\.\d+", version):
        raise MetaOnboardingError("La version de l’API Meta configurée est invalide.")
    return f"https://graph.facebook.com/{version}/{path.lstrip('/')}"


def _request_meta(method, path, *, params=None, token="", payload=None, form_data=None, files=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    if payload is not None and form_data is None:
        headers["Content-Type"] = "application/json"
    try:
        upload_options = {"files": files} if files is not None else {}
        response = requests.request(
            method,
            _graph_url(path),
            params=params,
            json=payload if form_data is None else None,
            data=form_data,
            headers=headers,
            timeout=(5, 60 if files is not None else 20),
            **upload_options,
        )
    except requests.RequestException as exc:
        raise MetaOnboardingError("Meta est temporairement indisponible. Réessayez.") from exc

    try:
        data = response.json()
    except ValueError as exc:
        raise MetaOnboardingError("Meta a retourné une réponse illisible.") from exc

    if not response.ok or not isinstance(data, dict) or data.get("error"):
        error = data.get("error", {}) if isinstance(data, dict) else {}
        code = error.get("code", "")
        raise MetaOnboardingError(
            f"Meta a refusé une étape de connexion (code {code or 'inconnu'}).",
            code=code,
        )
    return data


def _exchange_signup_code(code):
    app_id = getattr(settings, "WHATSAPP_TECH_PROVIDER_APP_ID", "").strip()
    app_secret = getattr(settings, "WHATSAPP_TECH_PROVIDER_APP_SECRET", "").strip()
    if not app_id or not app_secret:
        raise MetaOnboardingError("La connexion Meta n’est pas encore configurée par E-Shelle.")
    result = _request_meta(
        "GET",
        "oauth/access_token",
        params={"client_id": app_id, "client_secret": app_secret, "code": code},
    )
    token = result.get("access_token", "")
    if not isinstance(token, str) or not token:
        raise MetaOnboardingError("Meta n’a pas fourni de jeton d’accès.")
    return token


def get_assigned_applications(access_token):
    """Return the Meta applications assigned to the authenticated Tech Provider."""
    if not isinstance(access_token, str) or not access_token.strip():
        raise MetaOnboardingError("Un jeton utilisateur Meta est requis.")
    result = _request_meta(
        "GET",
        "me/assigned_applications",
        token=access_token,
        params={"fields": "id,name"},
    )
    applications = result.get("data", [])
    if not isinstance(applications, list):
        raise MetaOnboardingError("Meta a retourné une liste d’applications invalide.")
    return applications


def refresh_connection_metadata(connection):
    """Fetch the connected phone number's current status from Meta."""
    token = connection.get_access_token()
    if not token:
        raise MetaOnboardingError("Le jeton Meta de cette entreprise est indisponible.")
    result = _request_meta(
        "GET",
        connection.phone_number_id,
        token=token,
        params={
            "fields": (
                "id,display_phone_number,verified_name,status,quality_rating,"
                "whatsapp_business_manager_messaging_limit"
            )
        },
    )
    return result


def sync_existing_waba(business):
    """Revalidate the dedicated WABA already stored on the designated profile."""
    if (
        business.pk != EXISTING_WABA_TARGET_BUSINESS_ID
        or business.public_slug != EXISTING_WABA_TARGET_PUBLIC_SLUG
    ):
        raise MetaOnboardingError("La synchronisation du WABA existant n’est pas autorisée pour cette fiche.")

    existing = BusinessWhatsAppConnection.objects.filter(business=business).first()
    if existing is None:
        raise MetaOnboardingError(
            "La connexion WhatsApp dédiée à cette fiche est absente de la base de données."
        )
    waba_id = existing.waba_id.strip()
    phone_number_id = existing.phone_number_id.strip()
    token = existing.get_access_token() if existing.access_token_encrypted else ""
    meta_business_id = existing.meta_business_id.strip()
    if waba_id != EXISTING_WABA_ID:
        raise MetaOnboardingError(
            "Le WABA enregistré pour cette fiche ne correspond pas au compte Immigration Canada attendu."
        )
    if not waba_id or not phone_number_id or not token:
        raise MetaOnboardingError("La connexion WhatsApp dédiée à cette fiche est incomplète.")
    if not re.fullmatch(r"\d{1,64}", waba_id):
        raise MetaOnboardingError("L’identifiant WABA configuré est invalide.")
    if not re.fullmatch(r"\d{1,64}", phone_number_id):
        raise MetaOnboardingError("L’identifiant du numéro WhatsApp configuré est invalide.")
    if meta_business_id and not re.fullmatch(r"\d{1,64}", meta_business_id):
        raise MetaOnboardingError("L’identifiant Business configuré est invalide.")

    conflicting_connection = (
        BusinessWhatsAppConnection.objects.exclude(business=business)
        .filter(Q(waba_id=waba_id) | Q(phone_number_id=phone_number_id))
        .select_related("business")
        .first()
    )
    if conflicting_connection:
        if (
            conflicting_connection.waba_id != waba_id
            or conflicting_connection.phone_number_id != phone_number_id
        ):
            raise MetaOnboardingError(
                "La connexion en conflit ne correspond pas exactement au WABA et au numéro configurés."
            )
        if not business.owner_id or conflicting_connection.business.owner_id != business.owner_id:
            raise MetaOnboardingError(
                "La connexion est associée à une fiche appartenant à un autre compte. "
                "Demandez au propriétaire de transférer l’accès."
            )

    phone_data = _request_meta(
        "GET",
        phone_number_id,
        token=token,
        params={
            "fields": (
                "id,display_phone_number,verified_name,status,quality_rating,"
                "whatsapp_business_manager_messaging_limit"
            )
        },
    )
    if str(phone_data.get("id", "")) != phone_number_id:
        raise MetaOnboardingError("Meta n’a pas confirmé l’identifiant du numéro configuré.")
    if phone_data.get("status") != "CONNECTED":
        raise MetaOnboardingError(
            "Meta indique que ce numéro n’est pas connecté à WhatsApp Cloud API."
        )

    waba_phones = _request_meta(
        "GET",
        f"{waba_id}/phone_numbers",
        token=token,
        params={"fields": "id", "limit": 1000},
    ).get("data")
    if not isinstance(waba_phones, list) or not any(
        isinstance(item, dict) and str(item.get("id", "")) == phone_number_id
        for item in waba_phones
    ):
        raise MetaOnboardingError("Meta n’a pas confirmé que ce numéro appartient au WABA configuré.")

    transferred_from_business_id = None
    with transaction.atomic():
        existing = BusinessWhatsAppConnection.objects.select_for_update().filter(
            business=business,
        ).first()
        if existing and (existing.waba_id != waba_id or existing.phone_number_id != phone_number_id):
            raise MetaOnboardingError(
                "Un autre compte WhatsApp est déjà associé à cette fiche. Il n’a pas été modifié."
            )
        conflict = (
            BusinessWhatsAppConnection.objects.select_for_update()
            .exclude(business=business)
            .filter(Q(waba_id=waba_id) | Q(phone_number_id=phone_number_id))
            .select_related("business")
            .first()
        )
        if conflict and (
            conflict.waba_id != waba_id
            or conflict.phone_number_id != phone_number_id
            or not business.owner_id
            or conflict.business.owner_id != business.owner_id
        ):
            raise MetaOnboardingError(
                "La connexion WhatsApp en conflit ne peut pas être déplacée en toute sécurité."
            )

        connection = conflict or existing or BusinessWhatsAppConnection(business=business)
        if conflict:
            transferred_from_business_id = conflict.business_id
            ScheduledBusinessWhatsAppMessage.objects.filter(
                connection=connection,
                status=ScheduledBusinessWhatsAppMessage.Status.SCHEDULED,
            ).update(
                status=ScheduledBusinessWhatsAppMessage.Status.CANCELLED,
                last_error="La connexion WhatsApp a été déplacée vers une autre fiche.",
                updated_at=timezone.now(),
            )
            connection.agent_enabled = False
            connection.automations_enabled = False
            connection.agent_catalog_items.clear()
            connection.business = business
        connection.waba_id = waba_id
        connection.phone_number_id = phone_number_id
        if meta_business_id:
            connection.meta_business_id = meta_business_id
        connection.set_access_token(token)
        connection.display_phone_number = str(phone_data.get("display_phone_number", ""))[:32]
        connection.meta_verified_name = str(phone_data.get("verified_name", ""))[:180]
        connection.meta_phone_status = str(phone_data.get("status", ""))[:32]
        connection.meta_quality_rating = str(phone_data.get("quality_rating", ""))[:32]
        connection.meta_messaging_limit = str(
            phone_data.get("whatsapp_business_manager_messaging_limit", "")
        )[:64]
        connection.phone_registered = True
        connection.webhook_subscribed = False
        connection.status = BusinessWhatsAppConnection.Status.CONNECTING
        connection.last_error = ""
        connection.last_meta_sync_at = timezone.now()
        connection.save()
        if transferred_from_business_id:
            BusinessWhatsAppAudit.objects.create(
                connection=connection,
                event_type="provider_existing_waba_transferred",
                action="transferred",
                details={
                    "from_business_id": transferred_from_business_id,
                    "to_business_id": business.pk,
                },
            )

    try:
        resubscribe_connection_webhook(connection)
    except MetaOnboardingError as exc:
        connection.status = BusinessWhatsAppConnection.Status.ACTION_REQUIRED
        connection.last_error = str(exc)[:500]
        connection.save(update_fields=["status", "last_error", "updated_at"])
        raise

    connection.status = BusinessWhatsAppConnection.Status.ACTIVE
    connection.webhook_subscribed = True
    connection.last_error = ""
    connection.connected_at = connection.connected_at or timezone.now()
    connection.save(update_fields=[
        "status",
        "webhook_subscribed",
        "last_error",
        "connected_at",
        "updated_at",
    ])
    return connection


def deregister_connection_phone(connection):
    """Disable the connected phone number on Cloud API while retaining its local record."""
    token = connection.get_access_token()
    if not token:
        raise MetaOnboardingError("Le jeton Meta de cette entreprise est indisponible.")
    _request_meta("POST", f"{connection.phone_number_id}/deregister", token=token, payload={})


def resubscribe_connection_webhook(connection):
    """Restore the app subscription to the customer's WABA webhooks."""
    token = connection.get_access_token()
    if not token:
        raise MetaOnboardingError("Le jeton Meta de cette entreprise est indisponible.")
    _request_meta("POST", f"{connection.waba_id}/subscribed_apps", token=token, payload={})


def _finish_connection(connection, pin):
    token = connection.get_access_token()
    if not token:
        connection.status = BusinessWhatsAppConnection.Status.ACTION_REQUIRED
        connection.last_error = "Le jeton est indisponible. Reconnectez le compte WhatsApp."
        connection.save(update_fields=["status", "last_error", "updated_at"])
        return False

    try:
        if not connection.phone_registered:
            _request_meta(
                "POST",
                f"{connection.phone_number_id}/register",
                token=token,
                payload={"messaging_product": "whatsapp", "pin": pin},
            )
            connection.phone_registered = True
            connection.save(update_fields=["phone_registered", "updated_at"])
        if not connection.webhook_subscribed:
            _request_meta(
                "POST",
                f"{connection.waba_id}/subscribed_apps",
                token=token,
                payload={},
            )
            connection.webhook_subscribed = True
            connection.save(update_fields=["webhook_subscribed", "updated_at"])
    except MetaOnboardingError as exc:
        connection.status = BusinessWhatsAppConnection.Status.ACTION_REQUIRED
        connection.last_error = str(exc)[:500]
        connection.save(update_fields=["status", "last_error", "updated_at"])
        return False

    connection.status = BusinessWhatsAppConnection.Status.ACTIVE
    connection.last_error = ""
    connection.connected_at = timezone.now()
    connection.save(update_fields=["status", "last_error", "connected_at", "updated_at"])
    return True


def connect_business(
    business, *, code, waba_id, phone_number_id, meta_business_id, pin,
    coexistence=False, trial=None,
):
    """Exchange the one-time Embedded Signup code and finish the Tech Provider setup."""
    if not coexistence and (not isinstance(pin, str) or not re.fullmatch(r"[0-9]{6}", pin)):
        raise MetaOnboardingError("Le code PIN WhatsApp doit contenir exactement 6 chiffres.")
    if not isinstance(waba_id, str) or not re.fullmatch(r"[0-9]{1,64}", waba_id):
        raise MetaOnboardingError("L’identifiant WABA retourné par Meta est invalide.")
    if (phone_number_id or not coexistence) and (
        not isinstance(phone_number_id, str) or not re.fullmatch(r"[0-9]{1,64}", phone_number_id)
    ):
        raise MetaOnboardingError("L’identifiant du numéro WhatsApp retourné par Meta est invalide.")
    if meta_business_id and (
        not isinstance(meta_business_id, str) or not re.fullmatch(r"[0-9]{1,64}", meta_business_id)
    ):
        raise MetaOnboardingError("L’identifiant Business retourné par Meta est invalide.")
    if not isinstance(code, str) or not code or len(code) > 4096:
        raise MetaOnboardingError("Le code temporaire retourné par Meta est invalide.")

    existing = BusinessWhatsAppConnection.objects.filter(business=business).first()
    if existing and existing.status != BusinessWhatsAppConnection.Status.DISCONNECTED:
        raise MetaOnboardingError("Déconnectez le compte WhatsApp existant avant d’en connecter un autre.")
    phone_data = {}
    if coexistence:
        token = _exchange_signup_code(code)
        result = _request_meta(
            "GET", f"{waba_id}/phone_numbers", token=token,
            params={"fields": "id,display_phone_number,is_on_biz_app,platform_type", "limit": 1000},
        )
        matches = [
            phone for phone in result.get("data", [])
            if isinstance(phone, dict)
            and phone.get("is_on_biz_app") is True
            and phone.get("platform_type") == "CLOUD_API"
            and (not phone_number_id or str(phone.get("id")) == phone_number_id)
        ]
        if len(matches) != 1 or (not phone_number_id and result.get("paging", {}).get("next")):
            raise MetaOnboardingError("Meta n’a pas confirmé un unique numéro en coexistence pour ce compte.")
        phone_data = matches[0]
        phone_number_id = str(phone_data.get("id", ""))
        if not re.fullmatch(r"[0-9]{1,64}", phone_number_id):
            raise MetaOnboardingError("L’identifiant du numéro WhatsApp retourné par Meta est invalide.")
        if trial is not None and (
            phone_number_id == settings.WHATSAPP_PHONE_ID
            or (trial.phone_number_id and trial.phone_number_id != phone_number_id)
        ):
            raise MetaOnboardingError("Ce numéro ne peut pas être associé à cet essai.")
    conflict = BusinessWhatsAppConnection.objects.exclude(business=business).filter(
        Q(waba_id=waba_id) | Q(phone_number_id=phone_number_id)
    ).exists()
    if conflict:
        raise MetaOnboardingError("Ce compte ou numéro WhatsApp est déjà relié à une autre fiche E-Shelle.")

    if not coexistence:
        token = _exchange_signup_code(code)
    if existing:
        ScheduledBusinessWhatsAppMessage.objects.filter(
            connection=existing,
            status=ScheduledBusinessWhatsAppMessage.Status.SCHEDULED,
        ).update(
            status=ScheduledBusinessWhatsAppMessage.Status.CANCELLED,
            last_error="La connexion WhatsApp a été remplacée ; planifiez de nouveau après vérification.",
            updated_at=timezone.now(),
        )
        connection = existing
        connection.waba_id = waba_id
        connection.phone_number_id = phone_number_id
        connection.meta_business_id = meta_business_id
        connection.catalog_id = ""
        connection.display_phone_number = ""
        connection.webhook_subscribed = False
        connection.status = BusinessWhatsAppConnection.Status.CONNECTING
    else:
        connection = BusinessWhatsAppConnection(
            business=business,
            waba_id=waba_id,
            phone_number_id=phone_number_id,
            meta_business_id=meta_business_id,
        )
    connection.phone_registered = coexistence
    if coexistence:
        connection.display_phone_number = str(phone_data.get("display_phone_number", ""))[:32]
    connection.set_access_token(token)
    connection.save()
    return connection, _finish_connection(connection, pin)


def retry_connection_setup(connection, pin):
    if not connection.phone_registered and not re.fullmatch(r"\d{6}", pin or ""):
        raise MetaOnboardingError("Le code PIN WhatsApp doit contenir exactement 6 chiffres.")
    if connection.status != BusinessWhatsAppConnection.Status.ACTION_REQUIRED:
        raise MetaOnboardingError("Cette connexion ne nécessite pas de reprise.")
    return _finish_connection(connection, pin)
