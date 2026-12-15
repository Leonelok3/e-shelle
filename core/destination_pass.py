"""Suggested next steps for the two destination passes. Only known routes are linked."""
from django.urls import reverse


GOALS = {
    "prep": {
        "tcf": ("TCF Canada", "Préparez votre prochain TCF.", "Passez un examen blanc, repérez les compétences à retravailler et planifiez vos séances avec Objectif Jour J.", "preparation_tests:exam_format_hub", ("tcf",), "Ouvrir les examens blancs TCF"),
        "tef": ("TEF Canada", "Entraînez-vous au format du TEF.", "Commencez par une épreuve, relisez vos corrections et ciblez vos prochaines séances sur vos difficultés.", "preparation_tests:tef_hub", (), "Ouvrir ma préparation TEF"),
        "emploi": ("Emploi", "Préparez votre prochaine candidature.", "Partez d’une annonce, adaptez votre CV et votre lettre au poste, puis entraînez-vous à répondre en entretien.", "jobs:canada_jobs", (), "Choisir une offre d’emploi"),
    },
    "allemand": {
        "examen": ("Examen", "Passez du cours à l’examen blanc.", "Choisissez votre niveau, entraînez-vous au format de votre examen et reprenez les points difficiles avec le coach IA.", "germanprep:exam_hub", (), "Choisir mon examen"),
        "ausbildung": ("Ausbildung", "Préparez votre dossier en allemand.", "Sélectionnez une formation, adaptez votre Lebenslauf à l’annonce et préparez vos réponses pour l’entretien.", "germany_opportunities:catalogue", (), "Retrouver les offres Ausbildung"),
        "entretien": ("Entretien", "Répétez votre entretien en allemand.", "Travaillez votre présentation et vos réponses aux questions du recruteur dans le simulateur d’entretien.", "germany_opportunities:interview_simulator_hub", (), "Simuler mon entretien"),
    },
}


def remember_goal(request, offer):
    key = "pass_goal_" + offer.app_key
    goal = request.POST.get("objectif")
    if goal in GOALS[offer.app_key]:
        request.session[key] = {"objectif": goal, "offre": _offer_id(request.POST)}
    else:
        request.session.pop(key, None)


def _offer_id(params):
    value = params.get("offre") or ""
    return value if len(value) <= 18 and value.isascii() and value.isdecimal() else ""


def pass_context(request, offer):
    goals = GOALS[offer.app_key]
    params = request.GET if "objectif" in request.GET else request.session.get("pass_goal_" + offer.app_key, {})
    goal = params.get("objectif")
    page = reverse(offer.pricing_route)
    context = {"goal_choices": [(key, row[0]) for key, row in goals.items()], "pricing_url": page}
    if goal not in goals:
        return context
    _, title, detail, route, args, action = goals[goal]
    url = reverse(route, args=args)
    query = {"objectif": goal}
    if goal == "ausbildung" and _offer_id(params):
        from germany_opportunities.availability import available_offers

        item = available_offers().filter(pk=_offer_id(params)).first()
        if item:
            query["offre"] = str(item.pk)
            context["selected_offer"] = item
            url = reverse("germany_opportunities:offer_detail", args=[item.pk])
            action = "Revenir à mon offre"
    return {**context, "goal": goal, "goal_title": title, "goal_detail": detail,
            "resume_url": url, "resume_label": action, "pricing_url": reverse(offer.pricing_route, query=query)}
