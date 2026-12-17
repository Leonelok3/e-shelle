"""Business-owned workspace for setup, agent controls and pilot outcomes."""

import logging
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.mail import send_mail
from django.core.cache import cache
from django.core.paginator import Paginator
from django.db.models import F
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from business.growth import weekly_business_summary, weekly_summary_text
from business.sectors import inventory_url
from core.whatsapp import public_whatsapp_number
from immobilier_cameroun.agency import is_estate_agency, public_agency_properties
from salonhub.bookings.models import Appointment

from .activation import activation_context
from .catalog_forwarding import receiver_number
from .checkout import checkout_enabled, verified_order_payment
from .entitlements import whatsapp_entitlements
from .follow_ups import booking_cases, payment_cases, review_cases
from .models import (
    BusinessWhatsAppBooking, BusinessWhatsAppConnection, BusinessWhatsAppReplyJob, BusinessWhatsAppVoiceCall,
    BusinessWhatsAppVoiceProfile,
    ScheduledBusinessWhatsAppMessage, WhatsAppCatalogChange, WhatsAppDraftOrder, WhatsAppOfferClick,
)
from .views import _owned_business
from .voice import voice_available
from .voice_pilot import recent_calls
from .quality import LANGUAGES as QUALITY_LANGUAGES, quality_context, reference_answers, simulate_quality


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SetupStep:
    title: str
    complete: bool
    url: str
    action: str
    detail: str


def _setup_steps(business, connection, activation, *, eligible, estate, offers, dashboard, inventory, agenda):
    setup = activation["setup"]
    profile = reverse("business:business_edit", args=[business.pk])
    connection_url = dashboard + "#whatsapp-connection"
    connection_action = "Ouvrir la connexion WhatsApp"
    connection_detail = " ".join(activation["connection_blockers"])
    if not eligible:
        connection_url = reverse("provider_special_offer", query={"business": business.pk, "plan": "business"})
        connection_action = "Voir les formules Business et Premium"
        connection_detail = "Une formule Business ou Premium active est nécessaire pour connecter ton numéro."
    elif connection and connection.status == BusinessWhatsAppConnection.Status.ACTION_REQUIRED:
        connection_url = dashboard + "#whatsapp-connection-action"
        connection_action = "Reprendre la configuration Meta"
    elif not connection or connection.status == BusinessWhatsAppConnection.Status.DISCONNECTED:
        connection_detail = "Ouvre la connexion et sélectionne le numéro de cette entreprise dans Meta."

    publication_url, publication_action, publication_detail = (
        profile, "Vérifier les coordonnées",
        "Vérifie les coordonnées de la fiche. Si elle est masquée, contacte E-Shelle pour demander sa publication.",
    )
    visibility_expired = business.free_visibility_expires_at and business.free_visibility_expires_at <= timezone.now()
    if not business.is_published and (business.is_active or visibility_expired):
        publication_url, publication_action, publication_detail = (
            reverse("business:business_progress", args=[business.pk]) + "#bilan-abonnement",
            "Vérifier le statut de la formule", "Vérifie la durée de visibilité ou le statut de l’abonnement de la fiche.",
        )

    test_action = "Préparer le test WhatsApp"
    test_detail = "Prépare le message et envoie-le depuis un numéro de test différent du numéro de l’entreprise."
    if activation["can_enable"]:
        test_action = "Activer les réponses clients"
        test_detail = "Le test peut être validé. Vérifie la réponse reçue sur ton téléphone, puis active l’agent."
    elif activation["test_pending"]:
        test_action = "Voir le message de test"
        test_detail = "Envoie depuis le numéro de test le message préparé par E-Shelle, puis actualise le résultat."
    elif activation["test_running"]:
        test_action = "Vérifier le résultat du test"
        test_detail = "Le message de test est en cours de traitement. Consulte le résultat avant d’activer l’agent."
    elif not getattr(settings, "WHATSAPP_COMMERCE_AI_ENABLED", False):
        test_action = "Voir l’état du test"
        test_detail = "E-Shelle doit activer l’envoi automatique avant que tu puisses lancer le test."

    steps = [
        SetupStep("Publier la fiche", business.is_published, publication_url, publication_action, publication_detail),
        SetupStep("Ajouter la première offre", offers > 0, inventory,
                  "Ouvrir mes biens" if estate else "Ouvrir le catalogue",
                  "Publie un bien disponible." if estate else "Ajoute une offre et vérifie qu’elle est visible dans le catalogue."),
        SetupStep("Connecter le numéro WhatsApp Business", eligible and not activation["connection_blockers"],
                  connection_url, connection_action, connection_detail),
        SetupStep("Configurer les réponses de l’agent", not activation["setup_blockers"],
                  dashboard + "#agent-settings-title", "Ouvrir les réglages",
                  " ".join(activation["setup_blockers"])),
    ]
    if estate:
        steps.append(SetupStep("Relier l’agenda des visites", agenda, dashboard + "#agent-booking-service",
                               "Choisir l’agenda", "Sélectionne une prestation de visite et enregistre les réglages."))
    steps.append(SetupStep(
        "Tester la conversation et activer l’agent",
        bool(setup and connection.agent_enabled and setup.activated_at and activation["test_ready"]
             and (activation["test_received"] or activation["test_can_confirm"])),
        dashboard + "#agent-test-title", test_action, test_detail,
    ))
    return steps


def _results(business, since):
    clicks = WhatsAppOfferClick.objects.filter(connection__business=business, created_at__gte=since)
    paid = WhatsAppDraftOrder.objects.filter(
        business=business, status=WhatsAppDraftOrder.Status.CONFIRMED,
        confirmed_at__gte=since, payment_transaction__commande_id=F("boutique_order__pk"),
    ).exclude(boutique_order__statut__in=["annulee", "remboursee"]).filter(verified_order_payment())
    bookings = BusinessWhatsAppBooking.objects.filter(
        contact__business=business, appointment__created_at__gte=since,
        appointment__status__in=[Appointment.Status.CONFIRMED, Appointment.Status.DONE],
    )
    converted = set(paid.filter(source_click__in=clicks).values_list("contact_id", flat=True))
    converted.update(bookings.filter(source_click__in=clicks).values_list("contact_id", flat=True))
    contacts = clicks.filter(entry_message__isnull=False).values("entry_message__contact_id").distinct().count()
    return {
        "clicks": clicks.count(),
        "conversations": contacts, "converted": len(converted),
        "paid": paid.count(), "bookings": bookings.count(),
        "handoffs": BusinessWhatsAppReplyJob.objects.filter(
            message__contact__business=business, message__is_activation_test=False,
            message__created_at__gte=since, status=BusinessWhatsAppReplyJob.Status.REVIEW,
        ).count(),
        "failed": ScheduledBusinessWhatsAppMessage.objects.filter(
            contact__business=business, workflow__business=business, updated_at__gte=since,
            status=ScheduledBusinessWhatsAppMessage.Status.FAILED,
        ).count(),
    }


@login_required
@require_GET
@never_cache
def agent_center(request, business_id):
    business = _owned_business(request, business_id)
    eligible = whatsapp_entitlements(business)["can_use_crm"]
    connection = BusinessWhatsAppConnection.objects.filter(business=business).first()
    activation = activation_context(connection)
    setup = activation["setup"]
    estate = is_estate_agency(business)
    offers = (public_agency_properties(business) if estate else business.catalog_items.filter(is_active=True)).count()
    dashboard = reverse("whatsapp_commerce:business_dashboard", args=[business.pk])
    inventory = inventory_url(business)
    agenda = bool(setup and setup.booking_service_id)
    payment = checkout_enabled(business.pk)
    steps = _setup_steps(
        business, connection, activation, eligible=eligible, estate=estate, offers=offers,
        dashboard=dashboard, inventory=inventory, agenda=agenda,
    )
    next_step = next((step for step in steps if not step.complete), None)
    return render(request, "whatsapp_commerce/agent_center.html", {
        "business": business, "eligible": eligible, "estate": estate, "dashboard": dashboard,
        "steps": steps, "done": sum(step.complete for step in steps), "next_step": next_step,
        "offers": offers, "inventory": inventory, "agenda": agenda, "payment": payment,
        "can_import": bool(receiver_number()), "voice_ready": bool(setup and setup.voice_enabled and voice_available()),
        "results": _results(business, timezone.now() - timedelta(days=7)),
        "open_cases": payment_cases(business).count() + booking_cases(business).count() + review_cases(business).count(),
    })


@login_required
@require_POST
def send_pilot_digest(request, business_id):
    business = _owned_business(request, business_id)
    email = request.user.email
    if not email:
        messages.error(request, "Renseigne ton adresse e-mail dans ton compte pour recevoir le récapitulatif.")
    else:
        summary = weekly_business_summary(business, timezone.now())
        base_url = settings.SITE_URL.rstrip("/")
        progress = reverse("business:business_progress", args=[business.pk])
        action_url = summary["action"][1]
        if action_url.startswith("#"):
            action_url = progress + action_url
        body = (f"{business.display_name}\n\n{weekly_summary_text(summary)}\n"
                f"{base_url}{action_url}\n\nVoir le bilan · {base_url}{progress}#bilan-hebdomadaire")
        sent = send_mail("Ton bilan hebdomadaire E‑Shelle", body, settings.DEFAULT_FROM_EMAIL, [email], fail_silently=True)
        if sent:
            messages.success(request, "Récapitulatif envoyé à l’adresse de ton compte.")
        else:
            messages.error(request, "Le récapitulatif n’a pas pu être envoyé. Les chiffres restent disponibles ici.")
    return redirect("whatsapp_commerce:agent_center", business_id=business.pk)


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def voice_pilot(request, business_id):
    business = _owned_business(request, business_id)
    connection = BusinessWhatsAppConnection.objects.filter(business=business).select_related("call_assistant").first()
    can_connect = whatsapp_entitlements(business)["can_connect"]
    connected = bool(
        connection and connection.status == BusinessWhatsAppConnection.Status.ACTIVE
        and connection.webhook_subscribed
    )
    profile = getattr(connection, "call_assistant", None)
    if request.method == "POST":
        language = request.POST.get("greeting", "")
        if not profile or not can_connect or language not in dict(profile._meta.get_field("greeting_language").choices):
            return HttpResponseBadRequest("Langue ou assistant indisponible.")
        profile.greeting_language = language
        profile.save(update_fields=["greeting_language"])
        messages.success(request, "Langue d’accueil enregistrée pour les prochains appels.")
        return redirect("whatsapp_commerce:voice_pilot", business.pk)
    configured = bool(connected and business.is_published and profile and profile.enabled)
    number = public_whatsapp_number(connection.display_phone_number, business.country) if configured else ""
    calls = []
    last_answer = None
    verified_languages = set()
    if connection:
        events = recent_calls(connection)
        calls = list(events.select_related("contact", "whatsappquote").order_by("-created_at", "-pk")[:10])
        last_answer = events.filter(answered_at__isnull=False).order_by("-answered_at").first()
        verified_languages = set(events.exclude(pilot_language="").values_list("pilot_language", flat=True))
    return render(request, "whatsapp_commerce/voice_pilot.html", {
        "business": business, "connected": connected, "configured": configured, "can_connect": can_connect,
        "can_use_crm": can_connect,
        "business_number_url": f"https://wa.me/{number}" if number else "",
        "last_answer": last_answer, "calls": calls,
        "voice_profile": profile, "pilot_languages": [
            (code, label, code in verified_languages) for code, label in BusinessWhatsAppVoiceCall.PilotLanguage.choices
        ],
    })


@login_required
@require_POST
def verify_voice_call(request, business_id, call_id):
    business = _owned_business(request, business_id)
    connection = get_object_or_404(BusinessWhatsAppConnection, business=business)
    language = request.POST.get("language")
    if language not in BusinessWhatsAppVoiceCall.PilotLanguage.values:
        return HttpResponseBadRequest()
    calls = recent_calls(connection).filter(
        pk=call_id, status=BusinessWhatsAppVoiceCall.Status.ENDED, answered_at__isnull=False,
    )
    if not calls.filter(pilot_language="").update(pilot_language=language) and not calls.filter(pilot_language=language).exists():
        raise Http404
    return redirect("whatsapp_commerce:voice_pilot", business_id=business.pk)


@login_required
@require_POST
def voice_pilot_consent(request, business_id):
    business = _owned_business(request, business_id)
    profiles = BusinessWhatsAppVoiceProfile.objects.filter(connection__business=business)
    choice = request.POST.get("publication")
    if choice == "allow":
        profiles.filter(publication_consent_at__isnull=True).update(publication_consent_at=timezone.now())
    elif choice == "revoke":
        profiles.update(publication_consent_at=None, public_results={})
    else:
        return HttpResponseBadRequest()
    return redirect("whatsapp_commerce:voice_pilot", business_id=business.pk)


@login_required
@require_http_methods(["GET", "POST"])
@never_cache
def quality_checks(request, business_id):
    business = _owned_business(request, business_id)
    connection = BusinessWhatsAppConnection.objects.filter(business=business).select_related("call_assistant", "activation").first()
    language = request.POST.get("language", request.LANGUAGE_CODE)
    if language not in QUALITY_LANGUAGES:
        language = "fr"
    facts = quality_context(business, connection, language)
    results = []
    error = ""
    using_reference = False
    if request.method == "POST":
        if not cache.add(f"whatsapp-voice-quality:{business.pk}", True, timeout=60):
            error = "wait"
        else:
            try:
                results = simulate_quality(facts, language)
            except (RuntimeError, ValueError) as exc:
                logger.warning("Agent quality simulation failed for business %s (%s)", business.pk, type(exc).__name__)
                results = reference_answers(facts, language)
                using_reference = True
    return render(request, "whatsapp_commerce/quality.html", {
        "business": business, "facts": facts, "language": language, "languages": QUALITY_LANGUAGES,
        "results": results, "error": error, "using_reference": using_reference,
    })


@login_required
@require_GET
@never_cache
def catalog_history(request, business_id):
    business = _owned_business(request, business_id)
    rows = WhatsAppCatalogChange.objects.filter(business=business).order_by("-created_at", "-pk")
    return render(request, "whatsapp_commerce/catalog_history.html", {"business": business, "page": Paginator(rows, 30).get_page(request.GET.get("page"))})
