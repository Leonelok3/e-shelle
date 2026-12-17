from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import CreatorBrand, CreatorContent, CreatorMembership, CreatorResult, CreatorSeries, CreatorUsage, SocialPost


SERIES = {
    "connection": "Show how three micro-habits build an organised creative week.",
    "contents": [
        {"day": day, "title": f"Habit {day}", "objective": "Help creators plan their week", "hook": "Start with ten minutes.",
         "cta": "Try it tomorrow."}
        for day in (1, 4, 7)
    ],
}
SCRIPT = {
    "spoken": "Start by writing down one task for tomorrow.",
    "caption": "One creative habit to try this week.",
    "cta": "Share your next task.",
    "edit": "Cut to the notebook as the task appears.",
    "scenes": [
        {"seconds": 8, "visual": "Show a notebook", "overlay": "One task", "prompt": "Overhead shot of a paper notebook"},
        {"seconds": 12, "visual": "Write a task", "overlay": "Try it tomorrow", "prompt": ""},
    ],
}
BRAND = {
    "niche": "Organisation", "tone": "Direct", "audience": "Independent illustrators", "language": "en",
    "examples": "A short tip. Contact person@example.test or +237 698 000 111.", "exclusions": "Financial guarantees",
    "channel": "instagram", "format": "faceless",
}


def url(name, pk=None):
    return reverse("social_studio:creator_" + name, args=[pk] if pk is not None else [])


def content_fields(piece, action, **updates):
    data = {key: getattr(piece, key) for key in ("title", "objective", "hook", "cta", "format", "revision")}
    if piece.script:
        for key in ("spoken", "caption", "edit", "cta"):
            data["script_cta" if key == "cta" else key] = piece.script[key]
        for index, scene in enumerate(piece.script["scenes"]):
            data.update({f"{key}_{index}": value for key, value in scene.items()})
    return {**data, "action": action, **updates}


@override_settings(CREATOR_STUDIO_ENABLED=True)
class CreatorStudioTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user(username="studio-owner")
        cls.other = users.create_user(username="studio-other")
        cls.membership = CreatorMembership.objects.create(user=cls.owner, status="approved", monthly_quota=12)

    def setUp(self):
        self.client.force_login(self.owner)

    def new_series(self):
        return self.client.post(url("new"), {
            "title": "A small creative week", "brief": "Show three habits. token=private-value", "minutes": 90,
            "starts_on": timezone.localdate().isoformat(), "channel": "instagram", "format": "faceless",
        })

    @override_settings(CREATOR_STUDIO_ENABLED=False)
    def test_feature_is_disabled(self):
        self.assertEqual(self.client.get(url("home")).status_code, 404)
        self.assertEqual(self.client.post(url("new")).status_code, 404)
        self.assertEqual(self.client.get(url("partner")).status_code, 404)
        self.assertNotContains(self.client.get(reverse("dashboard:index")), f'href="{url("home")}"')

    def test_navigation_reaches_studio_without_requiring_membership(self):
        self.client.force_login(self.other)
        link = f'href="{url("home")}"'
        for view in ("dashboard:index", "social_studio:index", "adgen:dashboard"):
            with self.subTest(view=view):
                self.assertContains(self.client.get(reverse(view)), link)
        self.assertContains(self.client.get(url("home")), "Devenir créateur partenaire")
        self.client.logout()
        self.assertNotContains(self.client.get(reverse("home")), link)

    def test_free_access_application_and_suspension(self):
        self.assertContains(self.client.get(url("home")), "0 / 12")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url("brand")).status_code, 403)
        self.client.post(url("home"))
        application = CreatorMembership.objects.get(user=self.other)
        self.assertEqual(application.status, "applied")
        application.status = "suspended"
        application.save()
        self.client.post(url("home"))
        self.assertEqual(self.client.get(url("new")).status_code, 403)
        application.refresh_from_db()
        self.assertEqual(application.status, "suspended")

    @patch("social_studio.creator_ai.call_openai_json")
    @override_settings(LANGUAGES=[("fr", "Français"), ("en", "English")])
    def test_profile_to_script_draft_export_results_and_next_test(self, llm):
        self.assertEqual(self.client.post(url("brand"), BRAND).status_code, 302)
        self.assertContains(self.client.get(url("brand"), headers={"Accept-Language": "fr"}), "Langue des contenus")
        self.client.post(reverse("set_language"), {"language": "en", "next": url("brand")})
        self.assertContains(self.client.get(url("brand")), "Content language")
        llm.return_value = SERIES
        response = self.new_series()
        self.assertEqual(response.status_code, 302)
        series = CreatorSeries.objects.get()
        self.assertEqual(series.language, "en")
        self.assertIn("English", llm.call_args.args[0])
        self.assertNotIn("person@example.test", llm.call_args.args[1])
        self.assertNotIn("698", llm.call_args.args[1])
        self.assertNotIn("private-value", llm.call_args.args[1])
        response = self.client.get(url("series", series.pk))
        self.assertContains(response, "<time ", count=7)
        self.assertContains(response, "Proposed calendar")
        first, second, _ = series.contents.all()

        llm.return_value = SCRIPT
        for piece in (first, second):
            response = self.client.post(url("content", piece.pk), content_fields(piece, "script"))
            self.assertEqual(response.status_code, 302)
            piece.refresh_from_db()
        self.assertContains(self.client.get(url("content", first.pk)), "0–8 s")
        self.assertEqual(self.client.get(url("export", first.pk)).status_code, 404)

        llm.return_value = {"hook": "New hook only."}
        self.client.post(url("content", first.pk), content_fields(first, "hook", caption="My edited caption."))
        first.refresh_from_db()
        self.assertEqual(first.hook, "New hook only.")
        self.assertEqual(first.script["caption"], "My edited caption.")
        llm.return_value = {"scenes": [SCRIPT["scenes"][0]]}
        self.client.post(url("content", first.pk), content_fields(first, "scenes", spoken="My edited spoken script."))
        first.refresh_from_db()
        self.assertEqual(len(first.script["scenes"]), 1)
        self.assertEqual(first.script["spoken"], "My edited spoken script.")
        self.assertEqual(first.script["edit"], SCRIPT["edit"])
        stale = content_fields(first, "save", caption="Old tab content")
        self.client.post(url("content", first.pk), content_fields(first, "validate"))
        self.client.post(url("content", first.pk), stale)
        exported = self.client.get(url("export", first.pk))
        self.assertEqual(exported["Content-Type"], "text/markdown; charset=utf-8")
        self.assertIn("My edited spoken script.", exported.content.decode())
        self.assertIn("CapCut", exported.content.decode())
        self.assertNotIn("Old tab content", exported.content.decode())
        self.assertNotIn("E-Shelle", exported.content.decode())

        self.assertEqual(self.client.post(url("draft", first.pk)).status_code, 302)
        self.assertEqual(self.client.post(url("draft", first.pk)).status_code, 302)
        draft = SocialPost.objects.get()
        self.assertEqual((draft.stage, draft.brief.owner_id), ("draft", self.owner.pk))
        self.assertIsNone(draft.scheduled_at)
        self.assertIsNone(draft.published_at)
        self.assertIn("My edited caption.", draft.body)
        self.assertEqual(self.client.get(reverse("social_studio:brief", args=[series.brief_id])).status_code, 404)
        self.client.post(url("result", first.pk), {"days_observed": 7, "views": 100, "clicks": 3})
        self.client.post(url("result", second.pk), {"days_observed": 3, "views": 200, "clicks": 2})
        self.assertNotContains(self.client.get(url("content", first.pk)), "Hypothesis to test")
        self.client.post(url("result", second.pk), {"days_observed": 7, "views": 200, "clicks": 2})
        self.assertEqual(CreatorResult.objects.count(), 2)
        page = self.client.get(url("content", first.pk))
        self.assertContains(page, "Calculated")
        self.assertContains(page, "Hypothesis to test")
        self.assertContains(self.client.get(url("new")), "Make the call to action more specific.")

        CreatorMembership.objects.create(user=self.other, status="approved")
        self.client.force_login(self.other)
        for name, pk in (("content", first.pk), ("export", first.pk), ("series", series.pk)):
            self.assertEqual(self.client.get(url(name, pk)).status_code, 404)
        self.assertEqual(self.client.post(url("draft", first.pk)).status_code, 404)
        self.assertEqual(self.client.post(url("result", first.pk)).status_code, 404)
        self.client.force_login(self.owner)
        self.client.post(url("brand"), {"action": "delete"})
        self.assertFalse(CreatorBrand.objects.exists())
        self.assertEqual(self.client.get(url("export", first.pk)).status_code, 200)

    @patch("social_studio.creator_ai.call_openai_json")
    def test_invalid_output_consumes_one_attempt_and_quota_blocks_new_calls(self, llm):
        self.membership.monthly_quota = 1
        self.membership.save(update_fields=["monthly_quota"])
        self.client.post(url("brand"), {**BRAND, "language": "fr"})
        llm.return_value = {"contents": [{"day": True}], "connection": "Incomplete"}
        self.assertEqual(self.new_series().status_code, 200)
        self.assertFalse(CreatorContent.objects.exists())
        self.assertIn("French", llm.call_args.args[0])
        self.assertEqual(self.new_series().status_code, 200)
        self.assertEqual(llm.call_count, 1)
        self.assertEqual(CreatorUsage.objects.get(membership=self.membership).attempts, 1)
