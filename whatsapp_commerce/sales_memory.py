"""Structured, opt-in CRM signals. Never persist the free-form prompt here."""
import re
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .entitlements import whatsapp_entitlements
from .models import AgentWorkspace, SalesBrief
from .immigration_opportunities import _web
from .training_engine import COUNTRY, GREETINGS, TRADES, normalize, tool_link, topic

TTL = timedelta(days=90)
CLEAR = {"oublie mon projet", "efface mon projet", "oubliez mon projet"}
BUDGET = re.compile(r"\bbudget (?:de |est de )?(\d{1,5}(?: \d{3})?|\d{6,8}) (fcfa|xaf|eur|cad)\b")
PROJECTS = {"job": "Emploi", "study": "Études", "cv": "CV", "training": "Ausbildung",
            "interview": "Entretien", "news": "Actualités"}


def extract(text, special):
    data = {}
    if re.search(r"\b(pas|jamais|aucun|annule|ne veux plus)\b", text):
        return data
    if special:
        country = COUNTRY.search(text)
        if country:
            data["destination"] = "Canada" if country[0].startswith(("canad", "tcf", "tef")) else "Allemagne"
        if topic(text):
            data["projet"] = PROJECTS[topic(text)]
        if "tcf" in text.split():
            data["projet"] = "TCF"
        for name, (pattern, _, _) in TRADES.items():
            if re.search(rf"\b(?:{pattern})\b", text):
                data["métier"] = name
                data.setdefault("projet", "Emploi")
                break
        if re.search(r"\bbac technique\b", text):
            data["niveau"] = "Bac technique"
    budget = BUDGET.search(text)
    if budget:
        data["budget"] = budget[1] + " " + budget[2].upper()
    if re.search(r"\b(urgent|aujourd hui|cette semaine|demain)\b", text):
        data["délai"] = "Court"
    if re.search(r"\b(?:(?:je veux|je voudrais|j aimerais|je souhaite|pret a|prete a|comment|je peux|ou puis je) (?:acheter|reserver|payer|commander|m inscrire|regler|souscrire)|je prends|envoyez moi le lien de paiement|je confirme mon achat|je suis partant)\b", text):
        data["intention"] = "Achat"
    elif re.search(r"\b(prix|tarifs?|devis|combien)\b", text):
        data["intention"] = "Tarif"
    return data


@transaction.atomic
def remember(business, contact, text, special, save):
    if not contact or not contact.pk or contact.business_id != business.pk or contact.opted_out_at:
        return {}
    rows = SalesBrief.objects.filter(contact=contact)
    if text in CLEAR:
        if save:
            rows.delete()
        return {}
    config = AgentWorkspace.objects.select_for_update().filter(business=business, memory=True).first()
    if not config or not whatsapp_entitlements(business)["can_use_crm"]:
        return {}
    brief = rows.filter(updated_at__gte=timezone.now()-TTL).first()
    previous = brief.signals if brief else {}
    new = extract(text, special)
    if new and save:
        if new.get("destination") and previous.get("destination") not in (None, new["destination"]):
            previous = {k: v for k, v in previous.items() if k in ("métier", "niveau")}
        signals = {**previous, **new}
        hot = signals.get("intention") == "Achat" or (
            signals.get("intention") == "Tarif" and bool(signals.keys() & {"budget", "délai"}))
        rows.update_or_create(contact=contact, defaults={"signals": signals, "priority": hot})
    return previous


def role_reply(roles, text, special, previous):
    if "welcome" in roles and text in GREETINGS:
        if special and previous.get("destination"):
            return f"Bonjour ! Souhaitez-vous reprendre votre projet {previous['destination']} ? Écrivez CV, emploi ou études, ou indiquez un autre pays."
        if not special:
            return "Bonjour ! Vous cherchez une offre, un rendez-vous ou de l’aide avec un achat ?"
    if "support" in roles and text in {"sav", "service apres vente", "service client"}:
        return "Quel problème rencontrez-vous ? Décrivez-le sans données bancaires. Écrivez « conseiller » pour joindre l’équipe."
    if "agenda" in roles and text in {"vos disponibilites", "prendre un creneau", "un creneau"}:
        return "Pour quelle prestation et quel jour souhaitez-vous un rendez-vous ? Le créneau reste à confirmer."
    if "sales" in roles and special and re.search(r"\b(tarif[s]?|prix|abonnement|combien|premium)\b", text):
        if "tcf" in text.split() or (previous.get("projet") == "TCF" and not COUNTRY.search(text)):
            return (f"Essayez la séance TCF du jour\n{tool_link('daily')}\n\n"
                    f"Pour poursuivre, consultez les formules et leurs tarifs avant de choisir.\n{_web('billing:pricing')}")
    if "sales" in roles and text in {"je veux acheter", "quel est le prix", "je veux un devis"}:
        return "Quelle offre vous intéresse et quel budget prévoyez-vous ? Je pourrai vous orienter."
    if "coach" in roles and special and text in {"exercice", "un exercice", "je veux pratiquer", "je veux reviser"}:
        if previous.get("projet") == "TCF":
            return "Voici votre exercice TCF du jour.\n" + tool_link("daily")
        return "Quel examen préparez-vous ? TCF, TEF, IELTS ou allemand ?"
    if "sales" in roles and special and text in {"mon projet", "quelle est la suite", "et ensuite"}:
        country = previous.get("destination")
        if country:
            suffix = "ca" if country == "Canada" else "de"
            return (f"Votre projet {country} · {previous.get('métier', 'emploi')}\n"
                    f"Offres · {tool_link('job_'+suffix)}\nCV · {tool_link('cv_'+suffix)}\n"
                    f"Langue · {tool_link('daily' if suffix == 'ca' else 'german')}")
