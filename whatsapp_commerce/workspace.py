from datetime import timedelta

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

from business.models import AICreditLedger, BusinessCatalogItem, ProviderPlan
from business.sectors import inventory_url
from .automations import _has_marketing_consent, schedule_sales_follow_ups
from .checkout import checkout_enabled
from .entitlements import whatsapp_entitlements
from .models import (AgentAnswer, AgentTraining, AgentWorkspace, BusinessWhatsAppActivation,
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

    connection = BusinessWhatsAppConnection.objects.filter(business=business, status="active").first()
    setup = BusinessWhatsAppActivation.objects.filter(connection=connection).first() if connection else None
    dashboard, training = url("business_dashboard"), url("training")
    stats = insights(business)
    steps = [
        ("Vérifier la fiche et le métier", business.name and business.module and business.city,
         reverse("business:business_edit", args=[business.pk])),
        ("Connecter WhatsApp", connection, dashboard+"#whatsapp-connection"),
        ("Ajouter une offre ou une réponse", BusinessCatalogItem.objects.filter(business=business).exists()
         or AgentAnswer.objects.filter(business=business, published=True).exists(), training+"#documents"),
        ("Choisir les rôles", config.roles, "#roles"),
        ("Personnaliser l’accueil", AgentTraining.objects.filter(business=business).exclude(greeting="").exists(), training+"#settings"),
        ("Tester sur WhatsApp", setup and setup.test_reply_id, dashboard+"#agent-test-title"),
        ("Activer les réponses", connection and connection.agent_enabled, dashboard+"#agent-settings-title"),
        ("Suivre les premiers résultats", stats["sent"], training+"#results"),
    ]
    leads = list(active.order_by("-priority", "-updated_at")[:30]) if eligible and config.memory else []
    for lead in leads:
        lead.can_follow = (lead.priority and "marketing" in config.roles and not lead.contact.agent_paused
                           and _has_marketing_consent(lead.contact))
    roles = [(key, name, detail, url(route)+anchor) for key, (name, detail, route, anchor) in ROLES.items()]
    return render(request, "whatsapp_commerce/workspace.html", {
        "business": business, "config": config, "eligible": eligible, "roles": roles, "leads": leads,
        "steps": steps, "done": sum(bool(step[1]) for step in steps), "stats": stats, "training": training,
        "dashboard": dashboard, "inventory": inventory_url(business), "checkout": checkout_enabled(business.pk),
        "usage": usage(business), "pending": CreditRequest.objects.filter(business=business, credited_at=None).first(),
        "plans": ProviderPlan.objects.filter(is_active=True, plan_level__in=["business", "premium"]),
        "renew": reverse("provider_special_offer", query={"business": business.pk, "plan": business.plan if eligible else "business"}),
        "expiring": business.subscription_expires_at and business.subscription_expires_at <= timezone.now()+timedelta(days=7),
    })
