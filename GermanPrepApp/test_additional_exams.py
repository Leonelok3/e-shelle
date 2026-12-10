from importlib import import_module
from types import SimpleNamespace

from django.apps import apps
from django.db import connection
from django.test import TestCase
from django.urls import reverse

from .catalogue_v2 import ADDITIONAL_EXAMS
from .models import GermanExam, GermanLesson
from .onset_practice import TEXTS, _excerpt


seed = import_module("GermanPrepApp.migrations.0014_additional_exam_catalogue").add_additional_exams


class AdditionalExamsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed(apps, SimpleNamespace(connection=connection))

    def test_catalogue_has_eight_public_courses_and_preserves_them_on_reseed(self):
        slugs = [spec.slug for spec in ADDITIONAL_EXAMS]
        self.assertEqual(len(slugs), 8)
        self.assertEqual(GermanExam.objects.filter(slug__in=slugs).count(), 8)
        lessons = GermanLesson.objects.filter(exam__slug__in=slugs).count()
        seed(apps, SimpleNamespace(connection=connection))
        self.assertEqual(GermanLesson.objects.filter(exam__slug__in=slugs).count(), lessons)
        for exam in GermanExam.objects.filter(slug__in=slugs):
            with self.subTest(slug=exam.slug):
                course = self.client.get(reverse("germanprep:exam_learning_path", args=[exam.slug]))
                self.assertContains(course, exam.official_url)
                self.assertTrue(exam.lessons.exists())

    def test_filters_and_specialist_plans_follow_their_scope(self):
        hub = reverse("germanprep:exam_hub")
        placement = self.client.get(hub, {"examen": "ONSET", "objectif": "placement", "niveau": "B1"})
        self.assertContains(placement, reverse("germanprep:onset_practice", args=["A2"]))
        self.assertEqual(placement.context["exam_count"], 1)
        self.assertContains(self.client.get(hub, {"examen": "UNICERT", "niveau": "B2"}), "UNIcert® II")
        kde = GermanExam.objects.get(slug="kde-zurich")
        self.assertEqual(set(kde.lessons.values_list("skill", flat=True)), {"LESEN", "SCHREIBEN", "HOREN", "SPRECHEN"})
        self.assertTrue(kde.lessons.get(skill="LESEN").title.startswith("A2"))
        self.assertTrue(kde.lessons.get(skill="SPRECHEN").title.startswith("B1"))
        fsp = GermanExam.objects.get(slug="fsp-medecins")
        self.assertEqual(set(fsp.lessons.values_list("skill", flat=True)), {"SCHREIBEN", "SPRECHEN"})

    def test_onset_texts_are_corrected_without_an_account_or_cefr_grade(self):
        for level, (_, _, body, _) in TEXTS.items():
            with self.subTest(level=level):
                path = reverse("germanprep:onset_practice", args=[level])
                page = self.client.get(path)
                self.assertEqual(page.context["total"], 20)
                self.assertNotContains(page, "réponses justes")
                answers, _, _ = _excerpt(body, {})
                values = {part["field"]: part["answer"] for part in answers if "field" in part}
                values["gap1"] = "incorrect"
                result = self.client.post(path, values)
                self.assertContains(result, "19/20")
                self.assertContains(result, "Lacune 1")
        self.assertEqual(self.client.get(reverse("germanprep:onset_practice", args=["C2"])).status_code, 404)
