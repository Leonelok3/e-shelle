"""Manual outbound calls for the owner of a business WhatsApp inbox."""

import json
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .entitlements import require_whatsapp_entitlement
from .models import BusinessWhatsAppConnection, BusinessWhatsAppContact, BusinessWhatsAppVoiceCall
from .onboarding import MetaOnboardingError, _request_meta

Status = BusinessWhatsAppVoiceCall.Status


def valid_sdp(value):
    return isinstance(value, str) and value.startswith("v=0") and len(value) <= 32_768


@login_required
@never_cache
@require_POST
def contact_call(request, business_id, contact_id):
    contact = get_object_or_404(
        BusinessWhatsAppContact.objects.select_related("business"),
        pk=contact_id, business_id=business_id, business__owner=request.user,
    )
    if not require_whatsapp_entitlement(contact.business, "can_use_crm"):
        return JsonResponse({"error": "Les appels nécessitent un espace WhatsApp Business actif."}, status=403)
    try:
        data = json.loads(request.body)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return JsonResponse({"error": "Demande d’appel invalide."}, status=400)
    action = data.get("action")
    connection = BusinessWhatsAppConnection.objects.filter(
        business=contact.business, status=BusinessWhatsAppConnection.Status.ACTIVE, webhook_subscribed=True,
    ).first()
    token = connection.get_access_token() if connection else ""
    if not token:
        return JsonResponse({"error": "La connexion Meta et ses webhooks doivent être actifs."}, status=409)
    account = connection.phone_number_id
    number = contact.phone.lstrip("+")
    call_account = {"messaging_account_id": connection.waba_id} if connection.waba_id.isdecimal() else {}
    try:
        if action in ("status", "end"):
            call_id = data.get("call_id")
            if not isinstance(call_id, int) or not 0 < call_id <= 2**63 - 1:
                return JsonResponse({"error": "Appel introuvable."}, status=404)
            call = get_object_or_404(
                BusinessWhatsAppVoiceCall, pk=call_id, connection=connection, phone_number_id=account,
                waba_id=connection.waba_id, contact=contact, browser_outgoing=True,
            )
            if action == "status":
                return JsonResponse({"status": call.status, "sdp_answer": call.sdp_answer})
            if call.status in (Status.CONNECTING, Status.ACTIVE):
                result = _request_meta("POST", f"{account}/calls", token=token, payload={
                    **call_account, "messaging_product": "whatsapp", "action": "terminate", "call_id": call.meta_call_id,
                })
                if result.get("success") is not True:
                    raise MetaOnboardingError("Meta n’a pas confirmé la fin de l’appel.")
                call.status = Status.ENDED
                call.sdp_answer = ""
                call.save(update_fields=["status", "sdp_answer", "updated_at"])
            return JsonResponse({"status": call.status})

        if contact.opted_out_at:
            return JsonResponse({"error": "Ce contact s’est désinscrit."}, status=403)
        if action == "permission":
            if not contact.last_inbound_at or contact.last_inbound_at < timezone.now() - timedelta(hours=24):
                return JsonResponse({"error": "Attends un nouveau message avant de demander l’autorisation d’appel."}, status=403)
            result = _request_meta("POST", f"{account}/messages", token=token, payload={
                "messaging_product": "whatsapp", "recipient_type": "individual", "to": number,
                "type": "interactive", "interactive": {
                    "type": "call_permission_request", "action": {"name": "call_permission_request"},
                    "body": {"text": f"{contact.business.name[:180]} souhaite vous appeler sur WhatsApp pour répondre à votre demande."},
                },
            })
            if not result.get("messages"):
                raise MetaOnboardingError("Meta n’a pas confirmé la demande d’autorisation.")
            return JsonResponse({"status": "requested"})
        offer = data.get("sdp_offer")
        if action != "start" or not valid_sdp(offer):
            return JsonResponse({"error": "L’offre audio du navigateur est invalide."}, status=400)
        permission = _request_meta("GET", f"{account}/call_permissions", token=token,
                                   params={"user_wa_id": number})
        if not any(
            item.get("action_name") == "start_call" and item.get("can_perform_action") is True
            for item in permission.get("actions", [])
        ):
            return JsonResponse({"error": "Le contact doit autoriser les appels WhatsApp."}, status=403)
        result = _request_meta("POST", f"{account}/calls", token=token, payload={
            **call_account, "messaging_product": "whatsapp", "action": "connect", "to": number,
            "session": {"sdp_type": "offer", "sdp": offer},
        })
        meta_id = next((row.get("id") for row in result.get("calls", []) if row.get("id")), "")
        if not isinstance(meta_id, str) or not meta_id or len(meta_id) > 255:
            raise MetaOnboardingError("Meta n’a pas confirmé le lancement de l’appel.")
        call, _ = BusinessWhatsAppVoiceCall.objects.get_or_create(
            connection=connection, meta_call_id=meta_id,
            defaults={"phone_number_id": account, "waba_id": connection.waba_id,
                      "browser_outgoing": True, "status": Status.CONNECTING},
        )
        if not call.browser_outgoing or call.phone_number_id != account or call.waba_id != connection.waba_id:
            raise MetaOnboardingError("Cet appel ne correspond pas à la connexion actuelle.")
        call.contact = contact
        call.save(update_fields=["contact"])
        return JsonResponse({"call_id": call.pk})
    except MetaOnboardingError as exc:
        suffix = f" (code Meta {exc.code})" if exc.code else ""
        return JsonResponse({"error": f"Appel WhatsApp indisponible{suffix}. Vérifie l’accès aux appels dans Meta."}, status=502)


def record_outgoing_event(connection, event, call_id):
    session = event.get("session")
    answer = session.get("sdp") if isinstance(session, dict) and session.get("sdp_type") == "answer" else ""
    ended = event.get("event") == "terminate"
    if not ended and (event.get("event") != "connect" or not valid_sdp(answer)):
        return
    account = {"phone_number_id": connection.phone_number_id, "waba_id": connection.waba_id}
    call, _ = BusinessWhatsAppVoiceCall.objects.get_or_create(
        connection=connection, meta_call_id=call_id,
        defaults={**account, "browser_outgoing": True, "status": Status.CONNECTING},
    )
    active = BusinessWhatsAppVoiceCall.objects.filter(
        pk=call.pk, browser_outgoing=True, status__in=(Status.CONNECTING, Status.ACTIVE), **account,
    )
    if ended:
        active.update(status=Status.ENDED, sdp_answer="", updated_at=timezone.now())
    else:
        active.update(sdp_answer=answer, updated_at=timezone.now())


def record_outgoing_statuses(connection, statuses):
    if not isinstance(statuses, list):
        return
    for event in statuses:
        if not isinstance(event, dict) or event.get("type") != "call":
            continue
        calls = BusinessWhatsAppVoiceCall.objects.filter(
            connection=connection, meta_call_id=event.get("id"),
            phone_number_id=connection.phone_number_id, waba_id=connection.waba_id,
            browser_outgoing=True, status__in=(Status.CONNECTING, Status.ACTIVE),
        )
        now = timezone.now()
        if event.get("status") == "REJECTED":
            calls.update(status=Status.FAILED, sdp_answer="", error_code="rejected", updated_at=now)
        elif event.get("status") == "ACCEPTED":
            calls.filter(status=Status.CONNECTING).update(status=Status.ACTIVE, answered_at=now, updated_at=now)
