"""Owner-approved answers and public study tools. No outbound calls or credit usage."""
import re
from datetime import timedelta
from difflib import SequenceMatcher
from urllib.parse import urlencode

from django.utils import timezone

from .customer_support import CALLBACK, HUMAN as ADVISER
from .immigration_agent import HUMAN, PERSONAL_DATA, _command, is_immigration_inbox, public_directory_reply
from .immigration_opportunities import Search, TRADES, _web, opportunity_reply
from .models import AgentTraining, BusinessWhatsAppMessage

TOOLS = {
    "tcf": ("Préparer le TCF Canada", "preparation_tests:tcf_hub"),
    "daily": ("Séance TCF du jour", "preparation_tests:tcf_daily"),
    "tef": ("Préparer le TEF", "preparation_tests:tef_hub"),
    "ielts": ("Préparer l’IELTS", "englishprep:exam_list"),
    "german": ("Préparer un examen d’allemand", "germanprep:exam_hub"),
    "cv_ca": ("Adapter mon CV au Canada", "canada_resume:dashboard"),
    "cv_de": ("Créer mon Lebenslauf", "lebenslauf:dashboard"),
    "job_ca": ("Emplois au Canada", "jobs:canada_jobs"),
    "job_de": ("Emplois en Allemagne", "https://www.arbeitsagentur.de/jobsuche/"),
    "training": ("Trouver une Ausbildung", "germany_opportunities:catalogue"),
    "news_ca": ("Actualités Canada", "jobs:canada_news"),
    "news_de": ("Actualités de Make it in Germany", "https://www.make-it-in-germany.com/en/advice-support/news"),
    "study_ca": ("Étudier au Canada", "canada_resume:program_study"),
    "study_de": ("Projet Allemagne", "allemagne_travel_project"),
    "interview_ca": ("Simulation d’entretien au Canada", "canada_resume:interview_simulation"),
    "interview_de": ("Simulation d’entretien en allemand", "germany_opportunities:interview_simulator_hub"),
}
GREETINGS = {"bonjour", "salut", "bonsoir", "hello", "allo", "hi"}
COUNTRY = re.compile(r"\b(canada|canadien\w*|allemagne|germany|deutschland|allemand\w*|lebenslauf|ausbildung|tcf|tef)\b")
PROTECTED = re.compile(r"\b(stop|desinscription|desabonner|humain|conseiller|rappel|remboursement|paiement|annuler|commande|rdv|rendez vous)\b")
MENU = ("Que souhaitez-vous faire ?\n1 · Préparer le TCF Canada\n2 · Trouver un emploi\n"
        "3 · Adapter mon CV\n4 · Lire les actualités\n5 · Apprendre l’allemand\n"
        "6 · Trouver une Ausbildung\n\nRépondez avec un numéro ou écrivez votre question.")


def guidance(business):
    return AgentTraining.objects.filter(business=business).values_list("instructions", flat=True).first() or ""


def normalize(text):
    return " ".join(re.findall(r"\w+", _command(text)))


# Keep product names, dates, numbers and negation. Never guess between competing answers.
CONCEPTS = (
    ("prix", r"combien(?: ca)?(?: coute| coutez| coutent| vaut| faut il payer| dois je payer)?|c est combien|a combien|tarifs?|prix|couts?|coute|montants?|frais|budget"),
    ("fermeture", r"fermetures?|ferme[rz]?"),
    ("horaire", r"a quelle heure|quand|horaires?|ouvertures?|ouvr(?:ez|e|ir)|ouverts?"),
    ("adresse", r"ou se trouve|ou etes vous|ou puis je vous trouver|localisation|situee?s?|adresses?|emplacement"),
    ("livraison", r"livraisons?|livre[rz]?|expedition|envoi"),
    ("inscription", r"m inscrire|s inscrire|inscriptions?|enregistrement"),
    ("formation", r"formations?|cours|apprentissage"),
    ("documents", r"pieces(?: a fournir| justificatives)?|documents?|papiers"),
    ("preparer", r"preparer|preparation|reviser|revisions?|entrainement|entrainer"),
    ("travail", r"travail|travailler|emplois?|jobs?|boulot"),
    ("disponible", r"dispo|disponibles?|disponibilites?|en stock"),
)
FILLERS = set(("bonjour salut svp merci bonsoir stp je j vous nous voudrais souhaite aimerais savoir connaitre "
               "pourriez pouvez pourrais veux cherche dites dire donner renseigner moi me m mon ma votre vos "
               "les des le la l une un de du d a au aux en pour sur quel quels quelle quelles est sont c ce "
               "que qu il si y t ca coute fait faites comment puis obtenir s plait bien renseigner").split())


def concepts(text):
    for token, pattern in CONCEPTS:
        text = re.sub(rf"\b(?:{pattern})\b", token, text)
    return frozenset(text.split()) - FILLERS


def match_answer(business, text, draft=None):
    if not text or len(text) > 240:
        return None
    rows = business.agent_answers.filter(published=True)
    if draft:
        rows = [draft, *rows.exclude(pk=draft.pk)]
    target = concepts(text)
    guarded = re.compile(r"\d+|\b(?:pas|sans|non|jamais|tcf|tef|a|b|c)\b")
    candidates = {}
    for row in rows:
        for line in row.questions.splitlines():
            key = normalize(line)
            if key == text:
                return row
            tokens = concepts(key)
            if target and target == tokens and any(token in target for token, _ in CONCEPTS):
                candidates[row.pk] = row
                continue
            if len(text) < 14 or abs(len(key) - len(text)) > 2:
                continue
            if guarded.findall(text) != guarded.findall(key):
                continue
            if SequenceMatcher(None, text, key, autojunk=False).ratio() >= 0.94:
                candidates[row.pk] = row
    return next(iter(candidates.values())) if len(candidates) == 1 else None


def tool_link(key):
    route = TOOLS[key][1]
    return route if route.startswith("https://") else _web(route)


def topic(text):
    for kind, pattern in (
        ("cv", r"cv|curriculum vitae|lebenslauf"),
        ("interview", r"entretiens?|interview"),
        ("news", r"actus?|actualites?|nouvelles|news|tirages?|dernieres infos"),
        ("training", r"ausbildung|alternance"),
        ("job", r"emplois?|job[s]?|travail|travailler|boulot|postes?"),
        ("study", r"etudes?|etudier"),
    ):
        if re.search(r"\b(?:" + pattern + r")\b", text):
            return kind
    return ""


def immigration_tools(text, history):
    previous = history[0] if history else ""
    if text in {"menu", "aide", "services"}:
        return MENU
    choices = {"1": "tcf", "2": "emploi", "3": "cv", "4": "actualites", "5": "allemand", "6": "ausbildung"}
    menu_commands = GREETINGS | {"menu", "aide", "services"}
    if previous in menu_commands:
        text = choices.get(text, text)
    if len(history) >= 2 and history[1] in menu_commands:
        previous = choices.get(previous, previous)
    if len(history) >= 3 and history[2] in menu_commands and history[1] in choices and COUNTRY.fullmatch(previous):
        previous = choices[history[1]] + " " + previous
    if text in {"merci", "merci beaucoup", "ok merci", "d accord merci"}:
        return "Avec plaisir ! Écrivez MENU pour retrouver les outils Canada et Allemagne."
    if text in {"ok", "d accord", "oui", "non"} and "tcf" not in previous:
        return MENU
    daily = re.search(r"\b(du jour|aujourd hui|seance gratuite|lecon[s]?|exercice[s]?)\b", text)
    if re.search(r"\bt\s*c\s*f\b", text) or (daily and re.search(r"\btcf\b", previous)):
        if daily:
            return f"Voici votre séance TCF Canada du jour. Faites l’exercice puis consultez la correction.\n{tool_link('daily')}"
        return (f"Pour préparer le TCF Canada, commencez par la séance du jour.\n{tool_link('daily')}\n\n"
                f"Retrouvez toutes les épreuves ici\n{tool_link('tcf')}\n\nEst-ce votre première tentative ?")
    if re.search(r"\btcf\b", previous) and text in {"oui", "non", "premiere fois", "c est ma premiere fois"}:
        return f"Commencez par un exercice court et repérez les questions à retravailler.\n{tool_link('daily')}"
    for test in ("tef", "ielts"):
        if re.search(rf"\b{test}\b", text):
            return f"{TOOLS[test][0]}\n{tool_link(test)}"
    kind = topic(text)
    if not kind and re.search(r"\b(allemand|goethe|telc|osd|testdaf)\b", text):
        return f"Choisissez votre niveau et votre examen d’allemand.\n{tool_link('german')}"
    destination = COUNTRY.search(text)
    if not kind and destination and re.fullmatch(r"(et |pour |plutot )?(au |en |le |l )?(canada|allemagne|germany|deutschland)", text):
        kind = topic(previous)
    trade = next((name for name, (pattern, _, _) in TRADES.items() if re.search(rf"\b(?:{pattern})\b", text)), "")
    if not kind and trade:
        prior_kind = topic(previous)
        if not prior_kind and len(history) > 1 and COUNTRY.fullmatch(previous):
            prior_kind = topic(history[1])
        if prior_kind in {"job", "training"}:
            kind = prior_kind
    if not kind:
        return None
    if not destination:
        destination = next((COUNTRY.search(line) for line in history if COUNTRY.search(line)), None)
    if kind == "training":
        route = "germany_opportunities:catalogue"
        return "Explorez les formations en alternance en Allemagne par métier et par région.\n" + _web(route, q=TRADES[trade][2][0] if trade else "")
    if not destination:
        return "Pour quel pays souhaitez-vous cette information, le Canada ou l’Allemagne ?"
    country = "ca" if destination[0].startswith(("canad", "tcf", "tef")) else "de"
    key = f"{kind}_{country}"
    link = tool_link(key)
    if kind == "news" and country == "ca":
        return opportunity_reply(Search("news", ("ca",), days=30))
    if kind == "job":
        if not trade:
            trade = next((name for name, (pattern, _, _) in TRADES.items() if re.search(rf"\b(?:{pattern})\b", previous)), "")
        if trade:
            if country == "ca":
                return opportunity_reply(Search("jobs", ("ca",), trade))
            link += "?" + urlencode({"angebotsart": 1, "was": TRADES[trade][2][0]})
        return f"{TOOLS[key][0]}\n{link}\n\n" + ("Vérifiez les critères de chaque annonce avant de postuler." if trade else "Quel métier recherchez-vous ?")
    if kind == "cv":
        return f"{TOOLS[key][0]}\n{link}\n\nPréparez l’offre visée et adaptez vos expériences au poste. Gardez vos documents personnels hors du chat."
    return f"{TOOLS[key][0]}\n{link}"


# Only use the owner's explicitly enabled catalogue, never infer availability.
SECTOR_CATALOG = {
    "resto": (r"plats?|menu|carte|repas", "Notre carte", "Quel plat vous intéresse ?"),
    "formation": (r"formations?|cours|programmes?", "Nos formations", "Quel est votre objectif ?"),
    "edu": (r"formations?|cours|programmes?", "Nos cours", "Quel niveau recherchez-vous ?"),
    "salons": (r"prestations?|coiffures?|tresses|soins", "Nos prestations", "Quelle prestation souhaitez-vous ?"),
    "hebergement": (r"chambres?|nuitees?|hebergements?", "Nos hébergements", "Pour quelles dates et combien de personnes ?"),
    "pressing": (r"lavage|repassage|nettoyage|prestations?", "Nos prestations", "Quel type de vêtement souhaitez-vous confier ?"),
    "transport": (r"trajets?|billets?|destinations?", "Nos trajets", "Pour quelle date souhaitez-vous voyager ?"),
    "boutique": (r"articles?|produits?|catalogue", "Notre sélection", "Quel article recherchez-vous ?"),
    "agro": (r"recoltes?|produits?|catalogue", "Nos produits", "Quelle quantité recherchez-vous ?"),
    "auto": (r"vehicules?|voitures?|modeles?", "Nos véhicules", "Quel modèle vous intéresse ?"),
    "jobs": (r"postes?|emplois?|offres?", "Nos offres", "Quel métier recherchez-vous ?"),
    "services": (r"services?|prestations?", "Nos services", "De quelle prestation avez-vous besoin ?"),
}


def sector_reply(business, connection, text):
    from .activation import selected_catalog
    from .models import BusinessWhatsAppActivation

    category = {"market": "boutique", "quincaillerie": "boutique"}.get(business.module, business.module)
    spec = SECTOR_CATALOG.get(category)
    if not connection or not spec or not re.search(rf"\b(?:{spec[0]})\b", text):
        return None
    if not re.search(r"\b(?:quels?|quelles?|montrez|voir|proposez|catalogue|menu|combien|tarifs?|prix|avez)\b", text):
        return None
    if re.search(r"\b(?:urgent|reclamation|reservation|reserver|confirmer|allergie|sans|pas|annulation)\b", text):
        return None
    if not BusinessWhatsAppActivation.objects.filter(connection=connection, answer_catalog=True).exists():
        return None
    items = selected_catalog(connection)
    lines = [f"• {item.title[:130]} · {item.price_label[:80] or 'tarif à confirmer'}" for item in items[:6]]
    if lines:
        return spec[1] + "\n" + "\n".join(lines) + "\n\n" + spec[2]
    return None


def trained_reply(business, connection, body, *, contact=None, message_id=None, history=None, draft=None, job=None):
    text = normalize(body)
    if not text or PROTECTED.search(text) or any(p.search(_command(body)) for p in (HUMAN, CALLBACK, ADVISER)):
        return None
    special = connection and is_immigration_inbox(connection) and business.module == business.Module.SERVICES
    from .sales_memory import BUDGET, CLEAR, extract, remember, role_reply
    if PERSONAL_DATA.search(body) and (not BUDGET.search(text) or PERSONAL_DATA.search(BUDGET.sub("", text))):
        return "Pour votre confidentialité, reformulez sans identifiant ni coordonnées personnelles." if special else None
    from .models import AgentWorkspace
    previous = remember(business, contact, text, special, job is not None)
    if text in CLEAR:
        return "Fiche de projet effacée. L’historique WhatsApp reste séparé." if job else "Simulation · aucune donnée effacée."
    row = match_answer(business, text, draft)
    if row:
        if job is not None:
            job.resolution = "learned"
        return row.answer + ("\n" + row.link if row.link else "")
    if special:
        from .immigration_catalog import storefront
        offer = storefront(connection, text, job)
        if offer:
            return offer
    if text in GREETINGS:
        welcome = AgentTraining.objects.filter(business=business).values_list("greeting", flat=True).first()
        if welcome:
            return welcome
    roles = AgentWorkspace.objects.filter(business=business).values_list("roles", flat=True).first()
    if roles and history and contact is None:
        for line in reversed(history):
            if normalize(line) in CLEAR:
                previous.clear()
            elif not PERSONAL_DATA.search(line):
                previous.update(extract(normalize(line), special))
    if roles:
        if "sales" in roles and not special:
            from .commercial import recommend
            suggestion = recommend(business, connection, text)
            if suggestion:
                return suggestion
        response = role_reply(roles, text, special, previous)
        if response:
            return response
    if not special:
        return sector_reply(business, connection, text)
    if text in GREETINGS:
        hint = ""
        if storefront(connection, "catalogue"):
            hint = "\n\nPour découvrir nos prestations et demander un devis, écrivez CATALOGUE."
        return "Bienvenue chez Immigration 97 ! 🇨🇦 🇩🇪\n\n" + MENU + hint
    if history is None:
        history = contact.messages.filter(
            pk__lt=message_id, direction=BusinessWhatsAppMessage.Direction.INBOUND,
            created_at__gte=timezone.now() - timedelta(hours=24), is_activation_test=False, message_type__in=["text", "audio"],
        ).order_by("-pk").values_list("body", flat=True)[:5]
    recent = []
    for line in history:
        line = normalize(line)
        if line in CLEAR:
            break
        if line in GREETINGS | {"menu", "aide", "services", "stop"}:
            recent.append(line)
            break
        recent.append(line)
    if previous.get("destination") and not any(COUNTRY.search(line) for line in recent):
        recent.append(normalize(previous["destination"]))
    answer = immigration_tools(text, recent)
    if answer:
        return answer
    if contact is None:
        from .models import BusinessWhatsAppContact
        contact = BusinessWhatsAppContact(business=business)
    return public_directory_reply(connection, contact, body, message_id)
