"""A deterministic study schedule driven by the learner's actual activity."""
from datetime import timedelta
from django.db.models import Count, Q
from django.urls import reverse
from django.utils import timezone
from .models import ImmigrationJourney, ImmigrationAIUsage

SKILLS = {'ce': 'Lire et comprendre', 'co': 'Écouter et comprendre',
          'ee': 'Écrire avec précision', 'eo': 'Prendre la parole'}
LANGUAGE_STEP = ("language", "", "preparation_tests:tcf_hub")
CV_STEP = ("cv", "Préparer mon CV et ma lettre", "canada_resume:dashboard")
SOURCES_STEP = ("official", "Vérifier les exigences sur le site officiel", "canada_resume:canada_resources")
EDUCATION_STEP = ("education", "Rassembler mes diplômes et justificatifs", "canada_resume:manage_education")
GOAL_STEPS = {
    "language": [LANGUAGE_STEP, ("placement", "Faire mon bilan de départ", "canada_journey:assessment"),
                 ("practice", "M’entraîner dans les quatre compétences", "preparation_tests:learning_center"), CV_STEP],
    "work": [CV_STEP, ("jobs", "Repérer des offres ouvertes aux candidats de l’étranger", "jobs:canada_jobs"),
             ("applications", "Suivre mes candidatures", "canada_journey:opportunities"), SOURCES_STEP],
    "study": [("study_program", "Vérifier les démarches pour étudier", "canada_resume:program_study"),
              ("scholarships", "Repérer mes programmes et bourses", "jobs:canada_scholarships"),
              EDUCATION_STEP,
              ("applications", "Suivre mes demandes", "canada_journey:opportunities")],
    "settle": [("program", "Comparer les voies de résidence permanente", "canada_resume:programs_hub"),
               ("quebec", "Consulter le parcours Québec si je le vise", "canada_resume:program_arrima"),
               LANGUAGE_STEP, EDUCATION_STEP,
               ("experience", "Documenter mes expériences professionnelles", "canada_resume:manage_experiences"),
               SOURCES_STEP],
    "visit": [("visit_program", "Vérifier les démarches pour visiter le Canada", "canada_resume:program_visit"),
              ("visit_resources", "Rassembler les justificatifs de mon séjour", "canada_resume:canada_resources"),
              ("visit_events", "Explorer les événements qui m’intéressent", "jobs:canada_visitor_opps")],
}


def project_checklist(journey):
    rows = []
    for key, title, route in GOAL_STEPS.get(journey.goal, GOAL_STEPS["language"]):
        if key == "language":
            title = f"Vérifier les modalités du {journey.get_exam_display()}"
            if journey.exam == "tef":
                key, route = "language-tef", "preparation_tests:tef_hub"
        done = bool(journey.assessment) if key == "placement" else bool(journey.checklist.get(key))
        rows.append({"key": key, "title": title, "url": reverse(route), "done": done, "automatic": key == "placement"})
    return rows


def skill_progress(user, journey, activity, learning):
    from preparation_tests.models import ExamFormatResult, TCFDailyProgress

    counts = {row["lesson__section"]: row for row in activity.filter(attempts__gt=0).values("lesson__section").annotate(
        worked=Count("pk"), completed=Count("pk", filter=Q(is_completed=True)),
    )}
    daily = {}
    if journey.exam == "tcf":
        daily = dict(TCFDailyProgress.objects.filter(user=user).order_by().values("skill").annotate(total=Count("pk")).values_list("skill", "total"))
    history = learning["history"]
    mocks = list(ExamFormatResult.objects.filter(user=user, exam_code=journey.exam).order_by("-taken_at", "-pk")[:6])
    mock_history = {
        "co": [{"date": result.taken_at, "percent": result.co_pct} for result in mocks if result.co_total][:2],
        "ce": [{"date": result.taken_at, "percent": result.ce_pct} for result in mocks if result.ce_total][:2],
    }
    lesson_urls = {row["skill"].lower(): row["url"] for row in learning["next_lessons"]}
    return [
        {"label": label, "worked": counts.get(skill, {}).get("worked", 0),
         "completed": counts.get(skill, {}).get("completed", 0), "daily": daily.get(skill, 0),
         "recent": [item for item in history if item["skill"] == skill.upper() and item["score"] is not None][:2],
         "mock_history": mock_history.get(skill, []),
         "url": lesson_urls[skill] or reverse(f"preparation_tests:{skill}_hub")}
        for skill, label in SKILLS.items()
    ]


def sync_preferences(request, journey):
    request.session['french_learning_exam'] = journey.exam
    request.session['french_learning_level'] = journey.working_level


def usage_status(user):
    from django.conf import settings
    limit = max(0, int(getattr(settings, 'IMMIGRATION97_DAILY_AI_LIMIT', 20)))
    row = ImmigrationAIUsage.objects.filter(user=user, day=timezone.localdate()).first()
    used = row.attempts if row else 0
    return {'used': used, 'limit': limit, 'remaining': max(0, limit - used)}


def dashboard_data(user, journey):
    from preparation_tests.models import CourseLesson, UserExerciseProgress, UserLessonProgress
    from preparation_tests.services.learning_coach import learning_dashboard
    learning = learning_dashboard(user, journey.exam, journey.working_level)
    today = timezone.localdate()
    lessons = CourseLesson.objects.filter(is_published=True).filter(
        Q(exam__code__iexact=journey.exam) | Q(exams__code__iexact=journey.exam)).distinct()
    activity = UserExerciseProgress.objects.filter(user=user, lesson__in=lessons)
    completed = UserLessonProgress.objects.filter(user=user, lesson__in=lessons, is_completed=True).values('lesson_id').distinct().count()
    recent_days = set(activity.filter(updated_at__date__gte=today-timedelta(days=6)).values_list('updated_at__date', flat=True))
    reviews = list(activity.filter(is_completed=False, attempts__gt=0).select_related('lesson').order_by('-updated_at')[:4])
    review_cards = [{'title': row.lesson.title, 'skill': SKILLS.get(row.lesson.section, row.lesson.section),
                     'url': reverse('preparation_tests:lesson_session', args=[journey.exam, row.lesson.section, row.lesson_id]) + '#exercise-' + str(row.exercise_id)} for row in reviews]
    if not review_cards:
        for row in activity.filter(is_completed=True, completed_at__date__lte=today-timedelta(days=3)).select_related('lesson').order_by('updated_at')[:2]:
            review_cards.append({'title': row.lesson.title, 'skill': 'Consolider mes acquis',
                'url': reverse('preparation_tests:lesson_session', args=[journey.exam, row.lesson.section, row.lesson_id])})
    schedule = []
    rotation = list(SKILLS)
    start = activity.count() % 4
    for offset in range(7):
        skill = rotation[(start + offset) % 4]
        item = next(row for row in learning['next_lessons'] if row['skill'].lower() == skill)
        schedule.append({'day': today + timedelta(days=offset), 'title': SKILLS[skill],
                         'url': item['url'], 'lesson': item['lesson'], 'minutes': journey.daily_minutes})
    next_action = next((item for item in schedule if item['lesson']), None)
    if review_cards:
        next_action = {'url': review_cards[0]['url'], 'title': 'Reprendre une difficulté', 'minutes': journey.daily_minutes}
    checklist = project_checklist(journey)
    return dict(journey=journey, learning=learning, schedule=schedule, next_action=next_action,
                reviews=review_cards, completed_lessons=completed, active_days=len(recent_days),
                exercise_count=activity.filter(attempts__gt=0).count(), checklist=checklist,
                checklist_done=sum(row['done'] for row in checklist), usage=usage_status(user),
                project_next=next((row for row in checklist if not row["done"]), None),
                skills=skill_progress(user, journey, activity, learning),
                language_exam_url=reverse("preparation_tests:exam_format_hub", args=[journey.exam]))
