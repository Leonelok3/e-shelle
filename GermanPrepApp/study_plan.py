from datetime import timedelta
from math import ceil

from django import forms
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from .models import (
    GermanEESubmission, GermanEOSubmission, GermanExam, GermanExamGoal, GermanLesson,
    GermanLessonProgress, GermanMockAttempt, GermanUserAnswer,
)


SKILLS = {
    "LESEN": ("Lecture", "Relis le passage qui justifie chaque réponse."),
    "HOREN": ("Écoute", "Réécoute et compare tes notes à la transcription."),
    "SCHREIBEN": ("Écrit", "Travaille une consigne puis vérifie le registre, les points demandés et les liens entre les idées."),
    "SPRECHEN": ("Oral", "Réécoute une réponse et retravaille un point de la grille."),
}


class ExamGoalForm(forms.ModelForm):
    class Meta:
        model = GermanExamGoal
        fields = ("exam", "exam_date")
        labels = {"exam": "Examen préparé", "exam_date": "Date de l’examen"}
        widgets = {"exam_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["exam"].queryset = GermanExam.objects.filter(is_active=True).order_by("title")
        self.fields["exam_date"].widget.attrs["min"] = timezone.localdate().isoformat()

    def clean_exam_date(self):
        date = self.cleaned_data["exam_date"]
        if date < timezone.localdate():
            raise forms.ValidationError("Choisis la date du jour ou une date future.")
        return date


def skill_report(user, exam):
    skills = SKILLS if exam.exam_type != "ONSET" else {
        "GRAMMATIK": ("Textes à trous", "Travaille les terminaisons, les accords et les mots de liaison dans le contexte."),
    }
    question_rows = GermanUserAnswer.objects.filter(session__user=user, session__exam=exam).values(
        "exercise__lesson__skill",
    ).annotate(total=Count("pk"), correct=Count("pk", filter=Q(is_correct=True)))
    quizzes = {row["exercise__lesson__skill"]: row for row in question_rows}
    mock_attempts = GermanMockAttempt.objects.filter(user=user, exam=exam, finished_at__isnull=False)
    progress = GermanLessonProgress.objects.filter(user=user, lesson__exam=exam, completed_at__isnull=False)
    counts = dict(progress.values("lesson__skill").annotate(count=Count("pk")).values_list("lesson__skill", "count"))
    latest = {}
    for attempt in mock_attempts:
        if attempt.question_count and not attempt.answers:
            continue
        latest.setdefault(attempt.skill, attempt)
    courses = exam.lessons.filter(skill__in=skills).order_by("order", "pk")
    first_lesson = {}
    for lesson in courses:
        first_lesson.setdefault(lesson.skill, lesson)

    production_submissions = {
        "SCHREIBEN": GermanEESubmission.objects.filter(user=user, lesson__exam=exam).count(),
        "SPRECHEN": GermanEOSubmission.objects.filter(user=user, lesson__exam=exam).count(),
    }
    rows = []
    for skill, (label, tip) in skills.items():
        mock = latest.get(skill)
        quiz = quizzes.get(skill)
        score = None
        if mock and mock.question_count:
            score = round(100 * mock.points / mock.question_count)
        elif quiz and skill in {"LESEN", "HOREN"}:
            score = round(100 * quiz["correct"] / quiz["total"])
        needs_review = bool(mock and any(rating in {"0", "1"} for rating in mock.assessment.values()))
        rows.append({
            "skill": skill, "label": label, "tip": tip, "completed": counts.get(skill, 0),
            "quiz": quiz if skill in {"LESEN", "HOREN"} else None,
            "mock": mock, "score": score, "needs_review": needs_review,
            "submissions": production_submissions.get(skill, 0),
            "lesson": first_lesson.get(skill),
        })
    return rows


def weekly_schedule(today, exam_date, lessons, preferred_skill):
    if exam_date < today:
        return []
    this_monday = today - timedelta(days=today.weekday())
    remaining_days = (exam_date - this_monday).days + 1
    weeks = min(8, ceil(remaining_days / 7))
    buckets = [[] for _ in range(weeks)]
    for index, lesson in enumerate(lessons):
        if index < weeks * 5:
            buckets[min(weeks - 1, index * weeks // min(len(lessons), weeks * 5))].append(lesson)
    return [
        {
            "start": max(today, this_monday + timedelta(days=7 * index)),
            "end": min(exam_date, this_monday + timedelta(days=7 * index + 6)),
            "lessons": bucket, "review": preferred_skill,
            "kind": "Faire un dernier bilan" if this_monday + timedelta(days=7 * index + 6) >= exam_date else "Travailler les compétences ciblées",
        }
        for index, bucket in enumerate(buckets)
    ]


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
def my_exam(request):
    goals = GermanExamGoal.objects.filter(user=request.user, exam__is_active=True).select_related("exam")
    goal = goals.first()
    initial = {}
    if request.GET.get("examen"):
        initial["exam"] = GermanExam.objects.filter(slug=request.GET["examen"], is_active=True).first()
    form = ExamGoalForm(request.POST if request.method == "POST" else None, instance=goal, initial=initial)
    if request.method == "POST" and form.is_valid():
        GermanExamGoal.objects.update_or_create(
            user=request.user, defaults={key: form.cleaned_data[key] for key in ("exam", "exam_date")},
        )
        return redirect("germanprep:my_exam")
    if request.method == "POST":
        goal = goals.first()

    context = {"goal": goal, "goal_form": form}
    if goal:
        from .osd_mock import MOCKS

        lessons = list(goal.exam.lessons.order_by("order", "pk"))
        progress = GermanLessonProgress.objects.filter(user=request.user, lesson__exam=goal.exam)
        completed_ids = set(progress.filter(completed_at__isnull=False).values_list("lesson_id", flat=True))
        unfinished = [lesson for lesson in lessons if lesson.pk not in completed_ids]
        last = progress.filter(completed_at__isnull=True).select_related("lesson").order_by("-visited_at", "-pk").first()
        skills = skill_report(request.user, goal.exam)
        weak = next((row for row in skills if row["needs_review"]), None)
        if weak is None:
            weak = min((row for row in skills if row["score"] is not None), key=lambda row: row["score"], default=None)
        today = timezone.localdate()
        context.update({
            "skills": skills, "lesson_count": len(lessons), "completed_count": len(completed_ids),
            "resume": last.lesson if last else next(iter(unfinished), None),
            "schedule": weekly_schedule(today, goal.exam_date, unfinished, weak),
            "days_remaining": (goal.exam_date - today).days,
            "has_mock": goal.exam.slug in MOCKS,
        })
    return render(request, "german/my_exam.html", context)


@login_required
def exam_skills(request, exam_slug):
    from .osd_mock import MOCKS

    exam = get_object_or_404(GermanExam, slug=exam_slug, is_active=True)
    return render(request, "german/exam_skills.html", {
        "exam": exam, "skills": skill_report(request.user, exam), "has_mock": exam.slug in MOCKS,
    })


@login_required
@require_POST
def complete_lesson(request, exam_slug, lesson_id):
    lesson = get_object_or_404(GermanLesson, pk=lesson_id, exam__slug=exam_slug, exam__is_active=True)
    now = timezone.now()
    progress, created = GermanLessonProgress.objects.get_or_create(
        user=request.user, lesson=lesson, defaults={"completed_at": now},
    )
    if not created and progress.completed_at is None:
        GermanLessonProgress.objects.filter(pk=progress.pk, completed_at__isnull=True).update(completed_at=now)
    return redirect("germanprep:lesson_detail", exam_slug=exam_slug, lesson_id=lesson_id)
