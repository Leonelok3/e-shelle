"""Prepare the next human reply using the incoming conversation and open case."""

from .customer_support import Channel, ENGLISH, VISIT_DAY, VISIT_TIME, normalize_customer_text
from .follow_ups import conversation_cases, customer_context
from .services import normalize_phone


def _case_subject(case, business):
    if case.follow_up_property and case.follow_up_property.agence_id == business.pk:
        return case.follow_up_property.titre
    if case.follow_up_item and case.follow_up_item.business_id == business.pk:
        return case.follow_up_item.display_title
    if case.follow_up_service and case.follow_up_service.salon.owner_id == business.owner_id:
        return case.follow_up_service.name
    return ""


def _next_action(case, messages):
    context = normalize_customer_text(" ".join(message.body for message in messages))
    english = any(message.language.split("-")[0] == "en" for message in messages) or bool(ENGLISH.search(context))
    if case.follow_up_channel == Channel.PHONE:
        return "Rappeler le client", ""
    if case.booking_help:
        has_day, has_time = bool(VISIT_DAY.search(context)), bool(VISIT_TIME.search(context))
        if has_day and has_time:
            draft = (
                "Hello, I’ve received your preferred time. I’ll check availability and reply here with what’s possible." if english else
                "Bonjour, j’ai bien reçu le créneau souhaité. Je vérifie les disponibilités et je vous réponds ici avec les possibilités."
            )
            return "Vérifier le créneau demandé", draft
        if has_day:
            question = "What time suits you on the day you mentioned?" if english else "À quelle heure êtes-vous disponible le jour indiqué ?"
        elif has_time:
            question = "Which day works for you at that time?" if english else "Quel jour vous conviendrait à cette heure ?"
        else:
            question = "What day and time work for you?" if english else "Quel jour et à quelle heure êtes-vous disponible ?"
        greeting = "Hello, I’ll help with your appointment request." if english else "Bonjour, je reprends votre demande de rendez-vous."
        return "Préciser les disponibilités", f"{greeting} {question}"
    if case.follow_up_channel == Channel.WHATSAPP:
        draft = (
            "Hello, I’ll check the options for your request and get back to you here in writing." if english else
            "Bonjour, je vérifie les options pour votre demande et je vous réponds ici par écrit."
        )
        return "Répondre par écrit sur WhatsApp", draft
    draft = (
        "Hello, I’m looking into your request. I’ll get back to you here once I’ve checked the details." if english else
        "Bonjour, je reprends votre demande. Je vous réponds ici après avoir vérifié les détails."
    )
    return "Vérifier la demande et répondre", draft


def handoff_brief(connection, contact, selected_case_id=None):
    if not connection or not contact or contact.opted_out_at:
        return None
    cases = conversation_cases(contact.business).filter(
        connection=connection, phone_number_id=connection.phone_number_id, message__contact=contact,
    ).select_related("message__contact", "follow_up_property", "follow_up_item", "follow_up_service__salon")
    if selected_case_id is not None:
        if not (selected_case_id.isascii() and selected_case_id.isdecimal() and len(selected_case_id) <= 18):
            return None
        cases = cases.filter(pk=selected_case_id)
    case = cases.order_by("-message_id").first()
    if case is None:
        return None
    messages = customer_context(case)
    action, draft = _next_action(case, messages)
    return {
        "case": case,
        "subject": _case_subject(case, contact.business),
        "messages": messages,
        "action": action,
        "draft": draft,
        "call_number": normalize_phone(contact.phone) if case.follow_up_channel == Channel.PHONE else "",
    }
