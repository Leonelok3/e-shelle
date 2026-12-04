"""
Examens blancs par niveau CECR (A1→C2).

Flow :
    GET  /fr/examen-blanc/           → level_mock_hub   (choisir le niveau)
    GET  /fr/examen-blanc/<level>/   → level_mock_exam  (afficher l'examen)
    POST /fr/examen-blanc/<level>/   → level_mock_exam  (corriger + résultats)

Contenu :
    CO + CE : exercices MCQ auto-corrigés (correct_option)
    EO + EE : sujets affichés en pratique libre (v1 — sans scoring IA)

Aucun nouveau modèle, aucune migration.
"""
from __future__ import annotations

import json
import random

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import render
from django.utils.timezone import localtime

from .models import CourseLesson, CourseExercise, MockExamResult
from .services.canada_french_bank import LESSON_PREFIX
from .services.listening_material import available_listening, listening_documents

# Niveaux CECR valides
VALID_LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2"]

# Niveau CECR suivant (pour CTA "passer au niveau supérieur")
NEXT_LEVEL = {
    "A1": "A2",
    "A2": "B1",
    "B1": "B2",
    "B2": "C1",
    "C1": "C2",
    "C2": None,
}

# Estimation CECR à partir du score global (CO+CE)
def _estimate_cefr(score: int, level=None) -> str:
    """Only identify the practiced level; percentages cannot certify CEFR."""
    return level if level in VALID_LEVELS else "—"


def _level_exercises(level, section, series=False):
    exercises = CourseExercise.objects.filter(
        lesson__section=section, lesson__level=level, lesson__is_published=True,
        lesson__locale="fr", is_active=True,
    )
    if section == "co":
        exercises = exercises.filter(audio__kind="audio").exclude(audio__file="")
    if series:
        exercises = exercises.filter(lesson__slug__startswith=LESSON_PREFIX)
    return exercises


def _get_level_data(level: str, series=False) -> dict:
    """
    Sélectionne aléatoirement les leçons et exercices pour un niveau donné.
    Retourne un dict utilisable dans GET et POST.
    """
    def pick(section, lessons_count, per_lesson):
        exercises = _level_exercises(level, section, series)
        lesson_ids = list(exercises.order_by().values_list("lesson_id", flat=True).distinct())
        selected = random.sample(lesson_ids, min(lessons_count, len(lesson_ids)))
        return [
            exercise
            for lesson_id in selected
            for exercise in exercises.filter(lesson_id=lesson_id).select_related("lesson", "audio")
            .order_by("order", "pk")[:per_lesson]
        ]

    co_groups = {}
    candidates = _level_exercises(level, "co", series).select_related("lesson", "audio").order_by("order", "pk")
    for exercise in available_listening(candidates):
        co_groups.setdefault(exercise.lesson_id, []).append(exercise)
    co_exercises = random.choice(list(co_groups.values()))[:5] if co_groups else []
    ce_exercises = pick("ce", 1, 5)
    eo_exercises = pick("eo", 2, 1)
    ee_exercises = pick("ee", 1, 1)

    return {
        "co_lesson": co_exercises[0].lesson if co_exercises else None,
        "co_exercises": co_exercises,
        "ce_lesson": ce_exercises[0].lesson if ce_exercises else None,
        "ce_exercises": ce_exercises,
        "eo_items": [{"lesson": ex.lesson, "exercise": ex} for ex in eo_exercises],
        "ee_lesson": ee_exercises[0].lesson if ee_exercises else None,
        "ee_exercise": ee_exercises[0] if ee_exercises else None,
    }


def _submitted_exercises(level, section, ids, limit, series):
    valid_ids = [int(value) for value in ids[:limit] if value.isascii() and value.isdecimal() and len(value) < 19]
    return list(_level_exercises(level, section, series).filter(pk__in=valid_ids)
                .select_related("lesson", "audio").order_by("order", "pk"))


# ============================================================
# VUE 1 — HUB : choisir le niveau
# ============================================================
@login_required
def level_mock_hub(request):
    counts = {}
    lessons = CourseLesson.objects.filter(is_published=True, locale="fr", exercises__is_active=True)
    for row in lessons.order_by().values("level", "section").annotate(
        total=Count("pk", distinct=True),
        series=Count("pk", filter=Q(slug__startswith=LESSON_PREFIX), distinct=True),
    ):
        counts[row["level"], row["section"]] = (row["total"], row["series"])
    levels_data = []
    for lv in VALID_LEVELS:
        co_count, co_series = counts.get((lv, "co"), (0, 0))
        ce_count, ce_series = counts.get((lv, "ce"), (0, 0))
        eo_count, eo_series = counts.get((lv, "eo"), (0, 0))
        ee_count, ee_series = counts.get((lv, "ee"), (0, 0))
        levels_data.append({
            "level": lv,
            "co_count": co_count,
            "ce_count": ce_count,
            "eo_count": eo_count,
            "ee_count": ee_count,
            "has_mcq": co_count > 0 or ce_count > 0,
            "has_series": bool(co_series and ce_series and eo_series >= 2 and ee_series),
        })

    return render(request, "preparation_tests/level_mock_hub.html", {
        "levels": levels_data,
    })


# ============================================================
# VUE 2 — EXAMEN : GET affiche le form, POST corrige
# ============================================================
@login_required
def level_mock_exam(request, level: str):
    level = level.upper()
    if level not in VALID_LEVELS:
        raise Http404(f"Niveau invalide : {level}")
    series = request.GET.get("serie") in {"canada", "immigration97"}

    # Vérification abonnement pour les niveaux avancés (B1-C2)
    if level in ["B1", "B2", "C1", "C2"]:
        from .views import check_user_has_french_premium
        if not check_user_has_french_premium(request.user):
            from django.contrib import messages
            from django.urls import reverse
            from django.shortcuts import redirect
            messages.error(request, f"🔒 Les examens blancs par niveau {level} sont réservés aux abonnés Premium. Activez un pass pour continuer.")
            return redirect(f"{reverse('accounts:upgrade')}?app=prep&next={request.get_full_path()}")

    # ── POST : correction ────────────────────────────────────
    if request.method == "POST":
        # Reconstruire les exercices depuis les IDs cachés
        co_ids = request.POST.getlist("co_exercise_ids")
        ce_ids = request.POST.getlist("ce_exercise_ids")

        co_exercises = _submitted_exercises(level, "co", co_ids, 5, series)
        ce_exercises = _submitted_exercises(level, "ce", ce_ids, 5, series)

        # Correction CO
        co_results = []
        co_correct = 0
        for ex in co_exercises:
            submitted = request.POST.get(f"co_{ex.id}", "")
            is_correct = submitted == ex.correct_option
            if is_correct:
                co_correct += 1
            co_results.append({
                "exercise": ex,
                "submitted": submitted,
                "is_correct": is_correct,
            })

        # Correction CE
        ce_results = []
        ce_correct = 0
        for ex in ce_exercises:
            submitted = request.POST.get(f"ce_{ex.id}", "")
            is_correct = submitted == ex.correct_option
            if is_correct:
                ce_correct += 1
            ce_results.append({
                "exercise": ex,
                "submitted": submitted,
                "is_correct": is_correct,
            })

        # Scores
        score_co = round(co_correct / len(co_exercises) * 100) if co_exercises else None
        score_ce = round(ce_correct / len(ce_exercises) * 100) if ce_exercises else None

        scored = [s for s in [score_co, score_ce] if s is not None]
        score_global = round(sum(scored) / len(scored)) if scored else None

        cefr_estimate = _estimate_cefr(score_global, level) if score_global is not None else "—"
        next_level = NEXT_LEVEL.get(level)

        # ── Sauvegarde du résultat ────────────────────────────
        if co_exercises or ce_exercises:
            MockExamResult.objects.create(
                user=request.user,
                level=level,
                score_co=score_co,
                score_ce=score_ce,
                score_global=score_global,
                co_correct=co_correct,
                co_total=len(co_exercises),
                ce_correct=ce_correct,
                ce_total=len(ce_exercises),
                cefr_estimate=cefr_estimate,
            )

        # EO/EE depuis les IDs cachés
        eo_exercise_ids = request.POST.getlist("eo_exercise_ids")
        ee_ids = request.POST.getlist("ee_exercise_id")
        eo_exercises = _submitted_exercises(level, "eo", eo_exercise_ids, 2, series)
        ee_exercises = _submitted_exercises(level, "ee", ee_ids, 1, series)
        ee_exercise = ee_exercises[0] if ee_exercises else None

        return render(request, "preparation_tests/level_mock_results.html", {
            "level": level,
            "next_level": next_level,
            "co_results": co_results,
            "co_documents": listening_documents(co_exercises),
            "co_correct": co_correct,
            "co_total": len(co_exercises),
            "score_co": score_co,
            "ce_results": ce_results,
            "ce_correct": ce_correct,
            "ce_total": len(ce_exercises),
            "score_ce": score_ce,
            "score_global": score_global,
            "cefr_estimate": cefr_estimate,
            "series": series,
            "eo_items": [{"lesson": ex.lesson, "exercise": ex} for ex in eo_exercises],
            "ee_lesson": ee_exercise.lesson if ee_exercise else None,
            "ee_exercise": ee_exercise,
        })

    # ── GET : afficher l'examen ──────────────────────────────
    data = _get_level_data(level, series)
    if series and not all(data[key] for key in ("co_exercises", "ce_exercises", "eo_items", "ee_exercise")):
        raise Http404("Série E-Shelle Canada indisponible pour ce niveau.")
    return render(request, "preparation_tests/level_mock_exam.html", {
        "level": level,
        "series": series,
        **data,
    })


# ============================================================
# VUE 3 — HISTORIQUE + COURBE DE PROGRESSION
# ============================================================
@login_required
def mock_exam_history(request):
    """
    Historique complet des examens blancs de l'utilisateur
    + données Chart.js pour courbe multi-niveaux.
    """
    results = MockExamResult.objects.filter(user=request.user)

    # Données Chart.js — une série par niveau, ordonnée par date
    chart_datasets = {}
    for lv in VALID_LEVELS:
        qs = results.filter(level=lv, score_global__isnull=False).order_by("taken_at")
        if qs.exists():
            chart_datasets[lv] = [
                {
                    "x": localtime(r.taken_at).strftime("%d/%m"),
                    "y": r.score_global,
                }
                for r in qs
            ]

    return render(request, "preparation_tests/mock_exam_history.html", {
        "results": results,
        "chart_datasets_json": json.dumps(chart_datasets),
        "total_count": results.count(),
    })
