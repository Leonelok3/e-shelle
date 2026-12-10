from collections import Counter
from importlib import import_module
from types import SimpleNamespace

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.urls import reverse

from .catalogue_v1 import EXAMS, LEVELS
from .models import GermanExam, GermanExercise, GermanLesson, GermanTestSession


seed_catalogue = import_module("GermanPrepApp.migrations.0011_exam_catalogue").add_exam_catalogue


class GermanExamCatalogueTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.goethe, _ = GermanExam.objects.update_or_create(
            slug="goethe-a1",
            defaults={
                "title": "Goethe A1 déjà publié",
                "exam_type": "GOETHE",
                "level": "A1",
                "short_description": "Cours historique de l’équipe",
            },
        )
        cls.existing_lesson = GermanLesson.objects.create(
            exam=cls.goethe, title="Leçon historique", skill="GRAMMATIK", content="Support de l’équipe.",
        )
        seed_catalogue(apps, SimpleNamespace(connection=connection))
        cls.staff = get_user_model().objects.create_user(username="quiz-staff", is_staff=True)
        cls.other = get_user_model().objects.create_user(username="quiz-other")

    def test_seeding_preserves_existing_content_and_can_run_twice(self):
        count = (GermanExam.objects.count(), GermanLesson.objects.count(), GermanExercise.objects.count())
        seed_catalogue(apps, SimpleNamespace(connection=connection))
        self.assertEqual((GermanExam.objects.count(), GermanLesson.objects.count(), GermanExercise.objects.count()), count)
        self.goethe.refresh_from_db()
        self.assertEqual(self.goethe.title, "Goethe A1 déjà publié")
        self.assertEqual(GermanLesson.objects.get(pk=self.existing_lesson.pk).content, "Support de l’équipe.")
        self.assertTrue(self.goethe.official_url.startswith("https://www.goethe.de/"))
        self.assertEqual(len({spec.slug for spec in EXAMS}), len(EXAMS))
        self.assertEqual(Counter(spec.family for spec in EXAMS)["OSD"], 16)

    def test_every_osd_exam_has_a_public_ordered_course_and_official_link(self):
        for exam in GermanExam.objects.filter(exam_type="OSD"):
            with self.subTest(slug=exam.slug):
                path = reverse("germanprep:exam_learning_path", args=[exam.slug])
                response = self.client.get(path)
                self.assertContains(response, exam.title)
                self.assertContains(response, exam.official_url)
                modules = list(response.context["lessons"])
                self.assertEqual([module.skill for module in modules], ["LESEN", "HOREN", "SCHREIBEN", "SPRECHEN"])
                self.assertTrue(modules[1].listening_script)
                self.assertTrue(modules[2].practice_prompt)
                self.assertTrue(modules[3].practice_prompt)
        self.assertEqual(set(GermanExam.objects.filter(exam_type="OSD").values_list("level", flat=True)), set(LEVELS))

    def test_public_hub_combines_family_audience_and_multilevel_filters(self):
        hub = reverse("germanprep:exam_hub")
        self.assertContains(self.client.get(reverse("germanprep:home")), hub + "?examen=OSD")
        results = self.client.get(hub, {"examen": "telc", "niveau": "B1", "objectif": "health"})
        self.assertContains(results, "telc Deutsch B1·B2 Pflege")
        self.assertNotContains(results, "telc Deutsch B2·C1 Medizin")
        self.assertNotContains(results, "ÖSD Zertifikat")
        self.assertEqual(results.context["exam_count"], 1)
        exams = self.client.get(hub, {"examen": "testdaf", "niveau": "B2"})
        self.assertContains(exams, "TestDaF numérique")
        self.assertContains(exams, "TestDaF sur papier")
        self.assertEqual(exams.context["exam_count"], 2)
        self.assertContains(self.client.get(hub, {"examen": "OSD", "objectif": "study"}), "Aucun parcours")

    def test_starter_quiz_keeps_premium_access_and_private_results(self):
        exam = GermanExam.objects.get(slug="osd-b2")
        quiz = reverse("germanprep:take_practice_test", args=[exam.pk])
        self.assertRedirects(self.client.get(quiz), reverse("germany_opportunities:premium_pricing"), fetch_redirect_response=False)
        self.client.force_login(self.staff)
        page = self.client.get(quiz)
        self.assertContains(page, "Entraînement E-Shelle")
        self.assertContains(page, "data-german-listening")
        self.assertContains(page, "Verkehrsverbund")
        self.assertNotContains(page, "Type examen officiel")
        reading = exam.lessons.get(skill="LESEN").exercises.get()
        self.client.post(quiz, {f"exercise_{reading.pk}": reading.correct_option, "duration_seconds": "35"})
        session = GermanTestSession.objects.get(exam=exam)
        self.assertEqual(session.total_questions, 2)
        self.assertEqual(session.score, 50)
        result = reverse("germanprep:test_result", args=[session.pk])
        self.assertContains(self.client.get(result), "Score d’entraînement")
        session.refresh_from_db()
        self.assertEqual(session.total_questions, 2)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(result).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(result).status_code, 302)

    def test_speech_only_exam_has_a_production_module_without_a_quiz(self):
        exam = GermanExam.objects.get(slug="telc-a2-sprechen")
        lesson = exam.lessons.get()
        self.assertEqual(lesson.skill, "SPRECHEN")
        course = self.client.get(reverse("germanprep:exam_learning_path", args=[exam.slug]))
        self.assertNotContains(course, "Quiz chronométré")
        self.assertContains(self.client.get(reverse("germanprep:lesson_detail", args=[exam.slug, lesson.pk])), lesson.practice_prompt)
        self.client.force_login(self.staff)
        quiz = reverse("germanprep:take_practice_test", args=[exam.pk])
        self.assertRedirects(self.client.post(quiz), reverse("germanprep:exam_learning_path", args=[exam.slug]))
        self.assertFalse(GermanTestSession.objects.filter(exam=exam).exists())
