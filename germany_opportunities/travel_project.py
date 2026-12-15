from dataclasses import dataclass
from urllib.parse import urlencode

from django import forms
from django.http import HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from business.locations import MarketCountryField

from .models import GermanyTravelPlan


CONSULAR_PORTAL = "https://digital.diplo.de/Visa"
CAMEROON_VISAS = "https://jaunde.diplo.de/cm-fr/service/1522906-1522906"
CAMEROON_STUDY = "https://jaunde.diplo.de/cm-de/service/2770266-2770266"
VISA_GUIDE = "https://www.make-it-in-germany.com/en/visa-recognition/visa-types"
RECOGNITION = "https://www.anerkennung-in-deutschland.de/en/interest/finder/profession"
SESSION_KEY = "germany_travel_projects"


@dataclass(frozen=True)
class Link:
    label: str
    target: str

    @property
    def external(self):
        return self.target.startswith("https://")

    @property
    def url(self):
        return self.target if self.external else reverse(self.target)


@dataclass(frozen=True)
class Step:
    key: str
    title: str
    detail: str
    links: tuple[Link, ...] = ()


@dataclass(frozen=True)
class Journey:
    label: str
    description: str
    steps: tuple[Step, ...]


LANGUAGE_TEST = Link("Évaluer mon allemand", "germanprep:placement_test")
LANGUAGE_EXAMS = Link("Choisir un examen d’allemand", "germanprep:exam_hub")
CV = Link("Créer mon CV allemand", "lebenslauf:dashboard")
OFFERS = Link("Voir les offres d’Ausbildung", "germany_opportunities:catalogue")
DAAD = Link("Vérifier l’admission auprès du DAAD", "https://www.daad.de/en/studying-in-germany/requirements/overview/")
RECOGNITION_LINK = Link("Chercher l’autorité de reconnaissance", RECOGNITION)
PORTAL_LINK = Link("Ouvrir le portail consulaire allemand", CONSULAR_PORTAL)
NAVIGATOR = Link("Vérifier mon type de visa", "https://www.auswaertiges-amt.de/en/visa-service/visa-navigator-2489244")
MISSIONS = Link("Trouver mon ambassade ou consulat", "https://www.auswaertiges-amt.de/en/about-us/auslandsvertretungen/deutsche-auslandsvertretungen")
JOBS = Link("Chercher auprès de l’agence fédérale pour l’emploi", "https://www.arbeitsagentur.de/jobsuche/")

JOURNEYS = {
    "ausbildung": Journey("Ausbildung", "Cherchez une place de formation, préparez votre dossier et vérifiez la procédure qui correspond à votre contrat.", (
        Step("offers", "Trouver des places de formation", "Choisissez votre métier et votre région. Vérifiez les dates de début et la date limite de chaque offre.", (OFFERS,)),
        Step("language", "Vérifier l’allemand demandé", "Lisez le niveau et les certificats demandés par l’employeur, l’école et la mission. Le test de niveau DeutschSpace vous aide à choisir une préparation.", (LANGUAGE_TEST, LANGUAGE_EXAMS)),
        Step("application", "Préparer mon CV et mon entretien", "Adaptez votre CV à une offre et entraînez-vous à expliquer votre projet en allemand.", (CV, Link("Simuler un entretien", "germany_opportunities:interview_simulator_hub"))),
        Step("placement", "Vérifier le contrat ou la place confirmée", "Vérifiez le nom de l’employeur ou de l’école, la date de début et la preuve de financement demandée pour votre cas.", (Link("Consulter les voies liées à la formation", "https://www.make-it-in-germany.com/en/visa-recognition/visa-types/training"),)),
    )),
    "etudes": Journey("Études", "Comparez les formations, puis vérifiez la langue d’enseignement et la procédure d’admission auprès de l’établissement.", (
        Step("university", "Choisir un programme", "Identifiez la formation, sa langue d’enseignement et la date limite. Vérifiez si la candidature passe par l’établissement ou par un service indiqué par lui.", (DAAD, Link("Comprendre les candidatures universitaires", "https://www.daad.de/en/studying-in-germany/requirements/application-process/"))),
        Step("language", "Choisir un certificat accepté", "Demandez à l’établissement quels certificats il accepte pour votre programme et quel résultat il exige, y compris pour un programme en anglais.", (LANGUAGE_EXAMS,)),
        Step("admission", "Préparer mes preuves d’admission et de financement", "Vérifiez quelles lettres, traductions et preuves financières la formation et la mission demandent pour votre situation.", (DAAD, PORTAL_LINK)),
    )),
    "emploi": Journey("Emploi", "Identifiez des postes adaptés à votre profil et vérifiez la voie de travail correspondant à la qualification et au contrat.", (
        Step("job", "Trouver un poste adapté", "Préparez un CV allemand et vérifiez l’intitulé, le lieu, l’employeur et le type de contrat avant de candidater.", (CV, JOBS)),
        Step("qualification", "Vérifier la reconnaissance du diplôme", "Cherchez si votre métier est réglementé et quelle autorité examinez votre qualification. Les démarches varient selon le métier et la voie choisie.", (RECOGNITION_LINK,)),
        Step("contract", "Comparer les voies avec mon offre", "Comparez les conditions selon le poste et la qualification, par exemple celles du visa de travail qualifié ou de la carte bleue européenne.", (Link("Comparer les visas de travail", VISA_GUIDE),)),
    )),
    "chancenkarte": Journey("Chancenkarte", "Examinez la voie de recherche d’emploi correspondant à votre qualification et vérifiez les justificatifs demandés.", (
        Step("qualification", "Identifier la voie à vérifier", "Comparez la voie avec qualification reconnue et la voie à points sur le site fédéral. Vérifiez les pièces correspondant à votre situation.", (Link("Vérifier les conditions de la Chancenkarte", "https://www.make-it-in-germany.com/en/visa-recognition/opportunity-card/job-search"), RECOGNITION_LINK)),
        Step("budget", "Vérifier les ressources et les preuves de langue", "Relevez les justificatifs qui s’appliquent à votre voie, puis vérifiez les montants et la liste des certificats auprès des sources officielles avant de prendre un engagement.", (LANGUAGE_EXAMS, PORTAL_LINK)),
        Step("search", "Préparer ma recherche d’emploi", "Établissez une liste d’employeurs et de villes, adaptez votre CV et vérifiez le budget de recherche.", (CV, JOBS)),
    )),
    "famille": Journey("Rejoindre ma famille", "Demandez à la mission compétente quelle procédure correspond à votre lien familial et à la situation de la personne que vous rejoignez.", (
        Step("family", "Identifier la procédure familiale", "Vérifiez la catégorie selon le lien familial et la nationalité ou le titre de séjour de la personne en Allemagne.", (Link("Consulter le guide fédéral sur le regroupement familial", "https://www.make-it-in-germany.com/en/visa-recognition/family-reunification"),)),
        Step("documents", "Vérifier les pièces propres à mon cas", "Demandez quels actes, justificatifs ou traductions sont requis et si une preuve de langue s’applique.", (PORTAL_LINK,)),
    )),
    "visite": Journey("Visite ou tourisme", "Vérifiez les conditions du court séjour selon votre nationalité, la durée et le motif de votre visite.", (
        Step("short-stay", "Vérifier si j’ai besoin d’un visa", "Choisissez le motif réel du déplacement dans le Visa Navigator. Une visite temporaire et un projet d’emploi suivent des démarches différentes.", (NAVIGATOR,)),
        Step("itinerary", "Préparer mon itinéraire et mes justificatifs", "Consultez la liste de la mission pour vérifier les preuves d’hébergement, de financement ou d’assurance à fournir si elles sont demandées."),
    )),
}


def journey_steps(goal, residence):
    links = [MISSIONS, NAVIGATOR, PORTAL_LINK] if goal != "visite" else [MISSIONS, NAVIGATOR]
    if residence == "CM":
        links.insert(0, Link("Service des visas de l’ambassade à Yaoundé", CAMEROON_VISAS))
        if goal in {"ausbildung", "etudes"}:
            links.insert(1, Link("Listes de pièces à Yaoundé pour formation et études", CAMEROON_STUDY))
    return (*JOURNEYS[goal].steps, Step(
        "mission", "Vérifier où déposer ma demandez",
        "Vérifiez votre catégorie de visa et la mission compétente selon votre lieu de résidence, "
        "puis utilisez le canal de dépôt et la liste de pièces indiqués par cette mission.",
        tuple(links),
    ))


class ResidenceForm(forms.Form):
    residence = MarketCountryField(required=False, label="Pays de résidence")

    def __init__(self, *args, residence="", **kwargs):
        super().__init__(*args, initial={"residence": residence}, **kwargs)
        self.fields["residence"] = MarketCountryField(
            current=residence, required=False, label="Pays de résidence",
        )


def _steps_for(goal):
    return [step.key for step in journey_steps(goal, "")]


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def travel_project(request):
    saved = request.session.get(SESSION_KEY, {})
    projects = GermanyTravelPlan.objects.filter(user=request.user) if request.user.is_authenticated else None
    goal = request.POST.get("objectif") if request.method == "POST" else request.GET.get("objectif")
    if request.method == "POST" and goal not in JOURNEYS:
        return HttpResponseBadRequest("Choisissez un parcours avant de l’enregistrer.")
    if not goal and projects is not None:
        goal = projects.order_by("-updated_at", "-pk").values_list("goal", flat=True).first()
    if not goal and saved:
        goal = next(reversed(saved))
    if goal not in JOURNEYS:
        goal = "ausbildung"

    plan = projects.filter(goal=goal).first() if projects is not None else None
    progress = {"residence": plan.residence, "completed": plan.completed_steps} if plan else saved.get(goal, {})
    residence = progress.get("residence", "")
    form = ResidenceForm(request.POST if request.method == "POST" else None, residence=residence)
    if request.method == "POST":
        allowed_steps = _steps_for(goal)
        submitted = set(request.POST.getlist("etapes"))
        completed = [key for key in allowed_steps if key in submitted]
        if form.is_valid():
            residence = form.cleaned_data["residence"]
            if projects is not None:
                projects.update_or_create(user=request.user, goal=goal, defaults={
                    "residence": residence, "completed_steps": completed,
                })
            else:
                saved.pop(goal, None)
                saved[goal] = {"residence": residence, "completed": completed}
                request.session[SESSION_KEY] = saved
            return redirect(reverse("allemagne_travel_project") + "?" + urlencode({"objectif": goal, "enregistre": 1}))
    steps = journey_steps(goal, residence)
    selected = completed if request.method == "POST" else progress.get("completed", ())
    done = set(selected) & {step.key for step in steps}
    return render(request, "germany_opportunities/travel_project.html", {
        "journeys": JOURNEYS,
        "goal": goal,
        "journey": JOURNEYS[goal],
        "steps": steps,
        "completed": done,
        "next_step": next((step for step in steps if step.key not in done), None),
        "total_steps": len(steps),
        "residence_form": form,
        "saved": request.method == "GET" and request.GET.get("enregistre") == "1" and bool(plan or goal in saved),
        "on_account": plan is not None,
    })
