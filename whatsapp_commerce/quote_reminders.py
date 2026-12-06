from datetime import timedelta

from django.utils import timezone

from .models import WhatsAppQuote


LANGUAGES = (("fr", "Français"), ("en", "English"), ("pt", "Português"))


def due_reminders(rows):
    return rows.filter(
        status=WhatsAppQuote.Status.SENT, updated_at__lte=timezone.now() - timedelta(days=1),
        valid_until__gte=timezone.localdate(), reminder_attempted_at__isnull=True,
        contact__consent_service=True, contact__opted_out_at__isnull=True,
    )


def reminder_text(quote, language):
    if language == "en":
        intro = "Hello, do you have any questions about this quote?"
        validity = "Valid until"
        accept = "To accept it, reply"
    elif language == "pt":
        intro = "Olá, tem alguma pergunta sobre este orçamento?"
        validity = "Válido até"
        accept = "Para aceitar, responda"
    else:
        intro = "Bonjour, avez-vous des questions sur ce devis ?"
        validity = "Valable jusqu’au"
        accept = "Pour l’accepter, répondez"
    return (
        f"{intro}\n{quote.subject} · {quote.amount} {quote.currency}\n"
        f"{validity} {quote.valid_until:%d/%m/%Y}.\n{accept} ACCEPTER DEVIS {quote.code}"
    )
