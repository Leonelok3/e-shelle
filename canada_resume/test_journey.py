import json
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.http import JsonResponse
from django.test import TestCase, RequestFactory, override_settings
from django.urls import reverse
from django.utils import timezone
from .models import ImmigrationJourney, ImmigrationAIUsage, LearningDraft, SavedCanadaOpportunity
from .assessment import QUESTIONS
from .ai_budget import ai_budget
from preparation_tests.models import Exam, CourseLesson, CourseExercise, ExamFormatResult, UserExerciseProgress
from jobs.models import CanadaJobOffer, CanadaScholarship, CanadaVisitorOpportunity


class JourneyTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='learner')
        self.other = get_user_model().objects.create_user(username='other')
        self.client.force_login(self.user)

    def create_journey(self):
        return ImmigrationJourney.objects.create(user=self.user)

    def test_onboarding_persists_and_dashboard_renders(self):
        response = self.client.post(reverse('canada_journey:onboarding'), {
            'goal': 'language', 'exam': 'tcf', 'working_level': 'A2',
            'target_level': 'B2', 'daily_minutes': 20})
        self.assertRedirects(response, reverse('canada_journey:assessment'))
        self.assertEqual(ImmigrationJourney.objects.get(user=self.user).daily_minutes, 20)
        self.assertEqual(self.client.get(reverse('canada_journey:dashboard')).status_code, 200)
        self.assertEqual(self.client.get(reverse('canada_journey:dossier')).status_code, 200)

    def test_invalid_target_does_not_create_profile(self):
        self.client.post(reverse('canada_journey:onboarding'), {
            'goal': 'language', 'exam': 'tcf', 'working_level': 'B2',
            'target_level': 'A1', 'daily_minutes': 20})
        self.assertFalse(ImmigrationJourney.objects.exists())

    def test_tef_project_uses_its_own_checklist_and_progress(self):
        journey = ImmigrationJourney.objects.create(user=self.user, goal="language", exam="tef", checklist={"language": True})
        exam = Exam.objects.create(code="tef", name="TEF", language="fr")
        lesson = CourseLesson.objects.create(exam=exam, section="co", level="A2", title="Écoute", slug="ecoute", is_published=True)
        exercise = CourseExercise.objects.create(lesson=lesson, title="Exercice", is_active=True)
        UserExerciseProgress.objects.create(user=self.user, lesson=lesson, exercise=exercise, attempts=1, is_completed=True)
        ExamFormatResult.objects.create(user=self.user, exam_code="tef", level="A2", co_total=10, co_pct=70)
        ExamFormatResult.objects.create(user=self.user, exam_code="tcf", level="A2", co_total=10, co_pct=90)
        response = self.client.get(reverse("canada_journey:dashboard"))
        self.assertContains(response, "Ma progression par compétence")
        self.assertEqual(response.context["skills"][1]["completed"], 1)
        self.assertEqual([attempt["percent"] for attempt in response.context["skills"][1]["mock_history"]], [70])
        language = response.context["checklist"][0]
        self.assertEqual(language["url"], reverse("preparation_tests:tef_hub"))
        self.assertFalse(language["done"])
        result_form = {"exam": "tef", "date": timezone.localdate().isoformat(), "co": 250, "ce": 300, "eo": 400, "ee": 350}
        self.assertRedirects(self.client.post(reverse("canada_journey:save_exam_results"), result_form), reverse("canada_journey:dossier"))
        journey.refresh_from_db()
        self.assertEqual(journey.exam_results["tef"]["co"], 250)
        self.client.post(reverse("canada_journey:save_exam_results"), {**result_form, "exam": "tcf", "co": 999})
        journey.refresh_from_db()
        self.assertEqual(journey.exam_results["tef"]["co"], 250)

    def test_opportunity_tracking_preserves_choices_and_is_private(self):
        ImmigrationJourney.objects.create(user=self.user, goal="work")
        date = timezone.localdate() + timedelta(days=3)
        link = "https://www.guichetemplois.gc.ca/example"
        job = CanadaJobOffer.objects.create(ref_nr="emploi", title="Offre à suivre", company="Employeur", deadline=date.isoformat(), url_apply=link)
        CanadaJobOffer.objects.create(ref_nr="international", title="Offre internationale confirmée",
                                      company="Employeur", url_apply=link, international_recruitment=True)
        filtered = self.client.get(reverse("jobs:canada_jobs"), {"international": "1"})
        self.assertContains(filtered, "Offre internationale confirmée")
        self.assertNotContains(filtered, job.title)
        scholarship = CanadaScholarship.objects.create(ref_nr="bourse", title="Ma bourse", provider="École", url_apply=link)
        event = CanadaVisitorOpportunity.objects.create(ref_nr="evenement", title="Mon événement", organizer="Hôte", url_apply=link)
        for kind, source in [("job", job), ("scholarship", scholarship), ("event", event)]:
            save = reverse("canada_journey:save_opportunity", args=[kind, source.pk])
            self.assertEqual(self.client.post(save).status_code, 302)
        self.assertEqual(SavedCanadaOpportunity.objects.count(), 3)
        row = SavedCanadaOpportunity.objects.get(kind="job")
        update = reverse("canada_journey:update_opportunity", args=[row.pk])
        self.client.post(update, {"status": "saved", "remind": "on"})
        self.client.post(reverse("canada_journey:save_opportunity", args=["job", job.pk]))
        self.assertContains(self.client.get(reverse("canada_journey:dashboard")), "Offre à suivre")
        self.assertContains(self.client.get(reverse("canada_journey:opportunities")), reverse("canada_resume:generate_for_offer", args=[job.pk]))
        self.client.post(update, {"status": "applied", "remind": "on"})
        self.assertNotContains(self.client.get(reverse("canada_journey:dashboard")), "Offre à suivre")
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(update, {"status": "closed"}).status_code, 404)
        self.assertNotContains(self.client.get(reverse("canada_journey:opportunities")), job.title)

    def test_assessment_is_scored_on_server_and_applied_separately(self):
        journey = self.create_journey()
        answers = {key: str(correct) for key, _, _, correct, _ in QUESTIONS}
        answers['suggested_level'] = 'C2'
        response = self.client.post(reverse('canada_journey:assessment'), answers)
        self.assertEqual(response.status_code, 200)
        journey.refresh_from_db()
        self.assertEqual(journey.assessment['suggested_level'], 'B2')
        self.assertEqual(journey.working_level, 'A2')
        self.client.post(reverse('canada_journey:apply_assessment'))
        journey.refresh_from_db()
        self.assertEqual(journey.working_level, 'B2')

    def test_checklist_is_private_and_rejects_unknown_tasks(self):
        journey = self.create_journey()
        other = ImmigrationJourney.objects.create(user=self.other)
        self.client.post(reverse('canada_journey:checklist_update'), {'task': 'cv', 'done': '1'})
        self.client.post(reverse('canada_journey:checklist_update'), {'task': 'unexpected', 'done': '1'})
        journey.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(journey.checklist, {'cv': True})
        self.assertEqual(other.checklist, {})

    def test_drafts_are_private_and_validate_content(self):
        exam = Exam.objects.create(code='tcf', name='TCF', language='fr')
        lesson = CourseLesson.objects.create(exam=exam, section='ee', level='A2',
            title='Writing', slug='writing', is_published=True)
        exercise = CourseExercise.objects.create(lesson=lesson, title='Essay', is_active=True)
        url = reverse('canada_journey:draft', args=[exercise.pk])
        response = self.client.post(url, json.dumps({'text': 'Mon brouillon'}), content_type='application/json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(url).json()['text'], 'Mon brouillon')
        self.assertEqual(self.client.post(url, json.dumps({'text': 'x' * 15001}), content_type='application/json').status_code, 400)
        self.client.force_login(self.other)
        self.assertFalse(self.client.get(url).json()['exists'])
        self.assertEqual(LearningDraft.objects.get(user=self.user).text, 'Mon brouillon')

    @override_settings(IMMIGRATION97_DAILY_AI_LIMIT=2)
    def test_quota_persists_across_requests_and_invalid_input_is_refunded(self):
        factory = RequestFactory()
        def call(status=200):
            request = factory.post('/')
            request.user = self.user
            return ai_budget(lambda request: JsonResponse({}, status=status))(request)
        self.assertEqual(call(400).status_code, 400)
        self.assertEqual(ImmigrationAIUsage.objects.get(user=self.user).attempts, 0)
        self.assertEqual(call().status_code, 200)
        self.assertEqual(call().status_code, 200)
        self.assertEqual(call().status_code, 429)

    def test_mutations_require_csrf(self):
        from django.test import Client
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(reverse('canada_journey:checklist_update'), {'task': 'cv'}).status_code, 403)
