from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import GermanyTravelPlan
from .travel_project import CAMEROON_STUDY, CAMEROON_VISAS, CONSULAR_PORTAL, SESSION_KEY


class GermanyTravelProjectTests(TestCase):
    def setUp(self):
        self.url = reverse("allemagne_travel_project")

    def test_all_six_routes_render_with_next_steps(self):
        for goal in ("ausbildung", "etudes", "emploi", "chancenkarte", "famille", "visite"):
            with self.subTest(goal=goal):
                response = self.client.get(self.url, {"objectif": goal})
                self.assertContains(response, "Mon projet Allemagne")
                self.assertEqual(response.context["goal"], goal)
                self.assertEqual(response.context["next_step"], response.context["steps"][0])
                if goal == "visite":
                    self.assertNotContains(response, CONSULAR_PORTAL)
                else:
                    self.assertContains(response, CONSULAR_PORTAL)

    def test_guest_can_keep_separate_checklists_and_see_local_links(self):
        response = self.client.post(self.url, {
            "objectif": "ausbildung", "residence": "CM", "etapes": ["offers", "forged"],
        }, follow=True)
        self.assertContains(response, CAMEROON_VISAS)
        self.assertContains(response, CAMEROON_STUDY)
        self.assertEqual(response.context["completed"], {"offers"})
        self.assertEqual(response.context["next_step"].key, "language")
        self.client.post(self.url, {"objectif": "etudes", "residence": "SN", "etapes": ["university"]})
        response = self.client.get(self.url)
        self.assertEqual(response.context["goal"], "etudes")
        self.assertNotContains(response, CAMEROON_VISAS)
        self.assertEqual(self.client.session[SESSION_KEY]["ausbildung"]["completed"], ["offers"])
        self.assertFalse(GermanyTravelPlan.objects.exists())

    def test_account_can_continue_guest_progress_and_clear_completed_steps(self):
        self.client.post(self.url, {"objectif": "emploi", "residence": "CM", "etapes": ["job"]})
        owner = get_user_model().objects.create_user(username="travel-owner")
        self.client.force_login(owner)
        preview = self.client.get(self.url)
        self.assertEqual(preview.context["completed"], {"job"})
        self.assertContains(preview, "Enregistrez vos étapes")

        saved = self.client.post(self.url, {"objectif": "emploi", "residence": "CM", "etapes": ["job"]}, follow=True)
        self.assertContains(saved, "Vous retrouverez les étapes enregistrées sur votre compte")
        self.client.post(self.url, {"objectif": "famille", "residence": "SN", "etapes": ["family"]})
        self.client.post(self.url, {"objectif": "emploi", "residence": "CM"})
        self.assertEqual(GermanyTravelPlan.objects.get(user=owner, goal="emploi").completed_steps, [])
        self.assertEqual(GermanyTravelPlan.objects.get(user=owner, goal="famille").completed_steps, ["family"])

        other = get_user_model().objects.create_user(username="travel-other")
        self.client.force_login(other)
        response = self.client.get(self.url, {"objectif": "famille"})
        self.assertEqual(response.context["completed"], set())

    def test_invalid_form_does_not_save(self):
        response = self.client.post(self.url, {"objectif": "unknown", "residence": "CM"})
        self.assertEqual(response.status_code, 400)
        response = self.client.post(self.url, {"objectif": "visite", "residence": "FR"})
        self.assertTrue(response.context["residence_form"].errors)
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_existing_entry_points_link_to_the_project(self):
        for name, query in (
            ("allemagne_hub", ""),
            ("germanprep:home", ""),
            ("germanprep:exam_hub", ""),
            ("germany_opportunities:catalogue", "?objectif=ausbildung"),
            ("allemagne_contrat_ausbildung", "?objectif=ausbildung"),
            ("allemagne_chancenkarte", "?objectif=chancenkarte"),
        ):
            with self.subTest(name=name):
                self.assertContains(self.client.get(reverse(name)), f'href="{self.url}{query}"')
