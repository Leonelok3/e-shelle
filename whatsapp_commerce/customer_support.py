"""Customer-directed contact and handoff for the business WhatsApp agents."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import timedelta

from core.whatsapp import public_whatsapp_number

from .models import BusinessWhatsAppMessage, BusinessWhatsAppReplyJob


Channel = BusinessWhatsAppReplyJob.FollowUpChannel
WRITTEN = re.compile(
    r"\b(?:pas d'appel|sans appel|par ecrit|par message|ici sur whatsapp|"
    r"(?:ne |n')?(?:peux|peut|pourrai|veux|souhaite) pas (?:\w+ ){0,2}"
    r"(?:parler|causer|appeler|decrocher|repondre au telephone|prendre (?:un |l'|d')?appel)|"
    r"pas disponible pour un appel|prefere (?:ecrire|discuter ici)|"
    r"(?:ecrivez|repondez|contactez)[ -]moi (?:sur whatsapp|par message|ici)|"
    r"(?:can't|cannot|don't want to) (?:take (?:a |the )?call|talk|speak|call)|"
    r"(?:text|message) me|by (?:text|message)|over text)\b"
)
CALLBACK = re.compile(r"\b(?:r?appelle[ -]moi|r?appelez[ -]moi|me rappel(?:er|iez)|call me(?: back)?|callback)\b")
CONTACT = re.compile(
    r"\b(?:(?:votre|ton) (?:numero(?! (?:de|du|des)\b)|telephone)|"
    r"numero (?:de telephone|de whatsapp|de l'agence|pour vous joindre)|(?:your|the) phone number|number to call|"
    r"(?:vous|te|l'agence|l'equipe) (?:appeler|joindre|contacter)|"
    r"appeler (?:l'agence|l'equipe|sur whatsapp)|appels? (?:directs?|whatsapp)|comment (?:joindre|contacter|appeler)|"
    r"(?:call|reach|contact) (?:you|the team|the agency)|(?:can|could|may) i call)\b"
)
HUMAN = re.compile(
    r"\b(?:parler (?:a|avec) (?:un[e]? |l')?(?:humain|personne|conseiller|responsable|equipe)|"
    r"(?:speak|talk) (?:to|with) (?:a |the )?(?:human|person|advisor|team))\b"
)
VISIT_DAY = re.compile(r"\b(?:aujourd'hui|demain|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|\d{4}-\d{2}-\d{2})\b")
VISIT_TIME = re.compile(r"\b(?:[01]?\d|2[0-3])\s*(?:h\s*\d{0,2}|:[0-5]\d)\b")
VISIT_URGENCY = re.compile(r"\b(?:en urgence|d'urgence|urgent[e]?)\b")
ENGLISH = re.compile(r"\b(?:i|my|please|you|whats|want|can't|cannot|could|thanks|hello|need|where|when)\b")
SMALL_TALK = re.compile(r"(?:bonjour|salut|bonsoir|allo+|hello|hi|ok|oui|yes|d'accord|merci|thanks|visite|rdv|creneau)[\s!?.]*")
CHECK_IN = re.compile(r"(?:allo+|vous etes la|des nouvelles|j'attends (?:votre|la) (?:reponse|proposition))[\s!?.]*")


@dataclass(frozen=True)
class SupportReply:
    body: str
    channel: str = ""
    handoff: bool = False


def normalize_customer_text(body):
    folded = unicodedata.normalize("NFKD", body.casefold().replace("’", "'"))
    return " ".join("".join(char for char in folded if not unicodedata.combining(char)).split())


def requested_channel(body):
    text = normalize_customer_text(body)
    if WRITTEN.search(text):
        return Channel.WHATSAPP
    if CALLBACK.search(text):
        return Channel.PHONE
    return ""


def visit_follow_up(body):
    text = normalize_customer_text(body)
    if CHECK_IN.fullmatch(text):
        return "status"
    if re.search(r"\b(?:bien\s+#?\d|ouvrir|ouvert|horaires|reporter|rdv|autre bien)\b", text):
        return ""
    timing = VISIT_DAY.search(text) or VISIT_TIME.search(text) or VISIT_URGENCY.search(text)
    if timing and ((timing.start() == 0 and len(text.split()) <= 4) or re.search(
        r"\b(?:visite|disponible|libre|convient|possible|creneau)\b", text,
    )):
        return "availability"
    return ""


def booking_intake_reply(body):
    text = normalize_customer_text(body)
    has_day, has_time = VISIT_DAY.search(text), VISIT_TIME.search(text)
    if has_day and has_time:
        return "J’ai transmis le jour et l’heure souhaités à l’équipe. Elle vous répondra ici pour confirmer le créneau."
    if has_day:
        question = "À quelle heure êtes-vous disponible ?"
    elif has_time:
        question = "Quel jour vous conviendrait ?"
    else:
        question = "Quel jour et à quelle heure êtes-vous disponible ?"
    return f"J’ai transmis votre demande à l’équipe. {question} L’équipe vous répondra ici pour confirmer le créneau."


def handoff_confirmation(body, channel=""):
    text = normalize_customer_text(body)
    has_time = VISIT_DAY.search(text) or VISIT_TIME.search(text) or re.search(r"\b(?:tomorrow|today|at \d)\b", text)
    if ENGLISH.search(text):
        if channel == Channel.WHATSAPP:
            return "I’ve passed your request to the team. They’ll get back to you here on WhatsApp with the available options."
        if channel == Channel.PHONE:
            return "I’ve passed your callback request to the team for this number." + (
                "" if has_time else " Feel free to send a convenient time here."
            )
        return "I’ve passed your request to the team. They’ll follow up here once they’ve reviewed it."
    if channel == Channel.WHATSAPP:
        return "J’ai transmis votre demande à l’équipe. Elle vous répondra ici sur WhatsApp avec les options possibles, par écrit."
    if channel == Channel.PHONE:
        return "J’ai transmis votre demande de rappel à l’équipe pour ce numéro." + (
            "" if has_time else " Vous pouvez indiquer ici le moment qui vous convient."
        )
    return "J’ai transmis votre demande à l’équipe. Elle vous répondra ici après l’avoir examinée."


def _contact_details(connection, *, whatsapp_call, english):
    business = connection.business
    phone = public_whatsapp_number(business.phone, business.country) if business.is_published else ""
    whatsapp = public_whatsapp_number(connection.display_phone_number, business.country)
    lines = []
    if phone:
        lines.append(f"{'Direct line' if english else 'Appel direct'} +{phone}")
    if whatsapp:
        lines.append(f"WhatsApp https://wa.me/{whatsapp}")
        if whatsapp_call:
            lines.append(
                "Open the chat and tap the call icon if it’s available." if english else
                "Ouvrez la discussion et utilisez l’icône d’appel si elle est disponible."
            )
    lines.append("Tell me what you need right here in the chat." if english else
                 "Vous pouvez m’expliquer votre besoin ici, par écrit.")
    return "\n".join(lines)


def contact_reply(job, connection, body):
    text = normalize_customer_text(body)
    channel = requested_channel(body)
    if channel == Channel.PHONE or HUMAN.search(text):
        return SupportReply(handoff_confirmation(body, channel), channel, handoff=True)
    if channel == Channel.WHATSAPP:
        # Keep the customer's own wording in the thread, including any detail in this turn.
        details = WRITTEN.sub(" ", text)
        has_details = re.search(r"\b(?:besoin de|je cherche|je veux|je voudrais|souhaite|pour le|pour un[e]?|"
                                r"budget|visite|rdv|devis|studio|rendez-vous|looking for|i need|quote|appointment)\b", details)
        recent = job.message.contact.messages.filter(
            pk__lt=job.message_id, created_at__gte=job.message.created_at - timedelta(hours=24),
            direction=BusinessWhatsAppMessage.Direction.INBOUND, is_activation_test=False, message_type="text",
        ).order_by("-pk").values_list("body", flat=True)[:4]
        past = [normalize_customer_text(value) for value in recent]
        if has_details or any(
            len(value.split()) >= 4 and not (WRITTEN.search(value) or CALLBACK.search(value) or CONTACT.search(value) or HUMAN.search(value))
            for value in past
        ):
            return SupportReply(handoff_confirmation(body, channel), channel, handoff=True)
        question = (
            "Of course, we can stay on WhatsApp. What do you need help with?" if ENGLISH.search(text) else
            "Bien sûr, on peut continuer par écrit ici. De quoi avez-vous besoin exactement ?"
        )
        return SupportReply(question, channel)
    if CONTACT.search(text) or text.strip(" .?!") in {
        "contact", "le numero", "numero", "telephone", "whatsapp", "phone number",
    }:
        return SupportReply(_contact_details(connection, whatsapp_call="whatsapp" in text, english=bool(ENGLISH.search(text))))
    if not text:
        return None
    previous = BusinessWhatsAppReplyJob.objects.filter(
        connection=connection, message__contact_id=job.message.contact_id, message_id__lt=job.message_id,
        message__created_at__gte=job.message.created_at - timedelta(hours=24), activation_code="",
        status__in=(BusinessWhatsAppReplyJob.Status.SENT, BusinessWhatsAppReplyJob.Status.REVIEW),
    ).order_by("-message_id").values_list("status", "follow_up_channel", "booking_help").first()
    if previous == (BusinessWhatsAppReplyJob.Status.SENT, Channel.WHATSAPP, ""):
        if SMALL_TALK.fullmatch(text):
            return SupportReply("")
        return SupportReply(handoff_confirmation(body, Channel.WHATSAPP), Channel.WHATSAPP, handoff=True)
    return None
