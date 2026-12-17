"""Consent-gated, single-contact WhatsApp template follow-ups."""

import logging
import json
import re
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .entitlements import require_whatsapp_entitlement
from .models import (
    BusinessWhatsAppAudit,
    BusinessWhatsAppContact,
    BusinessWhatsAppConnection,
    BusinessWhatsAppMessage,
    ScheduledBusinessWhatsAppMessage,
)
from .onboarding import MetaOnboardingError, _request_meta
from .services import normalize_phone

logger = logging.getLogger(__name__)
_BODY_VARIABLE = re.compile(r"\{\{\s*(\d+)\s*\}\}")


def _has_marketing_consent(contact):
	return bool(
		contact.consent_marketing
		or (contact.marketing_opt_in and contact.consented_at)
	) and not contact.opted_out_at


def _connection_for_business(business):
    connection = BusinessWhatsAppConnection.objects.filter(
        business=business,
        status=BusinessWhatsAppConnection.Status.ACTIVE,
    ).first()
    if connection is None or not connection.get_access_token():
        raise MetaOnboardingError("Connectez le compte WhatsApp Business de cette fiche.")
    return connection


def get_approved_template_catalog(business):
    if not require_whatsapp_entitlement(business, "can_automate"):
        raise MetaOnboardingError("Les relances automatiques nécessitent une formule Business active.")
    connection = _connection_for_business(business)
    result = _request_meta(
        "GET",
        f"{connection.waba_id}/message_templates",
        token=connection.get_access_token(),
        params={
            "fields": "name,status,language,category,components",
            "limit": 100,
        },
    )
    templates = result.get("data", [])
    if not isinstance(templates, list):
        raise MetaOnboardingError("Meta a retourné un catalogue de modèles invalide.")
    return [
        template for template in templates
        if isinstance(template, dict)
        and template.get("status") == "APPROVED"
        and str(template.get("category", "")).upper() in {"MARKETING", "UTILITY"}
    ]


def _body_variable_count(template):
    body = None
    components = template.get("components", [])
    if not isinstance(components, list):
        raise MetaOnboardingError("Meta a retourné des composants de modèle invalides.")
    for component in components:
        if not isinstance(component, dict):
            continue
        component_type = str(component.get("type", "")).upper()
        text = str(component.get("text", ""))
        if component_type == "HEADER" and str(component.get("format", "TEXT")).upper() != "TEXT":
            raise MetaOnboardingError("Les en-têtes média ou dynamiques de ce modèle ne sont pas pris en charge.")
        if component_type not in {"BODY", "HEADER", "FOOTER", "BUTTONS"}:
            raise MetaOnboardingError("Ce type de composant Meta n’est pas pris en charge.")
        if component_type == "BODY":
            body = text
            remaining = {key: value for key, value in component.items() if key != "text"}
            if _BODY_VARIABLE.search(json.dumps(remaining, ensure_ascii=False)):
                raise MetaOnboardingError(
                    "Ce modèle contient des variables de bouton non prises en charge."
                )
        elif _BODY_VARIABLE.search(json.dumps(component, ensure_ascii=False)):
            raise MetaOnboardingError(
                "Ce modèle contient des variables dans un en-tête ou un bouton non pris en charge."
            )
    if body is None:
        return 0
    numbers = [int(value) for value in _BODY_VARIABLE.findall(body)]
    expected = list(range(1, max(numbers, default=0) + 1))
    if sorted(set(numbers)) != expected:
        raise MetaOnboardingError("Les variables du corps du modèle ne sont pas séquentielles.")
    return len(expected)


def _find_approved_template(business, name, language):
    for template in get_approved_template_catalog(business):
        if template.get("name") == name and template.get("language") == language:
            _body_variable_count(template)
            return template
    raise MetaOnboardingError("Ce modèle et cette langue ne sont pas approuvés par Meta pour ce WABA.")


def _sales_follow_up_template_config():
    configured = getattr(settings, "WHATSAPP_COMMERCE_FOLLOW_UP_TEMPLATES", {})
    return configured if isinstance(configured, dict) else {}


def _has_stop_quick_reply(template):
    components = template.get("components", [])
    if not isinstance(components, list):
        return False
    for component in components:
        if not isinstance(component, dict) or str(component.get("type", "")).upper() != "BUTTONS":
            continue
        for button in component.get("buttons", []):
            if (
                isinstance(button, dict)
                and str(button.get("type", "")).upper() == "QUICK_REPLY"
                and str(button.get("text", "")).strip().casefold() == "stop"
            ):
                return True
    return False


def _sales_follow_up_parameters(contact, template):
    variable_count = _body_variable_count(template)
    values = [contact.display_name or contact.phone, contact.business.name]
    if variable_count > len(values):
        return None
    return values[:variable_count]


def schedule_sales_follow_ups(contact, *, draft=None):
    """Queue J+1/J+3/J+7 only for opted-in contacts and approved STOP templates."""
    if not getattr(settings, "WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED", False):
        return 0
    if not _has_marketing_consent(contact):
        return 0
    if not require_whatsapp_entitlement(contact.business, "can_automate"):
        return 0
    connection = BusinessWhatsAppConnection.objects.filter(
        business=contact.business,
        status=BusinessWhatsAppConnection.Status.ACTIVE,
        automations_enabled=True,
    ).first()
    if connection is None or not connection.get_access_token():
        return 0
    config = _sales_follow_up_template_config()
    if not any(
        isinstance(config.get(f"j{day}"), dict) and config[f"j{day}"].get("name")
        for day in (1, 3, 7)
    ):
        return 0
    try:
        approved = get_approved_template_catalog(contact.business)
    except MetaOnboardingError:
        logger.warning(
            "WhatsApp Business: catalogue de modèles indisponible pour les relances automatiques.",
            exc_info=True,
        )
        return 0
    by_name_language = {
        (template.get("name"), template.get("language")): template
        for template in approved
    }
    now = timezone.now()
    created = 0
    with transaction.atomic():
        contact = BusinessWhatsAppContact.objects.select_for_update().get(pk=contact.pk)
        connection = BusinessWhatsAppConnection.objects.select_for_update().get(pk=connection.pk)
        if (
            not _has_marketing_consent(contact)
            or not connection.automations_enabled
            or connection.status != BusinessWhatsAppConnection.Status.ACTIVE
        ):
            return 0
        if contact.agent_paused or contact.pipeline_status in ("won", "lost") or contact.business_id != connection.business_id:
            return 0
        if draft is not None:
            from .commercial import opportunities
            if not opportunities(contact.business).filter(pk=draft.pk, contact=contact, connection=connection).exists():
                return 0
            if ScheduledBusinessWhatsAppMessage.objects.filter(workflow_order=draft, workflow_action="recover").exists():
                return 0
        if ScheduledBusinessWhatsAppMessage.objects.filter(
            contact=contact, workflow__isnull=True,
            status__in=(
                ScheduledBusinessWhatsAppMessage.Status.SCHEDULED,
                ScheduledBusinessWhatsAppMessage.Status.SENDING,
            ),
        ).exists():
            return 0
        for day in (1, 3, 7):
            template_config = config.get(f"j{day}")
            if not isinstance(template_config, dict):
                continue
            name = str(template_config.get("name", ""))
            language = str(template_config.get("language", "fr"))
            template = by_name_language.get((name, language))
            if not template or not _has_stop_quick_reply(template):
                if name:
                    logger.warning(
                        "WhatsApp Business: relance J+%s ignorée; modèle non approuvé ou sans bouton STOP.",
                        day,
                    )
                continue
            try:
                parameters = _sales_follow_up_parameters(contact, template)
            except MetaOnboardingError:
                logger.warning(
                    "WhatsApp Business: relance J+%s ignorée; structure du modèle non prise en charge.",
                    day,
                    exc_info=True,
                )
                continue
            if parameters is None:
                logger.warning(
                    "WhatsApp Business: relance J+%s ignorée; variables de modèle non prises en charge.",
                    day,
                )
                continue
            scheduled = ScheduledBusinessWhatsAppMessage.objects.create(
                contact=contact,
                connection=connection,
                template_name=name,
                template_language=language,
                body_parameters=parameters,
                scheduled_for=now + timedelta(days=day),
                workflow_order=draft, workflow_action="recover" if draft else "",
            )
            BusinessWhatsAppAudit.objects.create(
                connection=connection,
                contact=contact,
                event_type="follow_up_scheduled",
                action=f"j{day}",
                details={
                    "scheduled_message_id": scheduled.pk,
                    "template_name": name,
                    "cadence": f"J+{day}",
                    "stop_quick_reply_required": True,
                },
            )
            created += 1
    return created


def schedule_template_follow_up(
    contact,
    *,
    template_name,
    template_language,
    body_parameters,
    scheduled_for,
    created_by,
):
    if not getattr(settings, "WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED", False):
        raise MetaOnboardingError("Les relances WhatsApp sont désactivées par la configuration de sécurité.")
    business = contact.business
    if not require_whatsapp_entitlement(business, "can_automate"):
        raise MetaOnboardingError("Les relances automatiques nécessitent une formule Business active.")
    if not _has_marketing_consent(contact):
        raise MetaOnboardingError("Un consentement marketing explicite et actif est obligatoire.")
    if not normalize_phone(contact.phone):
        raise MetaOnboardingError("Le numéro du contact n’est pas valide.")
    now = timezone.now()
    if scheduled_for < now + timedelta(minutes=2) or scheduled_for > now + timedelta(days=30):
        raise MetaOnboardingError("Choisissez une date entre 2 minutes et 30 jours à partir de maintenant.")
    if not re.fullmatch(r"[a-z0-9_]{1,128}", template_name or ""):
        raise MetaOnboardingError("Le nom du modèle Meta est invalide.")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{2,32}", template_language or ""):
        raise MetaOnboardingError("La langue du modèle Meta est invalide.")
    if not isinstance(body_parameters, list) or any(
        not isinstance(value, str) or not value.strip() or len(value) > 1024
        for value in body_parameters
    ):
        raise MetaOnboardingError("Les paramètres doivent être une liste de textes non vides.")

    template = _find_approved_template(business, template_name, template_language)
    if _body_variable_count(template) != len(body_parameters):
        raise MetaOnboardingError("Le nombre de valeurs ne correspond pas aux variables du corps du modèle.")
    connection = _connection_for_business(business)
    if not connection.automations_enabled:
        raise MetaOnboardingError("Les relances doivent être activées par le propriétaire de cette fiche.")
    scheduled = ScheduledBusinessWhatsAppMessage.objects.create(
        contact=contact,
        connection=connection,
        template_name=template_name,
        template_language=template_language,
        body_parameters=[value.strip() for value in body_parameters],
        scheduled_for=scheduled_for,
        created_by=created_by,
    )
    BusinessWhatsAppAudit.objects.create(
        connection=connection,
        contact=contact,
        event_type="follow_up_scheduled",
        action="scheduled",
        details={"scheduled_message_id": scheduled.pk, "template_name": template_name},
    )
    return scheduled


def cancel_scheduled_contact_messages(contact, reason="Le consentement de contact est inactif.", *, include_workflows=True):
    messages = ScheduledBusinessWhatsAppMessage.objects.filter(
        contact=contact,
        status=ScheduledBusinessWhatsAppMessage.Status.SCHEDULED,
    )
    if not include_workflows:
        messages = messages.filter(workflow__isnull=True)
    return messages.update(
        status=ScheduledBusinessWhatsAppMessage.Status.CANCELLED,
        last_error=reason[:500],
        updated_at=timezone.now(),
    )


def cancel_all_scheduled_follow_ups(reason):
    return ScheduledBusinessWhatsAppMessage.objects.filter(
        status=ScheduledBusinessWhatsAppMessage.Status.SCHEDULED,
    ).update(
        status=ScheduledBusinessWhatsAppMessage.Status.CANCELLED,
        last_error=reason[:500],
        updated_at=timezone.now(),
    )


def cancel_disabled_connection_follow_ups():
    return ScheduledBusinessWhatsAppMessage.objects.filter(
        status=ScheduledBusinessWhatsAppMessage.Status.SCHEDULED,
        connection__automations_enabled=False,
    ).update(
        status=ScheduledBusinessWhatsAppMessage.Status.CANCELLED,
        last_error="Les relances sont désactivées pour cette fiche business.",
        updated_at=timezone.now(),
    )


def send_scheduled_template_message(message_id):
    from .workflows import ObsoleteWorkflow, validate_workflow_template, workflow_buttons, workflow_parameters

    if not getattr(settings, "WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED", False):
        ScheduledBusinessWhatsAppMessage.objects.filter(
            pk=message_id,
            status=ScheduledBusinessWhatsAppMessage.Status.SCHEDULED,
        ).update(
            status=ScheduledBusinessWhatsAppMessage.Status.CANCELLED,
            last_error="Les relances WhatsApp sont désactivées côté serveur.",
            updated_at=timezone.now(),
        )
        return False
    with transaction.atomic():
        scheduled = (
            ScheduledBusinessWhatsAppMessage.objects.select_for_update()
            .select_related("contact__business", "connection")
            .filter(pk=message_id)
            .first()
        )
        if (
            scheduled is None
            or scheduled.status != ScheduledBusinessWhatsAppMessage.Status.SCHEDULED
            or scheduled.scheduled_for > timezone.now()
        ):
            return False
        scheduled.status = ScheduledBusinessWhatsAppMessage.Status.SENDING
        scheduled.last_error = ""
        scheduled.save(update_fields=["status", "last_error", "updated_at"])

    contact = scheduled.contact
    try:
        business = contact.business
        if not require_whatsapp_entitlement(business, "can_automate"):
            raise MetaOnboardingError("La formule Business n’est plus active.")
        if not _has_marketing_consent(contact):
            raise MetaOnboardingError("Le consentement marketing n’est plus actif.")
        connection = BusinessWhatsAppConnection.objects.filter(
            pk=scheduled.connection_id,
            business=business,
            status=BusinessWhatsAppConnection.Status.ACTIVE,
        ).first()
        if connection is None or not connection.automations_enabled or not connection.get_access_token():
            raise MetaOnboardingError("La connexion WhatsApp n’est plus active.")
        template = _find_approved_template(
            business,
            scheduled.template_name,
            scheduled.template_language,
        )
        configured_follow_up = any(
            isinstance(item, dict)
            and item.get("name") == scheduled.template_name
            and item.get("language", "fr") == scheduled.template_language
            for item in _sales_follow_up_template_config().values()
        )
        if not scheduled.workflow_id and configured_follow_up and not _has_stop_quick_reply(template):
            raise MetaOnboardingError("Le modèle de relance doit inclure un bouton de réponse rapide STOP.")
        if not scheduled.workflow_id and _body_variable_count(template) != len(scheduled.body_parameters):
            raise MetaOnboardingError("Les variables du modèle approuvé ont changé depuis la planification.")
        business.refresh_from_db()
        contact = BusinessWhatsAppContact.objects.get(pk=scheduled.contact_id)
        if not require_whatsapp_entitlement(business, "can_automate"):
            raise MetaOnboardingError("La formule Business n’est plus active.")
        if not _has_marketing_consent(contact):
            raise MetaOnboardingError("Le consentement marketing n’est plus actif.")
        if contact.business_id != connection.business_id or scheduled.connection_id != connection.pk:
            raise MetaOnboardingError("Le contact et le WABA planifié ne correspondent plus.")
        if not scheduled.workflow_id and (contact.agent_paused or contact.pipeline_status in ("won", "lost")):
            raise ObsoleteWorkflow("Suivi commercial interrompu ou terminé.")
        if not scheduled.workflow_id and scheduled.workflow_action == "recover":
            from .models import WhatsAppDraftOrder, AgentWorkspace
            roles = AgentWorkspace.objects.filter(business=business).values_list("roles", flat=True).first()
            if (not configured_follow_up or not roles or "marketing" not in roles
                    or not WhatsAppDraftOrder.objects.filter(
                        pk=scheduled.workflow_order_id, business=business, contact=contact, connection=connection,
                        catalog_item__business=business, catalog_item__is_active=True,
                        status="awaiting_confirmation", follow_up_closed_at=None,
                    ).exists()):
                raise ObsoleteWorkflow("La commande ou la relance n’est plus disponible.")
        replied_after_schedule = (
            contact.last_inbound_at and contact.last_inbound_at > scheduled.created_at
        ) or BusinessWhatsAppMessage.objects.filter(
            contact=contact,
            direction=BusinessWhatsAppMessage.Direction.INBOUND,
            created_at__gt=scheduled.created_at,
        ).exists()
        if replied_after_schedule and not scheduled.workflow_id:
            scheduled.status = ScheduledBusinessWhatsAppMessage.Status.CANCELLED
            scheduled.last_error = "Le contact a répondu après la planification de cette relance."
            scheduled.save(update_fields=["status", "last_error", "updated_at"])
            BusinessWhatsAppAudit.objects.create(
                connection=connection,
                contact=contact,
                event_type="follow_up_cancelled",
                action="customer_replied",
                details={"scheduled_message_id": scheduled.pk},
            )
            return False

        buttons = []
        if scheduled.workflow_id:
            validate_workflow_template(scheduled.workflow.kind, template)
            connection.refresh_from_db()
            scheduled.body_parameters = workflow_parameters(scheduled, contact, connection)
            contact.refresh_from_db()
            if not _has_marketing_consent(contact) or not contact.consent_service or contact.agent_paused:
                raise ObsoleteWorkflow("Le consentement ou la disponibilité du contact a changé avant l’envoi.")
            buttons = workflow_buttons(scheduled)
        template_payload = {
            "name": scheduled.template_name,
            "language": {"code": scheduled.template_language},
        }
        if scheduled.body_parameters:
            template_payload["components"] = [{
                "type": "body",
                "parameters": [
                    {"type": "text", "text": value}
                    for value in scheduled.body_parameters
                ],
            }]
        if buttons:
            template_payload.setdefault("components", []).extend(buttons)
        response = _request_meta(
            "POST",
            f"{connection.phone_number_id}/messages",
            token=connection.get_access_token(),
            payload={
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": normalize_phone(contact.phone).lstrip("+"),
                "type": "template",
                "template": template_payload,
            },
        )
        wa_messages = response.get("messages", [])
        wa_message_id = str(wa_messages[0].get("id", "")) if wa_messages else ""
        if not wa_message_id:
            raise MetaOnboardingError("Meta n’a pas confirmé la prise en charge du modèle.")
        BusinessWhatsAppMessage.objects.create(
            contact=contact,
            wa_message_id=wa_message_id,
            direction=BusinessWhatsAppMessage.Direction.OUTBOUND,
            message_type="template",
            body=f"Modèle envoyé : {scheduled.template_name}",
            status="sent",
            meta_timestamp=timezone.now(),
        )
        scheduled.status = ScheduledBusinessWhatsAppMessage.Status.SENT
        scheduled.wa_message_id = wa_message_id
        scheduled.sent_at = timezone.now()
        scheduled.last_error = ""
        scheduled.save(update_fields=[
            "status", "wa_message_id", "sent_at", "last_error", "updated_at",
        ])
        if scheduled.workflow_watch_id:
            from .models import WhatsAppWatch
            from .watches import watch_key

            watch = scheduled.workflow_watch
            if watch and watch_key(watch) == scheduled.workflow_key:
                WhatsAppWatch.objects.filter(pk=watch.pk, requested_at=watch.requested_at).update(active=False)
        BusinessWhatsAppAudit.objects.create(
            connection=connection,
            contact=contact,
            event_type="follow_up_sent",
            action="template_sent",
            details={
                "scheduled_message_id": scheduled.pk,
                "template_name": scheduled.template_name,
                "wa_message_id": wa_message_id,
            },
        )
        return True
    except ObsoleteWorkflow as exc:
        scheduled.status = ScheduledBusinessWhatsAppMessage.Status.CANCELLED
        scheduled.last_error = str(exc)[:500]
    except MetaOnboardingError as exc:
        scheduled.status = ScheduledBusinessWhatsAppMessage.Status.FAILED
        scheduled.last_error = str(exc)[:500]
        BusinessWhatsAppAudit.objects.create(
            connection=scheduled.connection,
            contact=contact,
            event_type="follow_up_failed",
            action="template_rejected",
            details={"scheduled_message_id": scheduled.pk, "error": str(exc)[:400]},
        )
    except Exception:
        scheduled.status = ScheduledBusinessWhatsAppMessage.Status.FAILED
        scheduled.last_error = "Échec de l’envoi. Vérifiez le statut Meta avant toute nouvelle planification."
        logger.exception("WhatsApp Business: relance planifiée en échec (message_id=%s).", message_id)
        BusinessWhatsAppAudit.objects.create(
            connection=scheduled.connection,
            contact=scheduled.contact,
            event_type="follow_up_failed",
            action="send_error",
            details={"scheduled_message_id": scheduled.pk, "error_type": "unexpected_error"},
        )
    scheduled.save(update_fields=["status", "last_error", "updated_at"])
    return False


def send_due_template_follow_ups(limit=10):
    if not getattr(settings, "WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED", False):
        cancel_all_scheduled_follow_ups("Les relances WhatsApp sont désactivées côté serveur.")
        return 0
    cancel_disabled_connection_follow_ups()
    due_ids = list(
        ScheduledBusinessWhatsAppMessage.objects.filter(
            status=ScheduledBusinessWhatsAppMessage.Status.SCHEDULED,
            scheduled_for__lte=timezone.now(),
            connection__automations_enabled=True,
        ).order_by("scheduled_for", "pk").values_list("pk", flat=True)[:limit]
    )
    return sum(send_scheduled_template_message(message_id) for message_id in due_ids)
