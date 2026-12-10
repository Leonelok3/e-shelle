from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import GermanExam, GermanExamGoal, GermanLesson, GermanLessonProgress, GermanMockAttempt
from .osd_mock import MOCKS
from .study_plan import weekly_schedule


class ExamPreparationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user(username="mock-owner", is_staff=True)
        cls.other = users.create_user(username="mock-other")
        cls.b1, _ = GermanExam.objects.get_or_create(
            slug="osd-b1", defaults={"title": "ÖSD Zertifikat B1", "level": "B1", "exam_type": "OSD"},
        )
        cls.b2, _ = GermanExam.objects.get_or_create(
            slug="osd-b2", defaults={"title": "ÖSD Zertifikat B2", "level": "B2", "exam_type": "OSD"},
        )
        cls.lesson = GermanLesson.objects.create(exam=cls.b1, title="Lecture privée", order=1, skill="LESEN", content="Lecture")
        cls.next_lesson = GermanLesson.objects.create(exam=cls.b1, title="Écoute privée", order=2, skill="HOREN", content="Écoute")

    def start(self, exam, section):
        self.client.force_login(self.owner)
        start = reverse("germanprep:mock_start", args=[exam.slug, section])
        response = self.client.post(start)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/examen-blanc/tentative/", response.url)
        return response.url

    def test_main_pages_link_to_the_plan_and_mock(self):
        plan = reverse("germanprep:my_exam")
        mock = reverse("germanprep:mock_home", args=[self.b1.slug])
        for view, args in (
            ("home", ()), ("exam_hub", ()), ("exam_detail", (self.b1.slug,)),
            ("exam_learning_path", (self.b1.slug,)),
        ):
            with self.subTest(view=view):
                response = self.client.get(reverse(f"germanprep:{view}", args=args))
                self.assertContains(response, plan)
                self.assertContains(response, mock)
        anonymous = self.client.get(mock)
        self.assertContains(anonymous, "Se connecter pour commencer")
        self.assertContains(anonymous, "Lesen · Lecture")

    def test_plan_resumes_last_opened_lesson_and_tracks_completion(self):
        self.client.force_login(self.owner)
        plan_url = reverse("germanprep:my_exam")
        self.assertContains(self.client.get(plan_url + "?examen=osd-b1"), "Créer mon planning")
        self.client.post(plan_url, {
            "exam": self.b1.pk, "exam_date": (timezone.localdate() - timedelta(days=1)).isoformat(),
        })
        self.assertFalse(GermanExamGoal.objects.exists())
        response = self.client.post(plan_url, {
            "exam": self.b1.pk, "exam_date": (timezone.localdate() + timedelta(days=18)).isoformat(),
        })
        self.assertRedirects(response, plan_url)
        next_url = reverse("germanprep:lesson_detail", args=[self.b1.slug, self.next_lesson.pk])
        self.client.get(next_url)
        self.assertEqual(self.client.get(plan_url).context["resume"].pk, self.next_lesson.pk)
        complete = reverse("germanprep:complete_lesson", args=[self.b1.slug, self.next_lesson.pk])
        self.assertEqual(self.client.get(complete).status_code, 405)
        self.assertRedirects(self.client.post(complete), next_url)
        completion = GermanLessonProgress.objects.get(user=self.owner, lesson=self.next_lesson).completed_at
        self.client.post(complete)
        self.assertEqual(GermanLessonProgress.objects.get(user=self.owner, lesson=self.next_lesson).completed_at, completion)
        response = self.client.get(plan_url)
        self.assertContains(response, "Mon planning hebdomadaire")
        self.assertEqual(response.context["completed_count"], 1)
        scheduled = [lesson.pk for week in response.context["schedule"] for lesson in week["lessons"]]
        self.assertNotIn(self.next_lesson.pk, scheduled)
        self.client.force_login(self.other)
        self.assertIsNone(self.client.get(plan_url).context["goal"])

    def test_weekly_schedule_does_not_extend_a_week_to_a_faraway_exam(self):
        today = timezone.localdate()
        schedule = weekly_schedule(today, today + timedelta(days=90), [self.lesson] * 50, None)
        self.assertEqual(len(schedule), 8)
        self.assertTrue(all(len(week["lessons"]) <= 5 for week in schedule))
        self.assertTrue(all((week["end"] - week["start"]).days <= 6 for week in schedule))
        self.assertEqual(weekly_schedule(today, today, [], None)[0]["end"], today)

    def test_mock_autosave_resume_expiry_and_private_correction(self):
        self.client.force_login(self.other)
        denied = self.client.post(reverse("germanprep:mock_start", args=[self.b1.slug, "lecture"]))
        self.assertRedirects(denied, reverse("germany_opportunities:premium_pricing"), fetch_redirect_response=False)
        attempt_url = self.start(self.b1, "lecture")
        self.assertEqual(attempt_url, self.start(self.b1, "lecture"))
        page = self.client.get(attempt_url)
        self.assertContains(page, "data-deadline")
        self.assertNotContains(page, "Réponse attendue")
        answer = next(key for key, text, _ in page.context["blocks"][0]["questions"][0]["options"] if text == "Von ihrer Nachbarin.")
        staged = self.client.post(attempt_url, {"action": "save", "q1": answer, "q900": "a", "q2": "forged"})
        self.assertEqual(staged.json(), {"saved": True})
        attempt = GermanMockAttempt.objects.get(user=self.owner)
        self.assertEqual(attempt.answers, {"q1": answer})
        self.assertContains(self.client.get(attempt_url), f'name="q1" value="{answer}" checked')
        GermanMockAttempt.objects.filter(pk=attempt.pk).update(started_at=timezone.now() - timedelta(hours=2))
        self.assertEqual(self.client.post(attempt_url, {"action": "save", "q1": "c"}).status_code, 409)
        self.client.post(attempt_url, {"action": "finish"})
        attempt.refresh_from_db()
        self.assertEqual((attempt.points, attempt.question_count), (1, 30))
        self.assertEqual(attempt.answers, {"q1": answer})
        self.assertContains(self.client.get(attempt_url), "Réponse attendue", count=30)
        report = self.client.get(reverse("germanprep:exam_skills", args=[self.b1.slug]))
        self.assertContains(report, "1/30")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(attempt_url).status_code, 404)
        self.assertEqual(self.client.post(attempt_url, {"action": "finish"}).status_code, 404)

    def test_b2_listening_and_oral_and_writing_rubric(self):
        listening = self.start(self.b2, "ecoute")
        page = self.client.get(listening)
        self.assertContains(page, "audio/german/osd-edition-1/b2-1.mp3")
        self.assertNotContains(page, "Moderatorin: Die Stadt Wiesenburg")
        oral = self.start(self.b2, "oral")
        page = self.client.get(oral)
        self.assertContains(page, "data-mock-recorder")
        self.assertContains(page, "restaurant-demo.jpeg")
        self.assertContains(page, "Bildbesprechung")
        writing = self.start(self.b2, "ecrit")
        self.client.post(writing, {"action": "finish", "task1": "Sehr geehrte Damen und Herren."})
        self.assertContains(self.client.get(writing), "Grille d’autoévaluation")
        self.client.post(writing, {"action": "assess", "task": "2", "structure": "0", "words": "1", "language": "3"})
        logged = GermanMockAttempt.objects.get(user=self.owner, exam=self.b2, skill="SCHREIBEN")
        self.assertEqual(logged.assessment["structure"], "0")
        self.assertIsNone(logged.points)
        self.assertContains(self.client.get(writing), "Réorganise tes arguments")

    def test_mock_coverage_matches_the_expected_sections(self):
        self.assertEqual([sum(len(block.questions) for block in section.blocks) for section in MOCKS["osd-b1"]], [30, 30, 0, 0])
        self.assertEqual([sum(len(block.questions) for block in section.blocks) for section in MOCKS["osd-b2"]], [20, 20, 0, 0])
