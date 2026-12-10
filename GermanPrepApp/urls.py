from django.urls import path
from django.shortcuts import redirect
from . import onset_practice, osd_mock, study_plan, views

app_name = "germanprep"

urlpatterns = [
    path("opportunites/", lambda r: redirect("germany_opportunities:catalogue")),
    path("mon-cv/", lambda r: redirect("lebenslauf:dashboard")),
    path("", views.home, name="home"),
    path("evaluation/", views.placement_test, name="placement_test"),
    path("profil/", views.german_profile, name="profile"),
    path("mon-examen/", study_plan.my_exam, name="my_exam"),

    # Hub par niveau
    path("niveau/<str:level_code>/", views.level_detail, name="level_detail"),

    # Hub examens allemands
    path("exam-hub/", views.german_exam_hub, name="exam_hub"),
    path("examens/onset-deutsch/atelier/<str:level>/", onset_practice.onset_practice, name="onset_practice"),

    # Examens / cours / tests
    path("examens/<slug:exam_slug>/", views.exam_detail, name="exam_detail"),
    path("examens/<slug:exam_slug>/competences/", study_plan.exam_skills, name="exam_skills"),
    path("examens/<slug:exam_slug>/examen-blanc/", osd_mock.mock_home, name="mock_home"),
    path("examens/<slug:exam_slug>/examen-blanc/<slug:section_slug>/commencer/", osd_mock.mock_start, name="mock_start"),
    path("examen-blanc/tentative/<int:attempt_id>/", osd_mock.mock_attempt, name="mock_attempt"),
    path(
        "examens/<slug:exam_slug>/lecon/<int:lesson_id>/",
        views.lesson_detail,
        name="lesson_detail",
    ),
    path(
        "examens/<slug:exam_slug>/lecon/<int:lesson_id>/terminer/",
        study_plan.complete_lesson,
        name="complete_lesson",
    ),
    path(
        "examens/<slug:exam_slug>/parcours/",
        views.german_exam_learning_path,
        name="exam_learning_path",
    ),
    path("examens/<int:exam_id>/test/", views.take_practice_test, name="take_practice_test"),

    # Résultats & analyse
    path("session/<int:session_id>/resultat/", views.german_test_result, name="test_result"),
    path("resultat-anon/", views.german_anon_result, name="anon_result"),
    path("session/<int:session_id>/review-incorrect/", views.german_review_incorrect, name="review_incorrect"),
    path("session/<int:session_id>/skills/", views.german_skill_analysis, name="skill_analysis"),

    # Tableau de bord global
    path("progression/", views.progress_dashboard, name="progress_dashboard"),

    # 🔹 COACH IA ALLEMAND
    path("coach/", views.german_ai_coach_page, name="ai_coach"),
    path("coach/api/", views.german_ai_coach_api, name="ai_coach_api"),

    # EO / EE – soumissions IA
    path("api/submit-eo/", views.german_submit_eo, name="submit_eo"),
    path("api/submit-ee/", views.german_submit_ee, name="submit_ee"),
]
