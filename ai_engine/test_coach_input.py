import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .coach_input import parse_coach_input


class CoachInputTests(SimpleTestCase):
    def test_history_keeps_only_valid_conversation_turns(self):
        parsed = parse_coach_input(json.dumps({
            "message": " Bonjour ",
            "history": [
                None, {"role": "system", "content": "Texte hors conversation"},
                {"role": "user", "content": "a" * 4500}, {"role": "assistant", "content": "Bienvenue"},
            ],
        }).encode())
        self.assertEqual(parsed["message"], "Bonjour")
        self.assertEqual([turn["role"] for turn in parsed["history"]], ["user", "assistant"])
        self.assertEqual(len(parsed["history"][0]["content"]), 4000)


class CoachEntryPointTests(TestCase):
    @patch("GermanPrepApp.views.check_user_has_paid_edu_subscription", return_value=True)
    def test_coaches_reject_a_malformed_message_without_calling_the_model(self, subscription):
        self.client.force_login(get_user_model().objects.create_user(username="coach-input-test"))
        for route in (
            "englishprep:ai_coach_api", "germanprep:ai_coach_api", "preparation_tests:ai_coach_api",
            "canada_resume:immigration_coach_api", "canada_resume:interview_simulation_api",
        ):
            with self.subTest(route=route):
                response = self.client.post(reverse(route), {"message": 123}, content_type="application/json")
                self.assertEqual(response.status_code, 400)
