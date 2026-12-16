import re
from datetime import timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from .entitlements import require_whatsapp_entitlement
from .inbox import send_business_reply
from .models import ServiceInquiry, BusinessWhatsAppConnection, BusinessWhatsAppContact, BusinessWhatsAppVoiceCall, WhatsAppQuote
from .onboarding import MetaOnboardingError
from .quote_reminders import LANGUAGES, due_reminders, reminder_text
from .views import _owned_business
from .voice_pilot import recent_calls

Status = WhatsAppQuote.Status


class QuoteForm(forms.ModelForm):
    contact = forms.ModelChoiceField(queryset=BusinessWhatsAppContact.objects.none(), label="Client")
    currency = forms.ChoiceField(choices=[(currency, currency) for currency in ("XAF", "EUR", "CAD", "USD")], label="Devise")

    class Meta:
        model = WhatsAppQuote
        fields = ["contact", "subject", "description", "amount", "currency", "valid_until"]
        labels = {"subject": "Objet", "description": "Détail", "amount": "Montant", "valid_until": "Valable jusqu’au"}
        widgets = {"valid_until": forms.DateInput(attrs={"type": "date"}), "description": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, business, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["contact"].queryset = BusinessWhatsAppContact.objects.filter(business=business, opted_out_at__isnull=True)

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount <= 0:
            raise forms.ValidationError("Indique un montant supérieur à zéro.")
        return amount

    def clean_valid_until(self):
        date = self.cleaned_data["valid_until"]
        if date < timezone.localdate():
            raise forms.ValidationError("Choisis une date de validité à venir.")
        return date


@login_required
@require_http_methods(["GET", "POST"])
@never_cache
def quotes(request, business_id):
    business = _owned_business(request, business_id)
    if not require_whatsapp_entitlement(business, "can_use_crm"):
        return redirect("tarifs")
    source = None
    initial = {}
    inquiries = ServiceInquiry.objects.filter(
        job__connection__business=business, job__message__contact__business=business,
        job__message__contact__consent_service=True, job__message__contact__opted_out_at=None,
        item__business=business, item__is_active=True, quote__isnull=True,
    ).select_related("job__message__contact", "item").order_by("-pk")
    inquiry = None
    inquiry_id = request.GET.get("demande")
    call_id = request.GET.get("appel")
    if inquiry_id:
        if call_id or not inquiry_id.isascii() or not inquiry_id.isdecimal() or len(inquiry_id) > 18:
            raise Http404
        inquiry = get_object_or_404(inquiries, pk=inquiry_id)
        initial = {"contact": inquiry.job.message.contact_id, "subject": inquiry.item.title,
                   "description": inquiry.item.description.split("\n")[0][:500], "currency": "XAF"}
    if call_id:
        if not call_id.isascii() or not call_id.isdecimal() or len(call_id) > 18:
            raise Http404
        connection = get_object_or_404(BusinessWhatsAppConnection, business=business)
        source = get_object_or_404(recent_calls(connection).select_related("contact"), pk=int(call_id),
                                   follow_up_kind=BusinessWhatsAppVoiceCall.RequestKind.QUOTE,
                                   contact__business=business, contact__consent_service=True,
                                   contact__opted_out_at__isnull=True)
        if WhatsAppQuote.objects.filter(source_call=source).exists():
            return redirect("whatsapp_commerce:quotes", business_id=business.pk)
        initial = {"contact": source.contact_id, "subject": source.follow_up_need[:160],
                   "description": "\n".join(filter(None, [source.follow_up_need, source.follow_up_timing]))}
    form = QuoteForm(request.POST if request.method == "POST" else None, business=business, initial=initial)
    if source or inquiry:
        form.fields["contact"].disabled = True
    if inquiry:
        form.fields["subject"].disabled = True
        form.fields["currency"].disabled = True
        form.fields["amount"] = forms.IntegerField(min_value=1, max_value=9999999999, label="Montant total en XAF")
    if request.method == "POST" and form.is_valid():
        if inquiry:
            with transaction.atomic():
                locked = get_object_or_404(ServiceInquiry.objects.select_for_update(), pk=inquiry.pk, quote=None)
                locked.quote = form.save()
                locked.save(update_fields=["quote"])
        elif source:
            with transaction.atomic():
                WhatsAppQuote.objects.get_or_create(source_call=source, defaults=form.cleaned_data)
                BusinessWhatsAppVoiceCall.objects.filter(pk=source.pk, follow_up_closed_at__isnull=True).update(
                    follow_up_closed_at=timezone.now(),
                )
        else:
            form.save()
        messages.success(request, "Brouillon de devis enregistré.")
        return redirect("whatsapp_commerce:quotes", business_id=business.pk)
    records = WhatsAppQuote.objects.filter(contact__business=business).select_related("contact", "serviceinquiry__order__boutique_order").order_by("-created_at", "-pk")
    due = BusinessWhatsAppContact.objects.filter(
        business=business, next_follow_up_at__lte=timezone.localdate(), opted_out_at__isnull=True,
    ).exclude(pipeline_status__in=[BusinessWhatsAppContact.PipelineStatus.WON, BusinessWhatsAppContact.PipelineStatus.LOST])
    page = Paginator(records, 25).get_page(request.GET.get("page"))
    reminder_rows = due_reminders(records).order_by("updated_at", "pk")
    return render(request, "whatsapp_commerce/quotes.html", {
        "business": business, "form": form, "page": page, "due": due[:20], "today": timezone.localdate(),
        "inquiry": inquiry, "inquiries": inquiries[:30], "source_call": source, "reminders": reminder_rows[:10],
    })


@login_required
@require_http_methods(["GET", "POST"])
@never_cache
def quote_reminder(request, business_id, quote_id):
    business = _owned_business(request, business_id)
    if not require_whatsapp_entitlement(business, "can_use_crm"):
        return redirect("tarifs")
    rows = WhatsAppQuote.objects.filter(contact__business=business, pk=quote_id)
    quote = get_object_or_404(rows.select_related("contact"))
    language = (request.POST if request.method == "POST" else request.GET).get("language", business.language)
    if language not in dict(LANGUAGES):
        language = "fr"
    cutoff = timezone.now() - timedelta(hours=24)
    ready = due_reminders(rows).filter(contact__last_inbound_at__gte=cutoff)
    text = reminder_text(quote, language)
    if request.method == "POST":
        if not ready.update(reminder_attempted_at=timezone.now()):
            messages.error(request, "Cette relance ne peut plus être envoyée directement sur WhatsApp.")
        else:
            quote.contact.refresh_from_db()
            if not quote.contact.consent_service or not rows.filter(status=Status.SENT).exists():
                messages.error(request, "Le devis ou le consentement a changé. Vérifie la conversation.")
            else:
                try:
                    send_business_reply(quote.contact, text)
                except MetaOnboardingError:
                    messages.error(request, "Envoi à vérifier dans la conversation WhatsApp.")
                else:
                    rows.update(reminder_sent_at=timezone.now())
                    messages.success(request, "Relance remise à WhatsApp.")
        return redirect("whatsapp_commerce:quotes", business_id=business.pk)
    return render(request, "whatsapp_commerce/quote_reminder.html", {
        "business": business, "quote": quote, "text": text, "language": language, "languages": LANGUAGES,
        "can_send": ready.exists(),
    })


@login_required
@require_POST
def update_quote(request, business_id, quote_id):
    business = _owned_business(request, business_id)
    if not require_whatsapp_entitlement(business, "can_use_crm"):
        return redirect("tarifs")
    rows = WhatsAppQuote.objects.filter(contact__business=business, pk=quote_id)
    quote = get_object_or_404(rows.select_related("contact"))
    action = request.POST.get("action")
    if action == "close":
        rows.filter(status__in=[Status.DRAFT, Status.SENT, Status.ACCEPTED, Status.REVIEW]).update(status=Status.CLOSED, updated_at=timezone.now())
    elif action == "send":
        if rows.filter(status=Status.DRAFT, valid_until__gte=timezone.localdate(), contact__consent_service=True, contact__opted_out_at=None).update(status=Status.SENDING, updated_at=timezone.now()):
            text = f"Devis de {business.display_name}\n{quote.subject}\n{quote.description}\n{quote.amount} {quote.currency}\nValable jusqu’au {quote.valid_until:%d/%m/%Y}.\nRéponds ACCEPTER DEVIS {quote.code} pour donner ton accord."
            if hasattr(quote, "serviceinquiry"):
                text += "\nVotre accord confirme la commande à ce montant. Aucun débit automatique."
            try:
                send_business_reply(quote.contact, text)
            except MetaOnboardingError as exc:
                rows.filter(status=Status.SENDING).update(status=Status.REVIEW, updated_at=timezone.now())
                messages.error(request, str(exc))
            else:
                rows.filter(status=Status.SENDING).update(status=Status.SENT, updated_at=timezone.now())
    else:
        raise Http404
    return redirect("whatsapp_commerce:quotes", business_id=business.pk)


@transaction.atomic
def accept_quote(contact, body):
    match = re.fullmatch(r"ACCEPTER\s+DEVIS\s+([a-f0-9]{32})", body.strip(), re.IGNORECASE)
    if not match:
        return None
    rows = WhatsAppQuote.objects.filter(contact=contact, reference=match[1], valid_until__gte=timezone.localdate())
    quote = rows.select_for_update().filter(status=Status.SENT).first()
    if quote and hasattr(quote, "serviceinquiry"):
        from .immigration_catalog import confirm_service
        return confirm_service(quote, contact)
    if rows.filter(status=Status.SENT).update(status=Status.ACCEPTED, updated_at=timezone.now()):
        return "Ton accord sur le devis a été transmis à l’équipe.", True
    if rows.filter(status=Status.ACCEPTED).exists():
        return "Ton accord a déjà été enregistré.", False
    return "Ce devis est introuvable ou sa validité a expiré.", False
