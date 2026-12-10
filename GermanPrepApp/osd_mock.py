from dataclasses import dataclass
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from .models import GermanExam, GermanMockAttempt
from .osd_mock_data import (
    B1_LISTENING, B1_READING, B1_SPEAKING, B1_WRITING, B2_LISTENING, B2_READING, B2_SPEAKING, B2_WRITING,
    SPEAKING_CRITERIA, WRITING_CRITERIA,
)


EDITION = 1
CHOICE_KEYS = ("a", "b", "c")
RATINGS = {"0": "À reprendre", "1": "Fragile", "2": "Satisfaisant", "3": "Solide"}


@dataclass(frozen=True)
class Section:
    slug: str
    skill: str
    title: str
    minutes: int
    blocks: tuple = ()
    tasks: tuple = ()
    rubric: tuple = ()
    preparation: int = 0


MOCKS = {
    "osd-b1": (
        Section("lecture", "LESEN", "Lesen · Lecture", 65, blocks=B1_READING),
        Section("ecoute", "HOREN", "Hören · Écoute", 40, blocks=B1_LISTENING),
        Section("ecrit", "SCHREIBEN", "Schreiben · Écrit", 60, tasks=B1_WRITING, rubric=WRITING_CRITERIA),
        Section("oral", "SPRECHEN", "Sprechen · Oral", 15, tasks=B1_SPEAKING, rubric=SPEAKING_CRITERIA, preparation=15),
    ),
    "osd-b2": (
        Section("lecture", "LESEN", "Lesen · Lecture", 90, blocks=B2_READING),
        Section("ecoute", "HOREN", "Hören · Écoute", 30, blocks=B2_LISTENING),
        Section("ecrit", "SCHREIBEN", "Schreiben · Écrit", 90, tasks=B2_WRITING, rubric=WRITING_CRITERIA),
        Section("oral", "SPRECHEN", "Sprechen · Oral en binôme", 25, tasks=B2_SPEAKING, rubric=SPEAKING_CRITERIA, preparation=15),
    ),
}


def _exam(exam_slug):
    if exam_slug not in MOCKS:
        raise Http404
    return get_object_or_404(GermanExam, slug=exam_slug, exam_type="OSD", is_active=True)


def _section(exam_slug, value, *, by_skill=False):
    for section in MOCKS.get(exam_slug, ()):
        if (section.skill if by_skill else section.slug) == value:
            return section
    raise Http404


def _context_blocks(exam, section, answers, *, correction=False):
    number = 0
    for index, block in enumerate(section.blocks, 1):
        questions = []
        for title, answer, wrong_one, wrong_two in block.questions:
            number += 1
            values = (answer, wrong_one, wrong_two)
            offset = (number + index) % len(values)
            values = values[offset:] + values[:offset]
            field = f"q{number}"
            selected = answers.get(field)
            question = {
                "number": number, "field": field, "title": title,
                "options": [(key, text, key == selected) for key, text in zip(CHOICE_KEYS, values, strict=True)],
            }
            if correction:
                question.update({
                    "answer": answer,
                    "response": values[CHOICE_KEYS.index(selected)] if selected in CHOICE_KEYS else "",
                    "correct": selected in CHOICE_KEYS and values[CHOICE_KEYS.index(selected)] == answer,
                })
            questions.append(question)
        yield {
            "title": block.title, "questions": questions,
            "text": block.text.strip() if correction or section.skill == "LESEN" else "",
            "audio": f"audio/german/osd-edition-{EDITION}/{exam.level.lower()}-{index}.mp3" if section.skill == "HOREN" else "",
        }


def _tasks(section, answers):
    return [
        (task, f"task{index}", answers.get(f"task{index}", ""))
        for index, task in enumerate(section.tasks, 1)
    ]


def _deadline(attempt, section):
    return attempt.started_at + timedelta(minutes=section.minutes + section.preparation)


def _valid_answers(post, section):
    if section.blocks:
        count = sum(len(block.questions) for block in section.blocks)
        values = {f"q{index}": post.get(f"q{index}", "") for index in range(1, count + 1)}
        return {key: value for key, value in values.items() if value in CHOICE_KEYS}
    return {
        f"task{index}": post.get(f"task{index}", "").strip()[:6000]
        for index in range(1, len(section.tasks) + 1)
    }


def _finish(attempt, exam, section, now):
    attempt.finished_at = now
    if section.blocks:
        correction = list(_context_blocks(exam, section, attempt.answers, correction=True))
        questions = [question for block in correction for question in block["questions"]]
        attempt.question_count = len(questions)
        attempt.points = sum(question["correct"] for question in questions)
    attempt.save(update_fields=["answers", "finished_at", "question_count", "points"])


def _result(attempt):
    return redirect("germanprep:mock_attempt", attempt_id=attempt.pk)


@never_cache
def mock_home(request, exam_slug):
    exam = _exam(exam_slug)
    history = []
    if request.user.is_authenticated:
        history = GermanMockAttempt.objects.filter(user=request.user, exam=exam, edition=EDITION)[:16]
    return render(request, "german/osd_mock_home.html", {
        "exam": exam, "sections": MOCKS[exam.slug], "history": history,
    })


@login_required
@require_POST
def mock_start(request, exam_slug, section_slug):
    from .views import check_user_has_paid_edu_subscription

    exam = _exam(exam_slug)
    section = _section(exam.slug, section_slug)
    if not check_user_has_paid_edu_subscription(request.user):
        messages.info(request, "Les examens blancs chronométrés sont inclus dans DeutschSpace Premium.")
        return redirect("germany_opportunities:premium_pricing")
    with transaction.atomic():
        attempt, created = GermanMockAttempt.objects.select_for_update().get_or_create(
            user=request.user, exam=exam, skill=section.skill, edition=EDITION, finished_at=None,
        )
        now = timezone.now()
        if not created and now >= _deadline(attempt, section):
            _finish(attempt, exam, section, now)
    return _result(attempt)


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def mock_attempt(request, attempt_id):
    attempt = get_object_or_404(
        GermanMockAttempt.objects.select_related("exam"), pk=attempt_id, user=request.user, edition=EDITION,
    )
    exam = _exam(attempt.exam.slug)
    section = _section(exam.slug, attempt.skill, by_skill=True)

    if request.method == "POST":
        action = request.POST.get("action", "finish")
        with transaction.atomic():
            attempt = GermanMockAttempt.objects.select_for_update().get(pk=attempt.pk)
            if action == "assess" and section.rubric and attempt.finished_at:
                ratings = {key: request.POST.get(key) for key, _, _ in section.rubric}
                if all(value in RATINGS for value in ratings.values()):
                    attempt.assessment = ratings
                    attempt.save(update_fields=["assessment"])
                else:
                    messages.error(request, "Évalue chaque critère avant d’enregistrer ta grille.")
            elif not attempt.finished_at and action in {"save", "finish"}:
                now = timezone.now()
                in_time = now < _deadline(attempt, section)
                if action == "save":
                    if not in_time:
                        return JsonResponse({"saved": False}, status=409)
                    attempt.answers = _valid_answers(request.POST, section)
                    attempt.save(update_fields=["answers"])
                    return JsonResponse({"saved": True})
                if in_time:
                    attempt.answers = _valid_answers(request.POST, section)
                _finish(attempt, exam, section, now)
            elif action == "save":
                return JsonResponse({"saved": False}, status=409)
        return _result(attempt)

    now = timezone.now()
    expired = now >= _deadline(attempt, section)
    result = {
        "exam": exam, "attempt": attempt, "section": section, "expired": expired,
        "deadline": _deadline(attempt, section), "server_now": now,
        "work_start": attempt.started_at + timedelta(minutes=section.preparation),
        "blocks": list(_context_blocks(exam, section, attempt.answers, correction=bool(attempt.finished_at))),
        "tasks": _tasks(section, attempt.answers),
        "criteria": [(key, label, tip, attempt.assessment.get(key)) for key, label, tip in section.rubric],
        "ratings": RATINGS.items(),
    }
    return render(request, "german/osd_mock_attempt.html", result)
