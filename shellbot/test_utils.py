from unittest import TestCase

from app.utils import detect_language


class DetectLanguageTests(TestCase):
    def test_greeting_and_question_keep_the_customer_language(self):
        self.assertEqual(detect_language("Hi!", default="fr"), "en")
        self.assertEqual(detect_language("Quel est le prix ? Merci!", default="en"), "fr")
        self.assertEqual(detect_language("Rendez-vous?", default="en"), "fr")

    def test_ambiguous_message_keeps_the_configured_default(self):
        self.assertEqual(detect_language("Service?", default="en"), "en")
