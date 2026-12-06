from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from business.models import BusinessProfile


@override_settings(SECURE_SSL_REDIRECT=False, OPENAI_API_KEY="")
class PublicChatTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="chat-test-owner")
        cls.plumber = BusinessProfile.objects.create(
            owner=cls.owner, name="Atelier Plomberie", name_en="Montréal Plumbing", description="Plombier à Montréal",
            module="services", country="Canada", city="Montréal", public_slug="test-montreal-plumber",
        )
        cls.restaurant = BusinessProfile.objects.create(
            owner=cls.owner, name="Restaurant témoin", module="resto", country="Cameroun", city="Bafoussam",
            public_slug="test-bafoussam-restaurant",
        )

    def send(self, message, language="fr", client=None):
        return (client or self.client).post(reverse("chat:send_message"), {"message": message},
                                            content_type="application/json", HTTP_ACCEPT_LANGUAGE=language)

    def test_navigation_in_both_languages_works_without_the_model(self):
        target = reverse("business:onboarding", query={"plan": "free"})
        signup = reverse("accounts:register", query={"next": target})
        for language, message, url in (
            ("fr", "Je veux créer ma fiche gratuite", signup),
            ("en", "I want to create my free business listing", signup),
            ("fr", "Où est le studio vidéo publicitaire ?", reverse("video_ads_landing")),
            ("en", "Where is the video studio?", reverse("video_ads_landing")),
            ("fr", "Où créer un flyer ?", reverse("adgen:dashboard")),
            ("en", "Open Social Studio", reverse("social_studio:index")),
        ):
            with self.subTest(message=message):
                result = self.send(message, language).json()
                self.assertTrue(result["redirect"])
                self.assertEqual(result["redirect_url"], url)
        self.client.force_login(self.owner)
        self.assertEqual(self.send("Créer ma fiche gratuite").json()["redirect_url"], target)

    def test_greeting_and_search_with_published_matches(self):
        for language, message in (("fr", "Bonjour"), ("en", "Hello")):
            result = self.send(message, language).json()
            self.assertFalse(result["redirect"])
            self.assertEqual(result["results"], [])
        with patch("e_shelle_ai.services.central_agent._client", side_effect=RuntimeError("Provider unavailable")):
            local = self.send("Je cherche un restaurant à Bafoussam").json()
            diaspora = self.send("I need a plumber in Montreal, Canada", "en").json()
        self.assertTrue(any(card["url"] == self.restaurant.get_absolute_url() for card in local["results"]))
        self.assertEqual([row["title"] for row in diaspora["results"]], ["Montréal Plumbing"])
        self.assertIn("country=CA", diaspora["redirect_url"])
        page = self.client.get(diaspora["redirect_url"], HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(page, "I need a plumber in Montreal, Canada")
        self.assertContains(page, 'value="CA" selected')

    def test_provider_error_keeps_the_visual_studio_route(self):
        with patch("e_shelle_ai.services.central_agent._client", side_effect=RuntimeError("Provider unavailable")), \
                patch("e_shelle_ai.services.central_agent.failed") as cooldown:
            result = self.send("Crée-moi une affiche pour mon commerce").json()
        cooldown.assert_called_once()
        self.assertEqual(result["module"], "adgen")
        self.assertEqual(result["redirect_url"], "/pub/")

    def test_history_survives_opening_a_followup_and_can_be_cleared(self):
        another_visitor = Client()
        self.send("Bonjour")
        self.send("Hello", "en", client=another_visitor)
        self.assertContains(self.client.get(reverse("chat:home", query={"q": "Trouver une offre"})), "Bonjour")
        self.assertEqual(self.client.post(reverse("chat:clear_session")).json(), {"status": "cleared"})
        self.assertFalse(self.client.get(reverse("chat:home")).context["messages"].exists())
        self.assertTrue(another_visitor.get(reverse("chat:home")).context["messages"].exists())

    def test_invalid_message_is_rejected(self):
        for body in ("[1]", "{", '{"message": 123}', '{"message": "hi", "business_id": "unknown"}'):
            self.assertEqual(self.client.post(reverse("chat:send_message"), body,
                                              content_type="application/json").status_code, 400)
