import logging

from django import forms
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from canada_resume.ai_budget import ai_budget
from core.constants import LEVEL_CHOICES
from .models import TCFChallenge, TCFChallengeAttempt
from .services.daily_tcf import LABELS, SKILLS
from .services.tcf_challenge import (
    LAST_DAY, available_day, comparison, evidence, final_revision_plan, latest_focus, mark,
    practice_material, question_feedback, recording_key, select_sessions,
)
from .views_daily_tcf import evaluate_daily_production, transcribe_daily_audio

logger = logging.getLogger(__name__)
HOME = "preparation_tests:tcf_challenge"


class ChallengeForm(forms.Form):
    exam_date = forms.DateField(
        label="Date de ton examen (facultative)", required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    target_level = forms.ChoiceField(label="Niveau visé pour les corrections", choices=LEVEL_CHOICES, initial="B1")

    def clean_exam_date(self):
        value = self.cleaned_data["exam_date"]
        if value and value < timezone.localdate():
            raise forms.ValidationError("Choisis aujourd’hui ou une date à venir.")
        return value


def _attempts(challenge):
    return list(challenge.attempts.order_by("day", "pk"))


def _next_day(attempts):
    completed = {(row.day, row.skill) for row in attempts if row.completed_at}
    return next((day for day in range(1, LAST_DAY + 1)
                 if not all((day, skill) in completed for skill, _ in select_sessions(day, attempts))), None)


@never_cache
@require_http_methods(["GET", "POST"])
def challenge_home(request):
    challenge = TCFChallenge.objects.filter(user=request.user).first() if request.user.is_authenticated else None
    form = ChallengeForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        if not request.user.is_authenticated:
            return redirect(f"{reverse('accounts:login')}?next={reverse(HOME)}")
        if challenge:
            return redirect(HOME)
        if form.is_valid():
            TCFChallenge.objects.get_or_create(
                user=request.user, defaults={"started_on": timezone.localdate(), **form.cleaned_data},
            )
            return redirect(HOME)
    context = {"form": form, "challenge": challenge}
    if challenge:
        attempts = _attempts(challenge)
        today = timezone.localdate()
        day = _next_day(attempts)
        diagnostic = [row for row in attempts if row.day == 1 and row.completed_at]
        scored = [row for row in diagnostic if mark(row) is not None]
        scored.sort(key=lambda row: mark(row)[0] / mark(row)[1])
        revision_plan = final_revision_plan(attempts) if day is None else []
        for step in revision_plan:
            skill = step["skill"]
            if step["kind"] == "feedback":
                step["url"] = reverse("preparation_tests:tcf_challenge_session", args=[LAST_DAY, skill])
                step["link_label"] = "Ouvrir ma réponse finale"
            else:
                step["url"] = reverse(f"preparation_tests:{skill}_by_level", args=[challenge.target_level])
                step["link_label"] = "Choisir un nouvel exercice"
        context.update(
            day=day, waiting=day is not None and day > available_day(challenge, today),
            completed_days=(day or LAST_DAY + 1) - 1,
            days_to_exam=(challenge.exam_date - today).days if challenge.exam_date else None,
            priorities=[{"label": LABELS[row.skill], "focus": evidence(row)} for row in scored[:2]],
            tasks=_dashboard_tasks(day, attempts) if day else [],
            completed_sessions=[{"day": row.day, "skill": row.skill, "label": LABELS[row.skill]}
                                for row in attempts if row.completed_at],
            comparison=comparison(challenge, attempts),
            revision_plan=revision_plan,
        )
    return render(request, "preparation_tests/tcf_challenge.html", context)


@login_required
@never_cache
@require_GET
def challenge_report(request):
    challenge = get_object_or_404(TCFChallenge, user=request.user)
    attempts = _attempts(challenge)
    if _next_day(attempts) is not None:
        raise Http404
    from .services.tcf_challenge_pdf import build_challenge_pdf

    document = build_challenge_pdf(challenge, comparison(challenge, attempts), final_revision_plan(attempts))
    return FileResponse(document, as_attachment=True, filename="eshelle-canada-bilan-objectif-jour-j.pdf")


def _dashboard_tasks(day, attempts):
    completed = {row.skill for row in attempts if row.day == day and row.completed_at}
    return [{"day": day, "skill": skill, "label": LABELS[skill], "done": skill in completed}
            for skill, _ in select_sessions(day, attempts)]


def _get_material(challenge, day, skill):
    if not 1 <= day <= LAST_DAY or skill not in SKILLS:
        raise Http404
    attempts = _attempts(challenge)
    attempt = next((row for row in attempts if row.day == day and row.skill == skill), None)
    if attempt:
        return attempts, attempt, practice_material(day, skill, attempt.topic_index), attempt.topic_index
    if day != _next_day(attempts) or day > available_day(challenge, timezone.localdate()):
        raise Http404
    topic = dict(select_sessions(day, attempts)).get(skill)
    if topic is None:
        raise Http404
    return attempts, None, practice_material(day, skill, topic), topic


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def challenge_session(request, day, skill):
    challenge = get_object_or_404(TCFChallenge, user=request.user)
    args = [day, skill]
    if request.method == "POST":
        with transaction.atomic():
            challenge = TCFChallenge.objects.select_for_update().get(pk=challenge.pk)
            _, attempt, material, topic = _get_material(challenge, day, skill)
            error = _handle_submission(request, challenge, day, skill, attempt, material, topic)
            if isinstance(error, JsonResponse):
                return error
            if not error:
                return redirect("preparation_tests:tcf_challenge_session", *args)
    else:
        error = ""

    attempts, attempt, daily, _ = _get_material(challenge, day, skill)
    submitted = bool(attempt and attempt.completed_at)
    active = bool(attempt and not submitted)
    state = attempt.state if attempt else {}
    context = {
        "challenge": challenge, "challenge_day": day, "daily": daily, "attempt": state,
        "active": active, "submitted": submitted, "error": error,
        "focus": latest_focus(skill, day, attempts) if 1 < day < LAST_DAY else None,
        "recording_key": recording_key(challenge, day, skill),
        "correction_url": reverse("preparation_tests:tcf_challenge_correction", args=args),
    }
    if error:
        context["unsent_production"] = request.POST.get("production", "")[:12000]
    if active:
        context["remaining"] = max(0, daily["duration"] - int((timezone.now() - attempt.started_at).total_seconds()))
        if "questions" in daily:
            context["daily"] = {**daily, "questions": [{k: q[k] for k in ("prompt", "options")} for q in daily["questions"]]}
    if submitted and skill in ("ce", "co"):
        context["result"], _ = question_feedback(daily, state["answers"])
    return render(request, "preparation_tests/tcf_daily.html", context, status=400 if error else 200)


def _handle_submission(request, challenge, day, skill, attempt, daily, topic):
    action = request.POST.get("action")
    if request.POST.get("day") != daily["key"]:
        return "Cette séance a changé. Recharge la page pour continuer."
    if action == "start":
        if skill == "co" and not daily["audio_ready"]:
            return "L’audio est momentanément indisponible."
        if attempt is None:
            TCFChallengeAttempt.objects.create(challenge=challenge, day=day, skill=skill, topic_index=topic)
        return ""
    if attempt is None:
        return "Commence la séance avant de rendre ton exercice."
    state = attempt.state
    if action == "audio-play" and skill == "co":
        if attempt.completed_at or state.get("audio_used") or not daily["audio_ready"]:
            return JsonResponse({"ok": False, "error": "L’écoute est indisponible ou a déjà été lancée."}, status=409)
        state["audio_used"] = True
        attempt.save(update_fields=["state"])
        return JsonResponse({"ok": True})
    if action == "transcript" and skill == "eo" and attempt.completed_at:
        text = request.POST.get("production", "").strip()
        if len(text) > 12000:
            return "La transcription est limitée à 12 000 caractères."
        if text != state.get("production", ""):
            state.update(production=text, word_count=len(text.split()))
            state.pop("coaching", None)
            attempt.save(update_fields=["state"])
        return ""
    if action != "submit" or attempt.completed_at:
        return "Cette réponse a déjà été enregistrée ou la séance n’est pas ouverte."
    text = request.POST.get("production", "").strip()
    if len(text) > 12000:
        return "Ta réponse est limitée à 12 000 caractères."
    attempt.completed_at = timezone.now()
    state["overtime"] = (attempt.completed_at - attempt.started_at).total_seconds() > daily["duration"] + 2
    if skill in ("ce", "co"):
        answers = {str(i): request.POST.get(f"answer_{i}", "") for i in range(len(daily["questions"]))}
        result, focus = question_feedback(daily, answers)
        state.update(answers={str(i): row["selected"] for i, row in enumerate(result["rows"])},
                     correct=result["correct"], total=result["total"], focus=focus)
    else:
        state.update(production=text, word_count=len(text.split()))
    attempt.save(update_fields=["state", "completed_at"])
    return ""


@login_required
@require_POST
def challenge_correction(request, day, skill):
    attempt = get_object_or_404(
        TCFChallengeAttempt.objects.select_related("challenge"), challenge__user=request.user,
        day=day, skill=skill, completed_at__isnull=False, skill__in=("ee", "eo"),
    )
    if attempt.state.get("coaching") and not request.FILES:
        return JsonResponse({"ok": True, "result": attempt.state["coaching"]})
    return _correct(request, attempt)


@ai_budget
def _correct(request, attempt):
    daily = practice_material(attempt.day, attempt.skill, attempt.topic_index)
    original = attempt.state.get("production", "")
    audio = request.FILES.get("audio")
    if audio is not None:
        if attempt.skill != "eo" or not (audio.content_type or "").startswith("audio/"):
            return JsonResponse({"ok": False, "error": "Choisis un fichier audio pour ta réponse orale."}, status=400)
        if audio.size > 20 * 1024 * 1024:
            return JsonResponse({"ok": False, "error": "L’enregistrement dépasse 20 Mo."}, status=413)
    text = original
    try:
        if audio is not None:
            text = transcribe_daily_audio(audio)
        if len(text.split()) < 10:
            return JsonResponse({"ok": False, "error": "Une réponse d’au moins dix mots est nécessaire.",
                                 "transcript": text}, status=422)
        result = evaluate_daily_production(daily, text, attempt.challenge.target_level)
    except Exception as error:
        logger.warning("tcf_challenge_feedback_failed skill=%s error=%s", attempt.skill, type(error).__name__)
        return JsonResponse({"ok": False, "error": "Correction momentanément indisponible.",
                             "transcript": text}, status=503)

    with transaction.atomic():
        current = TCFChallengeAttempt.objects.select_for_update().get(pk=attempt.pk)
        if current.state.get("production", "") != original:
            return JsonResponse({"ok": False, "error": "La réponse a changé. Relance la correction."}, status=409)
        current.state.update(production=text, word_count=len(text.split()), coaching=result)
        current.save(update_fields=["state"])
    return JsonResponse({"ok": True, "result": result, "transcript": text if audio is not None else ""})
