from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from formations.models import Categorie, Chapitre, Formation, Lecon, Progression
from social_studio.models import Channel, EditorialBrief, SocialPost, Stage

from .models import MonthlyGoal


class MonthlyGoalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(username="member")
        cls.other = get_user_model().objects.create_user(username="other")

    def setUp(self):
        self.url = reverse("dashboard:monthly_goal")
        self.now = datetime(2026, 1, 25, 12, tzinfo=UTC)
        clock = patch("dashboard.monthly.timezone.now", return_value=self.now)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def test_dashboard_links_to_private_monthly_goal(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.client.force_login(self.user)
        for entry_point in ("dashboard:index", "formations:mon_dashboard", "social_studio:index"):
            with self.subTest(entry_point=entry_point):
                self.assertContains(self.client.get(reverse(entry_point)), f'href="{self.url}"')
        response = self.client.get(self.url, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(response, "Set my goal")
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertFalse(MonthlyGoal.objects.exists())

    def test_goal_rolls_over_and_stale_form_does_not_write(self):
        self.client.force_login(self.user)
        data = {"month": "2026-01-01", "activity": MonthlyGoal.Activity.LESSONS, "target": 4}
        self.assertRedirects(self.client.post(self.url, data), self.url)
        self.assertRedirects(self.client.post(self.url, {**data, "target": 5}), self.url)
        self.assertEqual(MonthlyGoal.objects.get().target, 5)
        self.assertEqual(
            self.client.post(self.url, {**data, "target": 101}).context["current"]["goal"].target,
            5,
        )

        self.clock.return_value = datetime(2026, 1, 31, 23, tzinfo=UTC)
        response = self.client.post(self.url, data)
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, 'value="2026-02-01"', status_code=409)
        self.assertEqual(MonthlyGoal.objects.count(), 1)
        response = self.client.get(self.url)
        self.assertIsNone(response.context["current"])
        self.assertEqual(response.context["form"].initial["target"], 5)
        self.assertEqual(response.context["history"][0]["goal"].month, date(2026, 1, 1))

    def test_finishing_a_lesson_again_keeps_its_original_month(self):
        self.client.force_login(self.user)
        category = Categorie.objects.create(nom="Pratique")
        course = Formation.objects.create(titre="Atelier", categorie=category, is_published=True)
        chapter = Chapitre.objects.create(formation=course, titre="Premier chapitre")
        lesson = Lecon.objects.create(chapitre=chapter, titre="Première leçon", is_free=True)
        lesson_url = reverse("formations:lecteur", args=[course.slug, lesson.pk])
        self.client.post(lesson_url, {"complete": "1"})
        self.client.post(self.url, {"month": "2026-01-01", "activity": MonthlyGoal.Activity.LESSONS, "target": 1})
        response = self.client.get(self.url)
        self.assertEqual(response.context["current"]["total"], 1)
        self.assertTrue(response.context["current"]["reached"])
        self.assertContains(response, f'href="{reverse("formations:mon_dashboard")}"')

        self.clock.return_value = datetime(2026, 2, 7, 12, tzinfo=UTC)
        self.client.post(lesson_url, {"complete": "1"})
        self.assertEqual(Progression.objects.get(utilisateur=self.user).date_completion, self.now)
        self.client.post(self.url, {"month": "2026-02-01", "activity": MonthlyGoal.Activity.LESSONS, "target": 2})
        response = self.client.get(self.url)
        self.assertEqual(response.context["current"]["total"], 0)
        self.assertEqual(response.context["history"][0]["total"], 1)

    def test_social_counts_only_my_published_posts_in_the_local_month(self):
        brief = EditorialBrief.objects.create(owner=self.user, title="Ma campagne")
        other_brief = EditorialBrief.objects.create(owner=self.other, title="Campagne privée")
        first_moment = datetime(2025, 12, 31, 23, tzinfo=UTC)
        SocialPost.objects.create(brief=brief, channel=Channel.FACEBOOK, stage=Stage.PUBLISHED, published_at=first_moment)
        SocialPost.objects.create(
            brief=brief, channel=Channel.INSTAGRAM, stage=Stage.PUBLISHED,
            published_at=first_moment - timedelta(seconds=1),
        )
        SocialPost.objects.create(brief=brief, channel=Channel.LINKEDIN, stage=Stage.PLANNED, scheduled_at=self.now)
        SocialPost.objects.create(brief=other_brief, channel=Channel.FACEBOOK, stage=Stage.PUBLISHED, published_at=first_moment)
        self.client.force_login(self.user)
        self.client.post(self.url, {"month": "2026-01-01", "activity": MonthlyGoal.Activity.PUBLICATIONS, "target": 2})
        response = self.client.get(self.url)
        self.assertEqual(response.context["current"]["total"], 1)
        self.assertContains(response, f'href="{reverse("social_studio:index")}"')
