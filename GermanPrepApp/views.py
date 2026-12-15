from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.db.models import Avg, Exists, Max, OuterRef, Q
import json, os, tempfile, logging
_log = logging.getLogger(__name__)
from django.conf import settings
from openai import OpenAI, OpenAIError

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.contrib import messages
from django.urls import reverse
from django.utils.html import format_html

from .models import (
    GERMAN_LEVEL_CHOICES,
    GermanExam,
    GermanLesson,
    GermanLessonProgress,
    GermanExercise,
    GermanResource,
    GermanPlacementQuestion,
    GermanTestSession,
    GermanUserAnswer,
    GermanUserProfile,
    GermanEOSubmission,
    GermanEESubmission,
)
from .osd_mock import MOCKS
from .onset_practice import TEXTS as ONSET_LEVELS

# =============================
# CLIENT OPENAI - COACH IA ALLEMAND
# =============================
OPENAI_API_KEY = getattr(settings, "OPENAI_API_KEY", None)
german_client = OpenAI(api_key=OPENAI_API_KEY) if OPENAI_API_KEY else None


def check_user_has_paid_edu_subscription(user) -> bool:
    """
    Vérifie si l'utilisateur possède un abonnement Premium actif (non gratuit) pour l'application 'allemand'.
    Les superutilisateurs et membres du staff sont automatiquement autorisés.
    """
    if not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff:
        return True
    
    from accounts.models import AppSubscription
    sub = AppSubscription.get_active_for_user(user, "allemand")
    if sub and sub.is_active and not sub.plan.is_free:
        return True
    return False


def _get_or_create_profile(user) -> GermanUserProfile:
    profile, _ = GermanUserProfile.objects.get_or_create(user=user)
    return profile


def _level_from_score(score: float) -> str:
    """
    Convertit le score du test de niveau en recommandation A1–C2.
    """
    if score < 25:
        return "A1"
    if score < 40:
        return "A2"
    if score < 60:
        return "B1"
    if score < 75:
        return "B2"
    if score < 90:
        return "C1"
    return "C2"


# =========================
#  HOME / HUB ALLEMAND
# =========================

def _active_exams():
    return GermanExam.objects.filter(is_active=True).annotate(
        has_practice_questions=Exists(GermanExercise.objects.filter(lesson__exam_id=OuterRef("pk"))),
    )


def _exams_at_level(exams, level):
    return exams.filter(Q(level=level) | Q(level_floor__gt="", level_floor__lte=level, level__gte=level))


def home(request):
    exams = (
        _active_exams()
        .filter(audience="general", level_floor="")
        .order_by("level", "exam_type", "title")
    )

    levels = ["A1", "A2", "B1", "B2", "C1", "C2"]
    exams_by_level = {lvl: [] for lvl in levels}
    priority = {"GOETHE": 0, "OSD": 1, "TELC": 2}
    for exam in sorted(exams, key=lambda exam: priority.get(exam.exam_type, 3)):
        if len(exams_by_level[exam.level]) < 3:
            exams_by_level[exam.level].append(exam)

    profile = None
    last_sessions = []
    if request.user.is_authenticated:
        profile = _get_or_create_profile(request.user)
        last_sessions = (
            GermanTestSession.objects
            .filter(user=request.user)
            .select_related("exam")
            .order_by("-started_at")[:5]
        )

    context = {
        "profile": profile,
        "exams_by_level": exams_by_level,
        "last_sessions": last_sessions,
    }
    return render(request, "german/home.html", context)


# =========================
#  HUB PAR NIVEAU (A1, A2, B1...)
# =========================

LEVEL_LABELS = {
    "A1": "Débutant absolu",
    "A2": "Élémentaire",
    "B1": "Intermédiaire",
    "B2": "Intermédiaire avancé",
    "C1": "Avancé",
    "C2": "Maîtrise",
}

LEVEL_DESCRIPTIONS = {
    "A1": "Bases de la langue, se présenter, phrases très simples pour survivre au quotidien.",
    "A2": "Communication simple dans des situations courantes, petites phrases du quotidien.",
    "B1": "Niveau solide pour immigration, vie quotidienne et échanges simples au travail.",
    "B2": "Expression plus fluide, compréhension de textes plus longs, utile pour études et emploi.",
    "C1": "Très bon niveau académique et professionnel, maîtrise de textes complexes.",
    "C2": "Maîtrise quasi native, compréhension fine et expression spontanée dans tous les contextes.",
}


def level_detail(request, level_code: str):
    """
    Page 'Niveau B1' etc.
    """
    level_code = level_code.upper()
    if level_code not in LEVEL_LABELS:
        return redirect("germanprep:home")

    exams = _exams_at_level(_active_exams(), level_code).order_by("exam_type", "title")
    lessons = GermanLesson.objects.filter(exam__in=exams, exam__guided_practice=False).select_related("exam")
    resources = GermanResource.objects.filter(exam__in=exams).select_related("exam", "lesson")

    profile = None
    sessions = []
    if request.user.is_authenticated:
        profile = _get_or_create_profile(request.user)
        sessions = (
            GermanTestSession.objects
            .filter(user=request.user, exam__level=level_code, exam__level_floor="")
            .select_related("exam")
            .order_by("-started_at")[:5]
        )

    context = {
        "level_code": level_code,
        "level_label": LEVEL_LABELS[level_code],
        "level_description": LEVEL_DESCRIPTIONS[level_code],
        "profile": profile,
        "exams": exams,
        "mock_slugs": MOCKS,
        "lessons": lessons,
        "resources": resources,
        "sessions": sessions,
    }
    return render(request, "german/level_detail.html", context)


# =========================
#  TEST DE NIVEAU (PLACEMENT)
# =========================

@login_required
def placement_test(request):
    profile = _get_or_create_profile(request.user)
    questions = GermanPlacementQuestion.objects.filter(is_active=True).order_by("order", "id")

    if request.method == "POST":
        total = questions.count()
        correct = 0

        for q in questions:
            selected = request.POST.get(f"q_{q.id}")
            if not selected:
                continue
            if selected == q.correct_option:
                correct += 1

        score = (correct / total) * 100 if total > 0 else 0
        recommended_level = _level_from_score(score)

        from germany_opportunities.premium import PRICE_LABEL

        profile.placement_level = recommended_level
        profile.placement_score = score
        profile.save(update_fields=["placement_level", "placement_score"])

        context = {
            "profile": profile,
            "questions": questions,
            "has_result": True,
            "premium_price": None if check_user_has_paid_edu_subscription(request.user) else PRICE_LABEL,
            "score": round(score, 1),
            "recommended_level": recommended_level,
        }
        return render(request, "german/placement_test.html", context)

    context = {
        "profile": profile,
        "questions": questions,
        "has_result": False,
    }
    return render(request, "german/placement_test.html", context)


# =========================
#  DÉTAIL D'UN EXAMEN = ESPACE DE COURS
# =========================

def exam_detail(request, exam_slug):
    exam = get_object_or_404(_active_exams(), slug=exam_slug)

    lessons = exam.lessons.all()
    exam_resources = exam.resources.filter(lesson__isnull=True)
    past_exams = exam.past_exams.filter(is_active=True)

    import datetime
    from django.utils import timezone
    from .models import GermanExercise
    
    # Obtenir l'heure locale selon le TIME_ZONE configuré (Africa/Douala)
    local_now = timezone.localtime(timezone.now())
    
    # Si l'heure locale est avant 07:00, on utilise la date de la veille
    if local_now.hour < 7:
        target_date = local_now.date() - datetime.timedelta(days=1)
    else:
        target_date = local_now.date()
        
    day_of_year = target_date.timetuple().tm_yday
    
    lesson_of_the_day = None
    exercise_of_the_day = None
    
    if lessons.exists():
        lesson_of_the_day = lessons[day_of_year % lessons.count()]
        exercise_of_the_day = lesson_of_the_day.exercises.first()
        if not exercise_of_the_day:
            exercise_of_the_day = GermanExercise.objects.filter(lesson__exam=exam).first()

    profile = None
    last_session = None
    if request.user.is_authenticated:
        profile = _get_or_create_profile(request.user)
        last_session = (
            GermanTestSession.objects
            .filter(user=request.user, exam=exam)
            .order_by("-started_at")
            .first()
        )

    context = {
        "exam": exam,
        "has_mock": exam.slug in MOCKS,
        "lessons": lessons,
        "exam_resources": exam_resources,
        "past_exams": past_exams,
        "profile": profile,
        "last_session": last_session,
        "lesson_of_the_day": lesson_of_the_day,
        "exercise_of_the_day": exercise_of_the_day,
    }
    return render(request, "german/exam_detail.html", context)


# =========================
#  PAGE D'UNE LEÇON
# =========================

def get_lesson_prompt(lesson) -> str:
    """
    Retourne la consigne spécifique pour les exercices d'expression orale/écrite.
    """
    if lesson.practice_prompt:
        return format_html('<strong>Consigne</strong><p lang="de">{}</p>', lesson.practice_prompt)
    prompts = {
        # A1
        "Sich vorstellen und einfache Fragen stellen (A1)": (
            "<strong>Consigne :</strong> Enregistrez un message oral en allemand d'environ 30 secondes pour vous présenter. "
            "Indiquez votre nom, votre âge, votre pays d'origine, votre ville actuelle, votre profession et vos loisirs. "
            "Posez également une question simple à votre interlocuteur."
        ),
        "Sich vorstellen und einfache Informationen geben": (
            "<strong>Consigne :</strong> Rédigez un court texte en allemand (30 à 40 mots) pour vous présenter. "
            "Indiquez votre nom, votre âge, votre pays d'origine, votre ville actuelle, votre profession et vos loisirs."
        ),
        # A2
        "Gemeinsam planen: Vorschläge machen und darauf reagieren": (
            "<strong>Consigne :</strong> Enregistrez un message oral en allemand (40 à 60 secondes). Vous devez planifier une fête d'anniversaire "
            "avec un ami. Faites au moins 3 propositions concrètes (lieu, nourriture, musique) et imaginez ses réponses."
        ),
        "Eine E-Mail schreiben: Einladung und Absage": (
            "<strong>Consigne :</strong> Rédigez un e-mail formel ou amical en allemand (50 à 60 mots) pour inviter un ami "
            "ou un collègue à un événement, ou pour vous excuser de ne pas pouvoir venir à une invitation."
        ),
        # B1
        "Gemeinsam planen und Meinungen äußern (Goethe-Zertifikat B1 Sprechen)": (
            "<strong>Consigne :</strong> Enregistrez une présentation orale en allemand (1 à 2 minutes) sur un thème de votre choix. "
            "Exprimez votre opinion personnelle, présentez la situation dans votre pays d'origine, puis donnez les avantages et les inconvénients."
        ),
        "Texte strukturieren: Konnektoren für flüssiges Schreiben": (
            "<strong>Consigne :</strong> Rédigez une lettre ou un courriel formel en allemand (80 à 100 mots) pour exprimer votre mécontentement "
            "ou faire une réclamation concernant un produit ou un service défectueux. Utilisez des connecteurs logiques."
        ),
        # B2
        "Argumentation und Stellungnahme im schriftlichen Ausdruck (Goethe-Zertifikat B2)": (
            "<strong>Consigne :</strong> Rédigez une argumentation structurée en allemand (150 à 180 mots) sur un sujet de société d'actualité "
            "(par exemple : le télétravail ou l'impact des réseaux sociaux). Donnez votre avis motivé et étayez vos arguments."
        ),
        # C1
        "Überzeugend argumentieren und diskutieren auf C1-Niveau": (
            "<strong>Consigne :</strong> Enregistrez un exposé oral structuré en allemand (3 à 4 minutes) sur un sujet complexe "
            "(par exemple : l'avenir des énergies renouvelables). Présentez l'introduction, le développement de 3 arguments principaux, "
            "et une conclusion claire."
        ),
        "Argumentieren und Erörtern auf C1-Niveau: Struktur, Stil und Konnektoren": (
            "<strong>Consigne :</strong> Rédigez un texte argumentatif et structuré en allemand (200 à 250 mots) traitant d'un sujet académique "
            "ou professionnel. Analysez la problématique, présentez différents points de vue et formulez une conclusion rigoureuse."
        ),
        # C2
        "Meistern der schriftlichen Argumentation: Rhetorik und Stil auf C2-Niveau": (
            "<strong>Consigne :</strong> Rédigez un essai stylistique approfondi en allemand (300 à 350 mots) analysant un sujet philosophique "
            "ou littéraire complexe. Utilisez un registre soutenu, des figures de style appropriées et une structure irréprochable."
        )
    }
    return prompts.get(lesson.title, (
        "<strong>Consigne :</strong> Rédigez ou enregistrez une réponse structurée en allemand sur le sujet de cette leçon. "
        "Respectez le niveau attendu et essayez d'utiliser le vocabulaire et les tournures présentés dans le cours."
    ))

def lesson_detail(request, exam_slug, lesson_id):
    exam = get_object_or_404(GermanExam, slug=exam_slug, is_active=True)
    lesson = get_object_or_404(GermanLesson, id=lesson_id, exam=exam)
    next_lesson = exam.lessons.filter(
        Q(order__gt=lesson.order) | Q(order=lesson.order, pk__gt=lesson.pk),
    ).order_by("order", "pk").first()

    resources = lesson.resources.all()
    exercises = lesson.exercises.all()

    consigne = None
    if lesson.skill in ("SPRECHEN", "SCHREIBEN"):
        consigne = get_lesson_prompt(lesson)
    lesson_progress = None
    if request.user.is_authenticated and request.method == "GET":
        lesson_progress, _ = GermanLessonProgress.objects.update_or_create(
            user=request.user, lesson=lesson, defaults={"visited_at": timezone.now()},
        )

    context = {
        "exam": exam,
        "lesson": lesson,
        "onset_level": lesson.title[:2] if lesson.title[:2] in ONSET_LEVELS else "A2",
        "next_lesson": next_lesson,
        "lesson_progress": lesson_progress,
        "resources": resources,
        "exercises": exercises,
        "consigne": consigne,
    }
    return render(request, "german/lesson_detail.html", context)


# =========================
#  SIMULATION D'EXAMEN
# =========================

def take_practice_test(request, exam_id):
    """
    Simulation type examen (réservé aux abonnés Premium).
    """
    from .models import (
        GermanExam,
        GermanExercise,
        GermanTestSession,
        GermanUserAnswer,
    )

    exam = get_object_or_404(GermanExam, id=exam_id, is_active=True)

    # Bloquer toutes les simulations d'examens d'allemand pour les non-premium
    if not check_user_has_paid_edu_subscription(request.user):
        messages.warning(request, "Les simulations d'examen d'allemand sont réservées aux membres Premium.")
        return redirect("germany_opportunities:premium_pricing")

    exercises = GermanExercise.objects.filter(lesson__exam=exam).select_related("lesson").order_by("id")

    if request.method == "POST":
        if not exercises.exists():
            return redirect("germanprep:exam_learning_path", exam_slug=exam.slug)
        correct_count = 0
        total = exercises.count()

        for ex in exercises:
            selected = request.POST.get(f"exercise_{ex.id}")
            if selected and selected == ex.correct_option:
                correct_count += 1

        score = (correct_count / total) * 100 if total > 0 else 0

        if request.user.is_authenticated:
            session = GermanTestSession.objects.create(user=request.user, exam=exam)
            for ex in exercises:
                selected = request.POST.get(f"exercise_{ex.id}")
                if selected in {"A", "B", "C", "D"}:
                    GermanUserAnswer.objects.create(
                        session=session,
                        exercise=ex,
                        selected_option=selected,
                        is_correct=(selected == ex.correct_option),
                    )
            session.score = score
            session.finished_at = timezone.now()
            session.total_questions = total
            session.correct_answers = correct_count
            try:
                session.duration_seconds = max(0, min(86400, int(request.POST.get("duration_seconds", 0))))
            except (TypeError, ValueError):
                session.duration_seconds = 0
            session.save()
            profile = _get_or_create_profile(request.user)
            try:
                gained_xp = profile.add_result(score, total)
            except TypeError:
                gained_xp = None
            request.session["last_german_xp_gain"] = gained_xp
            return redirect("germanprep:test_result", session_id=session.id)
        else:
            # Anonyme : stocker en session Django, rediriger vers résultat simplifié
            request.session["anon_de_result"] = {
                "exam_id": exam.id,
                "exam_title": exam.title,
                "exam_level": exam.level,
                "score": round(score, 1),
                "correct": correct_count,
                "total": total,
            }
            return redirect("germanprep:anon_result")

    # Conserve les durées historiques des quiz Goethe déjà publiés.
    GOETHE_TIMER = {
        "A1": (20 + 20) * 60,   # Hören 20min + Lesen 20min
        "A2": (25 + 30) * 60,   # Hören 25min + Lesen 30min
        "B1": (25 + 60) * 60,   # Hören 25min + Lesen 60min
        "B2": (30 + 65) * 60,   # Hören 30min + Lesen 65min
        "C1": (40 + 70) * 60,   # Hören 40min + Lesen 70min
        "C2": (40 + 75) * 60,   # Hören 40min + Lesen 75min
    }
    if exam.guided_practice:
        timer_sec = max(240, exercises.count() * 90)
    else:
        timer_sec = GOETHE_TIMER.get(exam.level, 45 * 60) if exam.exam_type == "GOETHE" else 45 * 60

    context = {
        "exam": exam,
        "exercises": exercises,
        "timer_sec": timer_sec,
    }
    return render(request, "german/take_practice_test.html", context)

   

@login_required
def german_test_result(request, session_id):
    """
    Résultat d'une session allemand (connecté uniquement — l'anonyme passe par anon_result).
    """
    session = get_object_or_404(
        GermanTestSession.objects.select_related("exam"), id=session_id, user=request.user,
    )

    exam = session.exam

    answers = session.answers.select_related("exercise__lesson")
    total = session.total_questions or answers.count()
    correct_answers = answers.filter(is_correct=True).count()
    incorrect_answers = total - correct_answers

    score = session.score
    if score is None and total > 0:
        score = (correct_answers / total) * 100

    profile = _get_or_create_profile(request.user)
    xp_gain = request.session.pop("last_german_xp_gain", None)

    skill_stats = {}
    label_map = dict(GermanLesson.SKILL_CHOICES)

    for ans in answers:
        skill = ans.exercise.lesson.skill
        stat = skill_stats.setdefault(skill, {"total": 0, "correct": 0})
        stat["total"] += 1
        if ans.is_correct:
            stat["correct"] += 1

    for code, stat in skill_stats.items():
        pct = int(round(100 * stat["correct"] / stat["total"])) if stat["total"] else 0
        stat["pct"] = pct
        stat["label"] = label_map.get(code, code)

    context = {
        "session": session,
        "exam": exam,
        "answers": answers,
        "total": total,
        "correct_answers": correct_answers,
        "incorrect_answers": incorrect_answers,
        "score": score or 0,
        "profile": profile,
        "skill_stats": skill_stats,
        "xp_gain": xp_gain,
    }
    return render(request, "german/test_result.html", context)


def german_anon_result(request):
    """Résultat simplifié pour un utilisateur anonyme après une simulation."""
    data = request.session.get("anon_de_result")
    if not data:
        return redirect("germanprep:home")
    exam = get_object_or_404(GermanExam, id=data["exam_id"])
    context = {
        "exam": exam,
        "session": None,
        "answers": [],
        "score": data["score"],
        "correct_answers": data["correct"],
        "incorrect_answers": data["total"] - data["correct"],
        "total": data["total"],
        "skill_stats": {},
        "xp_gain": None,
        "profile": None,
        "anon": True,
    }
    return render(request, "german/test_result.html", context)


@login_required
def german_review_incorrect(request, session_id):
    """
    Page spéciale pour revoir uniquement les questions ratées
    d'une session de test allemand.
    """
    from .models import GermanTestSession

    session = get_object_or_404(
        GermanTestSession,
        id=session_id,
        user=request.user,
    )
    exam = session.exam

    answers = session.answers.select_related("exercise")
    incorrect_answers = answers.filter(is_correct=False)
    total = answers.count()
    incorrect_count = incorrect_answers.count()

    if incorrect_count == 0:
        messages.success(
            request,
            "Tu n'as aucune erreur sur ce test d’allemand. Fantastisch ! 🎉",
        )
        return redirect("germanprep:test_result", session_id=session.id)

    context = {
        "session": session,
        "exam": exam,
        "incorrect_answers": incorrect_answers,
        "incorrect_count": incorrect_count,
        "total": total,
    }
    return render(request, "german/review_incorrect.html", context)



@login_required
def german_skill_analysis(request, session_id):
    """
    Analyse des compétences pour UNE session d’allemand :
    - stats par skill (HÖREN, LESEN, SCHREIBEN, SPRECHEN, GRAMMAR_VOCAB, etc.)
    - stats globales
    - mini recommandations texte
    """
    from .models import GermanTestSession, GermanExercise

    session = get_object_or_404(
        GermanTestSession,
        id=session_id,
        user=request.user,
    )
    answers = (
        session.answers
        .select_related("exercise__lesson")
    )

    if not answers.exists():
        messages.info(
            request,
            "Aucune réponse enregistrée pour cette session. "
            "Lance une nouvelle simulation pour générer des statistiques.",
        )
        return redirect("germanprep:progress_dashboard")

    skill_stats = {}
    label_map = dict(GermanLesson.SKILL_CHOICES)

    for ans in answers:
        skill = ans.exercise.lesson.skill
        data = skill_stats.setdefault(skill, {"total": 0, "correct": 0})
        data["total"] += 1
        if ans.is_correct:
            data["correct"] += 1

    ordered_skills = []
    for code, data in skill_stats.items():
        total = data["total"]
        correct = data["correct"]
        pct = round((correct / total) * 100, 1) if total else 0.0
        label = label_map.get(code, code)
        ordered_skills.append(
            {
                "code": code,
                "label": label,
                "total": total,
                "correct": correct,
                "pct": pct,
            }
        )

    ordered_skills.sort(key=lambda s: s["pct"])

    global_total = sum(s["total"] for s in ordered_skills)
    global_correct = sum(s["correct"] for s in ordered_skills)
    global_pct = round((global_correct / global_total) * 100, 1) if global_total else 0.0

    # Mini recommandations
    suggestions = []
    if ordered_skills:
        worst = ordered_skills[0]
        suggestions.append(
            f"Ta priorité n°1 est la compétence {worst['label']} "
            f"(≈ {worst['pct']} %). "
            "Revois les leçons et exercices de ce type (Hören/Lesen/Grammaire…) avant de refaire un test."
        )

    if global_pct < 60:
        suggestions.append(
            "Objectif à court terme : dépasser les 60 % sur tes prochaines simulations. "
            "Travaille tous les jours 15–20 minutes plutôt qu'une seule longue session par semaine."
        )
    elif global_pct < 80:
        suggestions.append(
            "Tu as déjà une base correcte. Vise maintenant 75–80 % en retravaillant les compétences les plus faibles "
            "et en refaisant une simulation complète chaque semaine."
        )
    else:
        suggestions.append(
            "Excellent niveau global. Multiplie les tests complets Goethe / telc / TestDaF pour te mettre en condition réelle "
            "et stabiliser ton score."
        )

    profile = _get_or_create_profile(request.user)

    context = {
        "session": session,
        "exam": session.exam,
        "skills": ordered_skills,
        "global_total": global_total,
        "global_correct": global_correct,
        "global_pct": global_pct,
        "suggestions": suggestions,
        "profile": profile,
    }
    return render(request, "german/skill_analysis.html", context)



# =========================
#  TABLEAU DE BORD / COACH IA
# =========================

@login_required
def progress_dashboard(request):
    profile = _get_or_create_profile(request.user)

    sessions = (
        GermanTestSession.objects
        .filter(user=request.user)
        .select_related("exam")
        .order_by("-started_at")
    )

    stats_by_level = {}
    for s in sessions:
        if s.exam.level_floor:
            continue
        lvl = s.exam.level
        stat = stats_by_level.setdefault(
            lvl,
            {"total": 0, "sum_score": 0, "best": 0},
        )
        if s.score is not None:
            stat["total"] += 1
            stat["sum_score"] += s.score
            if s.score > stat["best"]:
                stat["best"] = s.score

    for lvl, stat in stats_by_level.items():
        if stat["total"]:
            stat["avg"] = round(stat["sum_score"] / stat["total"], 1)
        else:
            stat["avg"] = 0

    coach_summary = ""
    coach_plan = []

    weakest_level = None
    strongest_level = None
    if stats_by_level:
        ordered = sorted(
            stats_by_level.items(),
            key=lambda item: item[1]["avg"],
        )
        weakest_level = ordered[0][0]
        strongest_level = ordered[-1][0]

    if profile.placement_level:
        coach_summary = (
            f"Ton dernier test de niveau suggère un niveau {profile.placement_level} "
            f"(score ≈ {profile.placement_score or 0:.1f} %). "
        )
    else:
        coach_summary = "Tu n’as pas encore fait le test de niveau. "

    if weakest_level:
        coach_summary += (
            f"Actuellement, ton niveau le plus fragile semble être {weakest_level}, "
            f"et ton niveau le plus fort est {strongest_level}."
        )
    else:
        coach_summary += (
            "Commence par un premier test ou une simulation pour que je puisse analyser tes résultats."
        )

    if profile.placement_level in ["A1", "A2"]:
        coach_plan.append(
            "1) Pendant 7 jours, travaille les bases A1/A2 : alphabet, saluer, se présenter, "
            "verbes au présent, phrases simples du quotidien."
        )
    elif profile.placement_level in ["B1", "B2"]:
        coach_plan.append(
            "1) Pendant 7 jours, consolide B1/B2 : textes courts, compréhension globale, "
            "structures grammaticales fréquentes (verbes à particule, subordonnées simples)."
        )
    elif profile.placement_level in ["C1", "C2"]:
        coach_plan.append(
            "1) Pendant 7 jours, concentre-toi sur la compréhension de textes longs, "
            "les connecteurs logiques et l’expression écrite argumentée."
        )
    else:
        coach_plan.append(
            "1) Fais le test de niveau pour obtenir une recommandation A1–C2, "
            "puis lance un examen correspondant à ce niveau."
        )

    if weakest_level:
        coach_plan.append(
            f"2) Choisis un examen de niveau {weakest_level} dans le hub allemand et "
            "fais une simulation complète tous les 2–3 jours."
        )
    else:
        coach_plan.append(
            "2) Choisis un examen A1 ou A2 et fais une première simulation pour créer ta base de données."
        )

    coach_plan.append(
        "3) Après chaque simulation, repère les erreurs fréquentes et reviens dans les leçons "
        "(Grammaire, Vocabulaire, Hören/Lesen) liées à ces compétences."
    )
    coach_plan.append(
        "4) Utilise au moins 1 PDF complet et 1 vidéo par semaine dans la section Ressources "
        "de ton niveau pour t’habituer au format réel des examens allemands."
    )
    coach_plan.append(
        "5) Rythme conseillé : 20 à 30 minutes par jour plutôt que de longues sessions une fois par semaine."
    )

    context = {
        "profile": profile,
        "sessions": sessions,
        "stats_by_level": stats_by_level,
        "coach_summary": coach_summary,
        "coach_plan": coach_plan,
    }
    return render(request, "german/progress_dashboard.html", context)



# =========================
#  PALIERS DE NIVEAU (ALLEMAND)
# =========================

LEVEL_THRESHOLDS_GERMAN = [
    (1, 0),
    (2, 100),
    (3, 250),
    (4, 500),
    (5, 900),
    (6, 1400),
]


def _compute_german_level_stats(user):
    """
    Stats par niveau CECRL (A1, A2, B1, B2, C1, C2) pour l'allemand :
    - nombre de tests
    - meilleur score
    - score moyen
    """
    from .models import GermanExam, GermanTestSession  # éviter les imports circulaires

    qs = (
        GermanTestSession.objects
        .filter(user=user, score__isnull=False)
        .select_related("exam")
    )

    stats = {}

    # On boucle sur les niveaux CECRL A1–C2
    for level_code, level_label in GERMAN_LEVEL_CHOICES:
        sub = qs.filter(exam__level=level_code, exam__level_floor="")
        if not sub.exists():
            continue

        agg = sub.aggregate(
            best=Max("score"),
            avg=Avg("score"),
        )

        stats[level_code] = {
            "label": level_label,
            "count": sub.count(),
            "best": round(agg["best"] or 0.0, 1),
            "avg": round(agg["avg"] or 0.0, 1),
        }

    return stats



@login_required
def german_profile(request):
    """
    Page Profil / progression allemand :
    - XP, niveau, progression vers le prochain niveau
    - Badges
    - Stats par niveau (A1–C2)
    - Derniers tests
    - Recommandation dynamique + preset pour le coach IA
    """
    from .models import GermanTestSession  # import local pour éviter les conflits

    profile = _get_or_create_profile(request.user)

    # ---------- Dernières sessions (timeline) ----------
    sessions = (
        GermanTestSession.objects
        .filter(user=request.user)
        .select_related("exam")
        .order_by("-started_at")[:10]
    )

    # ---------- Stats par niveau (A1–C2) ----------
    level_stats = _compute_german_level_stats(request.user)

    # ---------- Progression niveau ----------
    xp = profile.xp or 0
    current_level = profile.level or 1
    thresholds = LEVEL_THRESHOLDS_GERMAN

    current_min_xp = 0
    next_level = current_level + 1
    next_level_xp = None

    for lvl, threshold in thresholds:
        if lvl == current_level:
            current_min_xp = threshold
        if lvl == current_level + 1:
            next_level_xp = threshold

    # si on est au-delà du dernier palier, on étend par blocs de 400 XP
    if next_level_xp is None:
        last_level, last_threshold = thresholds[-1]
        if current_level <= last_level:
            current_min_xp = dict(thresholds).get(current_level, last_threshold)
            next_level_xp = last_threshold + 400
        else:
            extra = current_level - last_level - 1
            current_min_xp = last_threshold + 400 * extra
            next_level_xp = current_min_xp + 400

    xp_in_level = max(0, xp - current_min_xp)
    xp_needed = max(1, next_level_xp - current_min_xp)
    level_progress_pct = int(round(100 * min(xp_in_level / xp_needed, 1)))

    # ---------- Recommandation dynamique ----------
    level_with_lowest_avg = None
    if level_stats:
        level_with_lowest_avg = min(
            level_stats.values(),
            key=lambda s: s["avg"]
        )

    if profile.total_tests == 0:
        next_step = (
            "Commence par un premier test d’allemand niveau A1 ou A2 "
            "pour établir ton niveau de base."
        )
    elif profile.best_score < 60:
        if level_with_lowest_avg:
            next_step = (
                f"Ton point faible actuel semble être le niveau {level_with_lowest_avg['label']} "
                f"(moyenne ≈ {level_with_lowest_avg['avg']} %). "
                "Refais un test dans ce niveau et analyse bien les corrections."
            )
        else:
            next_step = (
                "Tu es en dessous de 60 % en moyenne. "
                "Refais un test d’allemand et essaie de gagner au moins +10 points."
            )
    elif profile.best_score < 80:
        if level_with_lowest_avg:
            next_step = (
                f"Tu as déjà une bonne base. Travaille maintenant le niveau {level_with_lowest_avg['label']} "
                "pour stabiliser tes scores au-dessus de 75 %."
            )
        else:
            next_step = (
                "Continue à enchaîner les tests réguliers et vise des scores stables au-dessus de 75 %."
            )
    else:
        next_step = (
            "Ton niveau global est déjà solide. Enchaîne les tests complets (Goethe, telc, TestDaF) "
            "pour te rapprocher de ton score cible officiel."
        )

    # ---------- Prompt pré-rempli pour le coach IA allemand ----------
    coach_preset = (
        "Analyse mon profil d'allemand sur E-Shelle Canada et propose-moi un plan concret :\n"
        f"- Niveau actuel: {profile.level}\n"
        f"- XP: {profile.xp}\n"
        f"- Meilleur score: {profile.best_score:.1f} %\n"
        f"- Nombre de tests: {profile.total_tests}\n"
    )
    if level_with_lowest_avg:
        coach_preset += (
            f"- Niveau le plus fragile: {level_with_lowest_avg['label']} "
            f"(moyenne ≈ {level_with_lowest_avg['avg']} %)\n"
        )
    coach_preset += (
        "\nDonne-moi :\n"
        "1) Un résumé rapide de mon niveau en allemand.\n"
        "2) Les 2–3 priorités à travailler.\n"
        "3) Un mini-plan sur 7 jours adapté à mon objectif (immigration, études ou travail en Allemagne)."
    )

    context = {
        "profile": profile,
        "sessions": sessions,
        "level_stats": level_stats,
        "level_progress_pct": level_progress_pct,
        "next_level": next_level,
        "current_min_xp": current_min_xp,
        "next_level_xp": next_level_xp,
        "next_step": next_step,
        "coach_preset": coach_preset,
    }
    return render(request, "german/german_profile.html", context)



def german_exam_hub(request):
    family = request.GET.get("examen", "").upper()
    level = request.GET.get("niveau", "").upper()
    audience = request.GET.get("objectif", "").lower()
    family_labels = dict(GermanExam.EXAM_TYPES)
    if family not in family_labels:
        family = ""
    if level not in LEVEL_LABELS:
        level = ""
    if audience not in dict(GermanExam.AUDIENCES):
        audience = ""

    exams = _active_exams().order_by("level", "title")
    if family:
        exams = exams.filter(exam_type=family)
    if level:
        exams = _exams_at_level(exams, level)
    if audience:
        exams = exams.filter(audience=audience)
    exams_by_type = {code: [] for code in family_labels}
    for exam in exams:
        if exam.exam_type in exams_by_type:
            exams_by_type[exam.exam_type].append(exam)
    exam_groups = [
        (code, family_labels[code], group) for code, group in exams_by_type.items() if group
    ]

    last_sessions = []
    if request.user.is_authenticated:
        last_sessions = (
            GermanTestSession.objects.filter(user=request.user, finished_at__isnull=False)
            .select_related("exam").order_by("-started_at")[:5]
        )

    context = {
        "last_sessions": last_sessions,
        "exam_groups": exam_groups,
        "exam_count": sum(len(group) for _, _, group in exam_groups),
        "mock_slugs": MOCKS,
        "families": GermanExam.EXAM_TYPES,
        "levels": GERMAN_LEVEL_CHOICES,
        "audiences": GermanExam.AUDIENCES,
        "selected_family": family,
        "selected_level": level,
        "selected_audience": audience,
    }
    return render(request, "german/german_exam_hub.html", context)


def german_exam_learning_path(request, exam_slug):
    """
    Page 'Cours & exercices' pour un examen d’allemand donné.
    Affiche toutes les leçons (GermanLesson) + exercices associés,
    idéal pour suivre un parcours structuré par skills.
    """
    exam = get_object_or_404(_active_exams(), slug=exam_slug)

    lessons = (
        GermanLesson.objects
        .filter(exam=exam)
        .prefetch_related("exercises", "resources")
        .order_by("order", "pk")
    )

    context = {
        "exam": exam,
        "has_mock": exam.slug in MOCKS,
        "lessons": lessons,
    }
    return render(request, "german/exam_learning_path.html", context)


@login_required
def german_ai_coach_page(request):
    """
    Page principale du coach IA pour l’allemand.
    Il récupère le profil d'allemand + la dernière session pour personnaliser le coaching.
    Accepte un paramètre GET ?preset= pour pré-remplir la zone de texte.
    """
    if not check_user_has_paid_edu_subscription(request.user):
        messages.warning(request, "L'accès au Coach IA d'allemand est réservé aux membres Premium.")
        return redirect("germany_opportunities:premium_pricing")

    is_pro = True
    messages_left = 9999

    from .models import GermanTestSession

    profile = _get_or_create_profile(request.user)

    last_session = (
        GermanTestSession.objects
        .filter(user=request.user)
        .select_related("exam")
        .order_by("-started_at")
        .first()
    )

    preset = (request.GET.get("preset") or "").strip()

    # Si aucun preset envoyé, on peut pré-remplir avec quelque chose d’utile
    if not preset:
        preset = (
            "Je prépare les examens d’allemand sur E-Shelle Canada (Goethe, telc, TestDaF, DSH).\n"
            "Voici mon profil :\n"
            f"- Niveau interne: {profile.level}\n"
            f"- XP: {profile.xp}\n"
            f"- Meilleur score: {profile.best_score:.1f} %\n"
            f"- Nombre de tests: {profile.total_tests}\n"
        )
        if getattr(profile, "placement_level", None):
            preset += f"- Niveau conseillé par le test de niveau: {profile.placement_level}\n"
        preset += (
            "\nPropose-moi un plan concret sur 7 jours pour progresser, avec des exercices simples et "
            "des conseils spécifiques pour les examens officiels (Goethe / telc / TestDaF / DSH)."
        )

    context = {
        "profile": profile,
        "last_session": last_session,
        "preset": preset,
        "is_pro": is_pro,
        "messages_left": messages_left,
    }
    return render(request, "german/german/ai_coach.html", context)

@csrf_exempt
@login_required
def german_ai_coach_api(request):
    """
    Endpoint JSON pour le chat IA allemand.
    Reçoit : { "message": "...", "history": [ {role, content}, ... ] }
    Retourne : { "reply": "..." }
    """
    is_pro = check_user_has_paid_edu_subscription(request.user)
    if not is_pro:
        return JsonResponse(
            {
                "error": "subscription_required",
                "reply": "L'utilisation du Coach IA d'allemand est réservée aux membres Premium.",
            },
            status=403,
        )

    if request.method != "POST":
        return JsonResponse({"error": "Only POST allowed"}, status=405)

    from ai_engine.coach_input import parse_coach_input

    try:
        data = parse_coach_input(request.body)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    user_message, history = data["message"], data["history"]

    if not user_message:
        return JsonResponse({"error": "Empty message"}, status=400)

    from .models import GermanTestSession

    profile = _get_or_create_profile(request.user)

    last_session = (
        GermanTestSession.objects
        .filter(user=request.user)
        .select_related("exam")
        .order_by("-started_at")
        .first()
    )

    # Contexte profil
    badges_text = ", ".join(profile.badges) if getattr(profile, "badges", None) else "aucun"
    profile_text = (
        f"Niveau interne: {profile.level}, XP: {profile.xp}, "
        f"Meilleur score: {profile.best_score:.1f}%, "
        f"Nombre de tests: {profile.total_tests}, "
        f"Badges: {badges_text}."
    )

    placement_text = ""
    if getattr(profile, "placement_level", None):
        placement_text = (
            f"Niveau conseillé par le test de niveau: {profile.placement_level}, "
            f"score test de niveau ≈ {getattr(profile, 'placement_score', 0):.1f} %."
        )

    last_test_text = ""
    if last_session:
        last_test_text = (
            f"Dernier test: {last_session.exam.title} "
            f"(type: {last_session.exam.exam_type}, niveau: {last_session.exam.level}), "
            f"score: {last_session.score:.1f}%."
        )

    system_prompt = (
        "Tu es un coach d'allemand personnalisé pour la plateforme E-Shelle Canada. "
        "Tu parles à un utilisateur francophone qui prépare des tests d'allemand officiels "
        "(Goethe, telc, TestDaF, DSH, tests d'intégration) pour l'immigration, les études ou le travail en Allemagne. "
        "Tu expliques de façon claire, bienveillante, concrète, avec beaucoup d'exemples simples. "
        "Tu peux proposer : mini-exercices (phrases à compléter, traduction, compréhension), "
        "stratégies pour Hören/Lesen/Schreiben/Sprechen, conseils de vocabulaire et de grammaire.\n\n"
        "Toujours :\n"
        "- t'adapter au niveau indiqué (A1–C2),\n"
        "- rappeler le lien avec les tests officiels (Goethe, telc, TestDaF, DSH),\n"
        "- terminer souvent par une petite action concrète que l'utilisateur peut faire tout de suite.\n\n"
        f"Profil utilisateur: {profile_text}\n"
        f"{placement_text}\n"
        f"Dernier test: {last_test_text}\n"
        "Si l'utilisateur est vague, aide-le à préciser son objectif (immigration, études, travail) "
        "et son niveau cible (ex: B1 pour visa, B2/C1 pour études)."
    )

    from e_shelle_ai.services.tools.google_media_generator import get_vertex_client
    from google.genai import types
    
    client, err = get_vertex_client()
    if err or not client:
        return JsonResponse(
            {
                "error": "Vertex AI error",
                "reply": f"Impossible d'initialiser le client Vertex AI: {err or 'Client vide'}",
            },
            status=500,
        )

    # Convert chat history to Gemini format, preventing consecutive duplicate roles
    contents = []
    for item in history:
        role = item.get("role")
        content = item.get("content")
        if role == "user":
            # If the last content was already 'user', skip to prevent duplication
            if contents and contents[-1].role == "user":
                continue
            contents.append(types.Content(role="user", parts=[types.Part.from_text(text=content)]))
        elif role in ("assistant", "model"):
            if contents and contents[-1].role == "model":
                continue
            contents.append(types.Content(role="model", parts=[types.Part.from_text(text=content)]))

    # Add new user message only if the last content is not already a user message
    if not contents or contents[-1].role != "user":
        contents.append(types.Content(role="user", parts=[types.Part.from_text(text=user_message)]))

    try:
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=0.4,
            )
        )
        reply_text = response.text
    except Exception as e:
        return JsonResponse(
            {
                "error": "IA error",
                "details": str(e),
                "reply": "Désolé, une erreur s'est produite côté IA (coach allemand).",
            },
            status=500,
        )

    # Incrémenter le quota
    if not is_pro:
        current_count = request.session.get("german_coach_message_count", 0)
        request.session["german_coach_message_count"] = current_count + 1

    return JsonResponse({"reply": reply_text})


# ============================================================
# EO – Sprechen (enregistrement + Whisper + GPT)
# ============================================================
@csrf_exempt
@login_required
def german_submit_eo(request):
    if not check_user_has_paid_edu_subscription(request.user):
        return JsonResponse({"ok": False, "error": "L'évaluation IA de l'expression orale est réservée aux abonnés Premium de E-Shelle Allemand."}, status=403)

    if request.method != "POST":
        return JsonResponse({"ok": False, "error": "method_not_allowed"}, status=405)

    exercise_id = request.POST.get("exercise_id", "").strip()
    audio_file = request.FILES.get("audio")

    if not exercise_id:
        return JsonResponse({"ok": False, "error": "missing_exercise_id"}, status=400)
    if not audio_file:
        return JsonResponse({"ok": False, "error": "missing_audio"}, status=400)

    try:
        lesson = get_object_or_404(GermanLesson, pk=int(exercise_id))
    except (ValueError, TypeError):
        return JsonResponse({"ok": False, "error": "invalid_exercise_id"}, status=400)

    content_type = audio_file.content_type or ""
    if "ogg" in content_type:
        suffix = ".ogg"
    elif "mp4" in content_type:
        suffix = ".mp4"
    else:
        suffix = ".webm"

    tmp = None
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
            for chunk in audio_file.chunks():
                f.write(chunk)
            tmp = f.name

        from ai_engine.services.eval_service import transcribe_audio
        transcript = transcribe_audio(tmp, language="de")
    except Exception as e:
        _log.error("german_submit_eo transcription error: %s", e)
        return JsonResponse({"ok": False, "error": "transcription_failed", "detail": str(e)}, status=500)
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)

    try:
        from ai_engine.services.eval_service import evaluate_eo
        level = lesson.exam.level if lesson.exam_id else "B1"
        consigne_text = get_lesson_prompt(lesson)
        result = evaluate_eo(
            transcript=transcript,
            topic=lesson.title,
            instructions=consigne_text,
            level=level,
            expected_points=[],
        )
    except Exception as e:
        _log.error("german_submit_eo evaluation error: %s", e)
        result = {"score": 50, "feedback": "Évaluation indisponible.", "points_covered": [], "suggestions": [], "criteria": {}}

    score = result.get("score", 0)
    GermanEOSubmission.objects.create(
        user=request.user,
        lesson=lesson,
        transcript=transcript,
        score=score,
        feedback_json=result,
    )

    return JsonResponse({
        "ok": True,
        "score": score,
        "transcript": transcript,
        "feedback": result.get("feedback", ""),
        "points_covered": result.get("points_covered", []),
        "suggestions": result.get("suggestions", []),
        "criteria": result.get("criteria", {}),
    })


# ============================================================
# EE – Schreiben (textarea + GPT)
# ============================================================
@csrf_exempt
@login_required
def german_submit_ee(request):
    if not check_user_has_paid_edu_subscription(request.user):
        return JsonResponse({"ok": False, "error": "L'évaluation IA de l'expression écrite est réservée aux abonnés Premium de E-Shelle Allemand."}, status=403)

    if request.method != "POST":
        return JsonResponse({"ok": False, "error": "method_not_allowed"}, status=405)

    try:
        body = json.loads(request.body)
    except Exception:
        return JsonResponse({"ok": False, "error": "invalid_json"}, status=400)

    lesson_id = body.get("exercise_id")
    text = (body.get("text") or "").strip()

    if not lesson_id:
        return JsonResponse({"ok": False, "error": "missing_exercise_id"}, status=400)
    if not text:
        return JsonResponse({"ok": False, "error": "empty_text"}, status=400)

    lesson = get_object_or_404(GermanLesson, pk=lesson_id)

    try:
        from ai_engine.services.eval_service import evaluate_ee
        level = lesson.exam.level if lesson.exam_id else "B1"
        consigne_text = get_lesson_prompt(lesson)
        result = evaluate_ee(
            text=text,
            topic=lesson.title,
            instructions=consigne_text,
            level=level,
        )
    except Exception as e:
        _log.error("german_submit_ee evaluation error: %s", e)
        result = {"score": 50, "feedback": "Évaluation indisponible.", "errors": [], "corrected_version": text, "criteria": {}}

    score = result.get("score", 0)
    word_count = len(text.split())

    GermanEESubmission.objects.create(
        user=request.user,
        lesson=lesson,
        text=text,
        word_count=word_count,
        score=score,
        feedback_json=result,
    )

    return JsonResponse({
        "ok": True,
        "score": score,
        "word_count": word_count,
        "feedback": result.get("feedback", ""),
        "errors": result.get("errors", []),
        "corrected_version": result.get("corrected_version", ""),
        "criteria": result.get("criteria", {}),
    })
