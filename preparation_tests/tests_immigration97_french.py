from io import StringIO
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Asset, CourseExercise, CourseLesson, Exam, MockExamResult
from .services.canada_french_bank import LESSON_PREFIX, LEVELS
from .views_level_mock import _get_level_data


@override_settings(ALLOWED_HOSTS=["e-shelle.com"])
class Immigration97CurriculumTests(TestCase):
    def setUp(self):
        self.media = self.enterContext(TemporaryDirectory())
        self.enterContext(override_settings(MEDIA_ROOT=self.media))
        self.user = get_user_model().objects.create_user(username="canada-learner")
        self.client.force_login(self.user)
        self.exam = Exam.objects.create(code="tcf", name="TCF Canada", language="fr")

    def publish(self):
        output = StringIO()
        call_command("import_immigration97_french", apply=True, stdout=output)
        return output.getvalue()

    def test_import_adds_material_and_backfills_linked_prompts_once(self):
        lesson = CourseLesson.objects.create(
            exam=self.exam, title="Écrire au centre", slug="legacy-ee", level="A1", section="ee",
            content_html="<div class='ee-instructions'><strong>Consigne :</strong> Écrivez au centre.</div>",
        )
        call_command("import_immigration97_french", stdout=StringIO())
        self.assertFalse(lesson.exercises.exists())
        self.assertIn("60 nouvelles leçons, 164 nouveaux exercices et 1 sujets existants", self.publish())
        self.assertIn("0 nouvelles leçons, 0 nouveaux exercices et 0 sujets existants", self.publish())
        self.assertEqual(lesson.exercises.get().question_text, "Écrivez au centre.")
        self.assertTrue(lesson.exams.filter(pk=self.exam.pk).exists())
        curriculum = CourseExercise.objects.filter(lesson__slug__startswith=LESSON_PREFIX)
        self.assertEqual(curriculum.count(), 164)
        self.assertEqual(Asset.objects.count(), 18)
        for audio in Asset.objects.all():
            self.assertGreater(audio.file.size, 1000)

        exercise = curriculum.filter(audio__isnull=False).first()
        audio = exercise.audio
        new_path = audio.file.name
        audio.file.delete(save=False)
        audio.file = new_path.replace("assets/eshelle-canada-fr/", "assets/immigration97-fr/")
        audio.save(update_fields=["file"])
        call_command("import_immigration97_french", rebrand_audio=True, stdout=StringIO())
        audio.refresh_from_db()
        exercise.refresh_from_db()
        self.assertEqual(audio.file.name, new_path)
        self.assertGreater(audio.file.size, 1000)
        self.assertEqual(exercise.audio_id, audio.pk)
        self.assertEqual(Asset.objects.count(), 18)

    def test_new_lessons_open_from_the_existing_course_lists(self):
        self.publish()
        host = {"HTTP_HOST": "e-shelle.com", "secure": True}
        for skill in ("co", "ce", "eo", "ee"):
            with self.subTest(skill=skill):
                url = reverse(f"preparation_tests:{skill}_by_level", args=["A1"])
                response = self.client.get(url, **host)
                self.assertEqual(response.status_code, 200)
                lesson = response.context["lessons"][0]
                self.assertTrue(lesson.slug.startswith(LESSON_PREFIX))
                url = reverse("preparation_tests:lesson_session", args=["CECR", skill, lesson.pk])
                response = self.client.get(url, **host)
                self.assertEqual(response.status_code, 200)
                exercise = lesson.exercises.order_by("order").first()
                self.assertContains(response, exercise.question_text)
                if skill == "co":
                    self.assertContains(response, exercise.audio_url)
                    self.assertContains(response, "<audio src=", count=1)
                    self.assertContains(response, "Afficher la transcription après mon écoute", count=1)
                    self.assertContains(response, 'class="pt-listening-explanation" hidden', count=5)
                if skill == "ce":
                    self.assertContains(response, exercise.document_text)

    def test_each_level_has_all_skills_and_the_public_exam_records_its_score(self):
        self.publish()
        for level in LEVELS:
            with self.subTest(level=level):
                data = _get_level_data(level, series=True)
                self.assertEqual(len(data["co_exercises"]), 5)
                self.assertEqual(len(data["ce_exercises"]), 5)
                self.assertEqual(len(data["eo_items"]), 2)
                self.assertIsNotNone(data["ee_exercise"])

        host = {"HTTP_HOST": "e-shelle.com", "secure": True}
        hub = self.client.get(reverse("preparation_tests:level_mock_hub"), **host)
        self.assertContains(hub, "?serie=canada", count=6)
        for level in ("A1", "C2"):
            url = reverse("preparation_tests:level_mock_exam", args=[level]) + "?serie=immigration97"
            with patch("preparation_tests.views.check_user_has_french_premium", return_value=True):
                response = self.client.get(url, **host)
                self.assertContains(response, "<audio controls", count=1)
                self.assertContains(response, "Document à lire", count=1)
                self.assertNotContains(response, response.context["co_exercises"][0].document_text)
                payload = {"eo_exercise_ids": [item["exercise"].pk for item in response.context["eo_items"]],
                           "ee_exercise_id": response.context["ee_exercise"].pk}
                for skill in ("ce", "co"):
                    exercises = response.context[f"{skill}_exercises"]
                    payload[f"{skill}_exercise_ids"] = [ex.pk for ex in exercises]
                    payload.update({f"{skill}_{ex.pk}": ex.correct_option for ex in exercises})
                result = self.client.post(url, payload, **host)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.context["score_global"], 100)
            self.assertContains(result, "Réécouter les documents et lire les transcriptions")
            self.assertTrue(MockExamResult.objects.filter(user=self.user, level=level, score_global=100).exists())
