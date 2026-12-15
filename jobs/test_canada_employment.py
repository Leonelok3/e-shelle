from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from canada_resume.models import CanadaCVProfile, SavedCanadaOpportunity
from canada_resume.opportunities import upcoming_opportunities
from .models import CanadaJobOffer


@override_settings(ALLOWED_HOSTS=["e-shelle.com"])
class CanadaEmploymentTests(TestCase):
    def setUp(self):
        self.host = {"secure": True, "HTTP_HOST": "e-shelle.com"}
        self.user = get_user_model().objects.create_user(username="canada-candidate")
        self.offer = self.job("new", "Gatineau", "Québec", "fr", timezone.localdate())

    def job(self, ref, city, province, language, posted):
        return CanadaJobOffer.objects.create(
            ref_nr=ref, title="Technicien", company="Atelier", city=city, province=province,
            url_apply=f"https://www.jobbank.gc.ca/jobsearch/jobposting/{ref}", work_language=language,
            source_posted_date=posted,
        )

    def test_free_local_search_with_radius_language_and_publication_date(self):
        self.job("old", "Gatineau", "Québec", "fr", timezone.localdate() - timedelta(days=15))
        self.job("english", "Ottawa", "Ontario", "en", timezone.localdate())
        self.job("far", "Toronto", "Ontario", "fr", timezone.localdate())
        response = self.client.get(reverse("jobs:canada_jobs"), {
            "mode": "canada", "city": "Ottawa", "province": "Ontario", "radius": "25",
            "recent": "7", "language": "fr", "authorization": "yes",
        }, **self.host)
        self.assertEqual([offer.pk for offer in response.context["offres"]], [self.offer.pk])
        self.assertContains(response, self.offer.url_apply)

    def test_filtered_pagination_and_sign_in_return_to_selected_offer(self):
        for i in range(24):
            self.job(str(i), "Gatineau", "Québec", "fr", timezone.localdate())
        url = reverse("jobs:canada_jobs") + "?mode=canada&city=Gatineau"
        first = self.client.get(url, **self.host)
        self.assertContains(first, "city=Gatineau&amp;page=2#canada-results")
        second = self.client.get(url + "&page=2", **self.host)
        self.assertEqual(second.context["total_offers"], 25)
        self.assertEqual(list(second.context["offres"]), [self.offer])
        self.assertContains(second, f"city%3DGatineau%26page%3D2%23offre-{self.offer.pk}")
        self.assertContains(second, f'id="offre-{self.offer.pk}"')
        candidate = get_user_model().objects.create_user(username="returning-candidate", password="test-only-password")
        target = f"{url}&page=2#offre-{self.offer.pk}"
        login = self.client.post(reverse("accounts:login"), {
            "username": candidate.username, "password": "test-only-password", "next": target,
        }, **self.host)
        self.assertEqual(login.url, target)
        self.assertContains(self.client.get(login.url, **self.host), "Enregistrer dans mon suivi")

    def test_resume_opens_the_tracked_application_and_sets_a_follow_up(self):
        self.client.force_login(self.user)
        CanadaCVProfile.objects.create(user=self.user, first_name="Sarah", last_name="Martin")
        generate = reverse("canada_resume:generate_for_offer", args=[self.offer.pk])
        with patch("canada_resume.views._call_ai_generate_canada", return_value=("<p>CV</p>", "Lettre")):
            response = self.client.post(generate, {"language": "en"}, **self.host, follow=True)
        self.assertContains(response, "I would like to apply")
        row = SavedCanadaOpportunity.objects.get(user=self.user, source_id=self.offer.pk)
        follow_up = timezone.localdate() + timedelta(days=1)
        update = reverse("canada_journey:update_opportunity", args=[row.pk])
        self.client.post(update, {"status": "interview", "follow_up_on": follow_up.isoformat()}, **self.host)
        row.refresh_from_db()
        self.assertEqual(row.status, "interview")
        self.assertEqual(row.follow_up_on, follow_up)
        self.assertIn(row, upcoming_opportunities(self.user))

    def test_general_job_bank_import_does_not_require_an_lmia(self):
        search = ("Job Bank technician December 3, 2026 Local Employer Location Ottawa (ON) "
                  "Salary $25.00 per hour Job Bank Job number: 12345")
        target = "jobs.management.commands.fetch_canada_jobs"
        with patch(f"{target}._fetch_jobbank_page", return_value=search) as fetch, patch(
            f"{target}._fetch_guichet_detail_metadata",
            return_value={"work_language": "en", "international_recruitment": False},
        ), patch("jobs.canada_validation.check_offer", return_value=("active", "", None)):
            call_command("fetch_canada_jobs", local_only=True, pages=1, stdout=StringIO())
        fetch.assert_called_once_with(1, local=True)
        imported = CanadaJobOffer.objects.get(title="technician")
        self.assertEqual(imported.work_language, "en")
        self.assertFalse(imported.international_recruitment)
        self.assertEqual(imported.lmia_status, "Non précisé")
