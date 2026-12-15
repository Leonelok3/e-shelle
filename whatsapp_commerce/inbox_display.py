"""Display-only helpers for a business owner's inbox."""
from datetime import timedelta

from django.conf import settings
from django.core.paginator import Paginator
from django.urls import reverse
from django.db.models import OuterRef, Subquery
from django.db.models.functions import Substr

from .handoff_brief import handoff_brief
from .models import BusinessWhatsAppMessage as Message


def contact_page(contacts, page):
    latest = Message.objects.filter(
        contact_id=OuterRef("pk"), is_activation_test=False,
    ).order_by("-created_at", "-pk")
    rows = contacts.annotate(
        preview=Subquery(latest.annotate(snippet=Substr("body", 1, 80)).values("snippet")[:1]),
        preview_at=Subquery(latest.values("created_at")[:1]),
        preview_direction=Subquery(latest.values("direction")[:1]),
    )
    return Paginator(rows, 30).get_page(page)


def immigration_topic(connection, contact, history, brief, params):
    if not connection or contact.opted_out_at:
        return "", None
    from .immigration_agent import IMMIGRATION_REQUEST, PROPERTY_REQUEST, _command, is_immigration_inbox

    if not is_immigration_inbox(connection):
        return "", None
    if "case" in params:
        if not brief:
            return "", None
        current = brief["case"].message
    else:
        current = history.filter(direction=Message.Direction.INBOUND).first()
    if not current or current.message_type not in {"text", "interactive", "button"}:
        return "", None
    command = _command(current.body)
    if PROPERTY_REQUEST.search(command) or command == "quitter immigration":
        return "", None
    if command not in {"immigration97", "canada", "allemagne", "allemand"} and not IMMIGRATION_REQUEST.search(command):
        return "", None
    if "canada" in command or command in {"tef", "tcf"}:
        return "Immigration · Canada", current
    if "allemagne" in command or command in {"allemand", "ausbildung", "chancenkarte"}:
        return "Immigration · Allemagne", current
    return "Immigration", current


def immigration_brief(topic, current, brief):
    if brief and brief["call_number"]:
        return {**brief, "subject": topic}
    question = "Votre projet concerne-t-il le Canada ou l’Allemagne ?"
    if topic.endswith("Canada"):
        question = "Pour le Canada, souhaitez-vous préparer le TCF ou le TEF, étudier ou chercher un emploi ?"
    elif topic.endswith("Allemagne"):
        question = "Pour l’Allemagne, souhaitez-vous apprendre la langue, préparer un examen ou trouver une Ausbildung ?"
    return {
        "case": None, "messages": [current], "subject": topic, "call_number": "",
        "action": "Préciser le projet du client", "draft": "Bonjour, merci pour votre message. " + question,
    }


def conversation_context(connection, contact, params, now):
    if not contact:
        return {}
    history = contact.messages.filter(is_activation_test=False).order_by("-created_at", "-pk")
    messages = Paginator(history.select_related("reply_job"), 100).get_page(params.get("history"))
    brief = handoff_brief(connection, contact, params.get("case"))
    topic, current = immigration_topic(connection, contact, history, brief, params)
    if topic:
        brief = immigration_brief(topic, current, brief)
        base = settings.SITE_URL.rstrip("/")
        resources = [
            ("Essai Canada", base + reverse("canada_landing") + "#essai"),
            ("Pass Canada", base + reverse("canada_journey:cad_pass")),
            ("Essai Allemagne", base + reverse("allemagne_hub") + "#essai"),
            ("Pass Allemagne", base + reverse("germany_opportunities:premium_pricing")),
        ]
    else:
        resources = []
    expires = contact.last_inbound_at + timedelta(hours=24) if contact.last_inbound_at else None
    return {
        "conversation_messages": list(reversed(messages.object_list)),
        "history_page": messages,
        "handoff_brief": brief,
        "inbox_topic": topic,
        "inbox_resources": resources,
        "reply_window_open": bool(expires and expires >= now),
        "reply_until": expires,
    }
