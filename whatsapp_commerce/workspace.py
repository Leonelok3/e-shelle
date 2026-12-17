from datetime import date, timedelta

from .commercial import overview, opportunities
from .models import BusinessWhatsAppContact as Contact

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Sum
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from business.models import AICreditLedger, ProviderPlan
from immobilier_cameroun.agency import is_estate_agency, public_agency_properties
from .activation import activation_context, selected_catalog
from .immigration_agent import is_immigration_inbox
from .immigration_catalog import SERVICES
from .models import ServiceInquiry
from .services import normalize_phone
from .order_operations import orders_for_business, paid_orders
from business.sectors import inventory_url
from .automations import _has_marketing_consent, schedule_sales_follow_ups
from .checkout import checkout_enabled
from .entitlements import whatsapp_entitlements
from .models import (AgentAnswer, AgentTraining, AgentWorkspace,
                     BusinessWhatsAppConnection, CreditRequest, SalesBrief)
from .sales_memory import TTL
from .training_insights import insights
from .views import _owned_business

ROLES = {
    "welcome": ("Accueil", "Accueillir et orienter les visiteurs", "training", "#settings"),
    "sales": ("Commercial", "Qualifier une demande et suivre les commandes", "order_operations", ""),
    "agenda": ("Secrétariat", "Préciser le besoin et suivre les rendez-vous", "today", ""),
    "support": ("Service client", "Identifier le problème et passer la main", "follow_up_list", ""),
    "marketing": ("Marketing", "Préparer les campagnes et relances autorisées", "business_campaigns", "#prepare-campaign"),
    "director": ("Direction commerciale", "Analyser les résultats et les priorités", "offer_report", ""),
    "coach": ("Formateur", "Enseigner des réponses et guider les exercices", "training", "#teach"),
}


def usage(business):
    rows = AICreditLedger.objects.filter(business=business, created_at__date__gte=timezone.localdate().replace(day=1))
    totals = dict.fromkeys(["Texte IA", "Transcription", "Synthèse vocale"], 0)
    for row in rows.filter(reason__in=totals).values("reason", "movement").annotate(n=Sum("quantity")).order_by():
        totals[row["reason"]] += row["n"] * (1 if row["movement"] == "debit" else -1)
    return totals


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def center(request, business_id):
    business = _owned_business(request, business_id)
    eligible = whatsapp_entitlements(business)["can_use_crm"]
    config = AgentWorkspace.objects.filter(business=business).first() or AgentWorkspace(business=business)
    rows = SalesBrief.objects.filter(contact__business=business)
    active = rows.filter(updated_at__gte=timezone.now()-TTL, contact__opted_out_at=None).exclude(
        contact__pipeline_status__in=["won", "lost"]).select_related("contact")
    if request.method == "POST":
        action = request.POST.get("action")
        if action in ("track", "recover") and eligible:
            ref = request.POST.get("contact", "")
            if not ref.isascii() or not ref.isdigit() or len(ref) > 18:
                return HttpResponseBadRequest("Contact incorrect.")
            contacts = Contact.objects.filter(business=business, opted_out_at=None)
            contact = get_object_or_404(contacts, pk=ref)
            if action == "track":
                stage = request.POST.get("stage")
                raw = request.POST.get("due")
                try:
                    due = date.fromisoformat(raw) if raw else None
                except ValueError:
                    return HttpResponseBadRequest("Date incorrecte.")
                if stage not in Contact.PipelineStatus.values:
                    return HttpResponseBadRequest("Étape incorrecte.")
                contacts.filter(pk=contact.pk).update(
                    pipeline_status=stage, next_follow_up_at=None if stage in ("won", "lost") else due)
                messages.success(request, "Suivi enregistré.")
            else:
                if ("marketing" not in config.roles or request.POST.get("confirm") != "yes"
                        or not _has_marketing_consent(contact)):
                    return HttpResponseBadRequest("Accord et confirmation nécessaires.")
                draft = get_object_or_404(opportunities(business), contact=contact)
                n = schedule_sales_follow_ups(contact, draft=draft)
                messages.info(request, f"{n} relance(s) programmée(s)." if n else
                              "Aucun nouvel envoi prévu. Vérifie les modèles Meta, les accords et les relances existantes.")
            return redirect(reverse("whatsapp_commerce:workspace", args=[business.pk])+"#crm")
        if action == "starter":
            with transaction.atomic():
                team, _ = AgentWorkspace.objects.select_for_update().get_or_create(business=business)
                if not team.roles:
                    team.roles = ["welcome", "sales", "support"]
                    if business.module in ("services", "edu", "formation", "resto"):
                        team.roles.append("agenda")
                    if business.module in ("edu", "formation"):
                        team.roles.append("coach")
                    team.save(update_fields=["roles"])
                    messages.success(request, "Équipe prête à personnaliser. Les envois restent sous ton contrôle.")
            return redirect(reverse("whatsapp_commerce:workspace", args=[business.pk])+"#roles")
        if action == "roles":
            roles = [key for key in ROLES if key in request.POST.getlist("roles")]
            memory = eligible and "memory" in request.POST
            with transaction.atomic():
                AgentWorkspace.objects.update_or_create(business=business, defaults={"roles": roles, "memory": memory})
                if not memory:
                    rows.delete()
            messages.success(request, "Équipe mise à jour.")
        elif action == "recharge" and eligible:
            quantity = request.POST.get("quantity", "")
            if not quantity.isdecimal() or len(quantity) > 6 or not int(quantity):
                return HttpResponseBadRequest("Quantité incorrecte.")
            _, created = CreditRequest.objects.get_or_create(business=business, credited_at=None,
                                                             defaults={"quantity": int(quantity)})
            messages.info(request, "Demande enregistrée, sans débit." if created else "Une demande est déjà en cours.")
        elif action in ("erase", "follow") and request.POST.get("brief", "").isdecimal():
            if action == "erase":
                get_object_or_404(rows, pk=request.POST["brief"]).delete()
            elif (eligible and config.memory and "marketing" in config.roles
                  and request.POST.get("confirm") == "yes"):
                lead = get_object_or_404(active, pk=request.POST["brief"], priority=True, contact__agent_paused=False)
                n = schedule_sales_follow_ups(lead.contact) if _has_marketing_consent(lead.contact) else 0
                messages.info(request, f"{n} relance(s) programmée(s)." if n else
                              "Aucune nouvelle relance. Vérifie les accords, les automatisations et les modèles Meta.")
            else:
                return HttpResponseBadRequest("Confirmation requise.")
        else:
            return HttpResponseBadRequest("Action indisponible.")
        return redirect("whatsapp_commerce:workspace", business.pk)

    def url(name):
        return reverse("whatsapp_commerce:"+name, args=[business.pk])

    connection = BusinessWhatsAppConnection.objects.filter(business=business).first()
    activation = activation_context(connection)
    setup = activation["setup"]
    dashboard, training = url("business_dashboard"), url("training")
    stats = insights(business)
    profile = reverse("business:business_edit", args=[business.pk])
    renew = reverse("provider_special_offer", query={"business": business.pk, "plan": business.plan if eligible else "business"})
    inventory = inventory_url(business)
    add = inventory_url(business, add=True)
    offers = business.catalog_items.filter(is_active=True)
    if is_estate_agency(business):
        offers = public_agency_properties(business)
    elif business.module == "hebergement" and hasattr(business, "hospitality"):
        offers = business.hospitality.units.filter(active=True)
    offer_count = offers.count()
    connected = eligible and not activation["connection_blockers"]
    configured = connected and not activation["setup_blockers"]
    tested = configured and (activation["test_received"] or activation["test_can_confirm"])
    enabled = tested and activation["test_ready"] and setup.activated_at and connection.agent_enabled
    connect = dashboard+"#whatsapp-connection" if eligible else renew
    settings_link = dashboard+"#agent-settings-title" if connected else connect
    test_link = dashboard+"#agent-test-title" if configured else settings_link
    learned = AgentAnswer.objects.filter(business=business, published=True).exists()
    personalized = AgentTraining.objects.filter(business=business).exclude(greeting="").exists()
    steps = [
        ("Compléter la fiche", business.name and business.module and business.city and business.clean_whatsapp_number,
         profile, "Vérifie le métier, la ville et le numéro WhatsApp."),
        ("Ajouter une offre", offer_count, inventory if offer_count else add,
         "Ajoute un produit ou un service avec son prix, une photo et une description."),
        ("Connecter WhatsApp Business", connected, connect,
         (" ".join(activation["connection_blockers"]) if eligible else "Choisis une formule Business ou Premium pour connecter le numéro.")),
        ("Choisir les rôles", config.roles, "#roles", "Sélectionne les missions utiles à ton activité et enregistre ton équipe."),
        ("Entraîner l’agent", learned or personalized, training+"#teach",
         "Publie une première réponse ou personnalise le message d’accueil."),
        ("Régler les réponses", configured, settings_link,
         " ".join(activation["setup_blockers"]) or "Sélectionne les offres et les sujets que l’agent peut présenter."),
        ("Tester sur WhatsApp", tested, test_link, "Envoie le message de test depuis un autre numéro et vérifie la réponse."),
        ("Activer les réponses", enabled, test_link, "Confirme la réception du test avant d’activer les réponses clients."),
    ]
    next_step = next((step for step in steps if not step[1]), None)
    orders = orders_for_business(business).exclude(boutique_order__statut__in=["annulee", "remboursee"])
    to_check = orders.exclude(pk__in=paid_orders(orders).values("pk")).count() if eligible else 0
    leads = list(active.order_by("-priority", "-updated_at")[:30]) if eligible and config.memory else []
    for lead in leads:
        lead.can_follow = (lead.priority and "marketing" in config.roles and not lead.contact.agent_paused
                           and _has_marketing_consent(lead.contact))
    storefront = []
    number = ""
    if eligible and connection and is_immigration_inbox(connection) and setup and setup.answer_catalog:
        number = normalize_phone(connection.display_phone_number).lstrip("+")
        storefront = [(item.sku[4:], item) for item in selected_catalog(connection).filter(
            sku__in=["I97-"+code for code in SERVICES])]
    pending_quotes = ServiceInquiry.pending_for(business).count() if storefront else 0
    roles = [(key, name, detail, url(route)+anchor) for key, (name, detail, route, anchor) in ROLES.items()]
    return render(request, "whatsapp_commerce/workspace.html", {
        "crm": overview(request, business, orders) if eligible else None,
        "business": business, "config": config, "eligible": eligible, "roles": roles, "leads": leads,
        "storefront": storefront, "store_number": number, "pending_quotes": pending_quotes,
        "steps": steps, "done": sum(bool(step[1]) for step in steps), "stats": stats, "training": training,
        "dashboard": dashboard, "inventory": inventory, "checkout": checkout_enabled(business.pk),
        "usage": usage(business), "pending": CreditRequest.objects.filter(business=business, credited_at=None).first(),
        "plans": ProviderPlan.objects.filter(is_active=True, plan_level__in=["business", "premium"]),
        "renew": renew, "next_step": next_step, "add": add, "offer_count": offer_count, "connected": connected,
        "enabled": bool(enabled), "settings_link": settings_link, "test_link": test_link, "to_check": to_check,
        "expiring": business.subscription_expires_at and business.subscription_expires_at <= timezone.now()+timedelta(days=7),
    })
