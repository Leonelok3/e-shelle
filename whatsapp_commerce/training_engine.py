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


def match_answer(business, text, draft=None):
    # Only allow typo tolerance within similar, sufficiently long questions.
    best = 0
    chosen = None
    rows = business.agent_answers.filter(published=True)
    if draft:
        rows = [draft, *rows.exclude(pk=draft.pk)]
    for row in rows:
        for line in row.questions.splitlines():
            key = normalize(line)
            if key == text:
                return row
            if len(text) < 14 or len(text) > 240 or abs(len(key) - len(text)) > 2:
                continue
            if re.findall(r"\d+|\b(?:pas|sans|non|jamais)\b", text) != re.findall(r"\d+|\b(?:pas|sans|non|jamais)\b", key):
                continue
            score = SequenceMatcher(None, text, key, autojunk=False).ratio()
            if score >= 0.94 and score > best:
                best, chosen = score, row
    return chosen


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


def trained_reply(business, connection, body, *, contact=None, message_id=None, history=None, draft=None):
    text = normalize(body)
    if not text or PROTECTED.search(text) or any(p.search(_command(body)) for p in (HUMAN, CALLBACK, ADVISER)):
        return None
    special = connection and is_immigration_inbox(connection) and business.module == business.Module.SERVICES
    if PERSONAL_DATA.search(body):
        return "Pour votre confidentialité, reformulez sans identifiant ni coordonnées personnelles." if special else None
    row = match_answer(business, text, draft)
    if row:
        return row.answer + ("\n" + row.link if row.link else "")
    if text in GREETINGS:
        welcome = AgentTraining.objects.filter(business=business).values_list("greeting", flat=True).first()
        if welcome:
            return welcome
    if not special:
        return None
    if text in GREETINGS:
        return "Bienvenue chez Immigration 97 ! 🇨🇦 🇩🇪\n\n" + MENU
    if history is None:
        history = contact.messages.filter(
            pk__lt=message_id, direction=BusinessWhatsAppMessage.Direction.INBOUND,
            created_at__gte=timezone.now() - timedelta(hours=24), is_activation_test=False, message_type="text",
        ).order_by("-pk").values_list("body", flat=True)[:5]
    recent = []
    for line in history:
        line = normalize(line)
        if line in GREETINGS | {"menu", "aide", "services", "stop"}:
            recent.append(line)
            break
        recent.append(line)
    answer = immigration_tools(text, recent)
    if answer:
        return answer
    if contact is None:
        from .models import BusinessWhatsAppContact
        contact = BusinessWhatsAppContact(business=business)
    return public_directory_reply(connection, contact, body, message_id)
