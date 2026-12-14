from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import PrixMarche, QuestionAgentIA


class AgroAssistantTests(TestCase):
    def test_market_answer_uses_latest_matching_observation(self):
        today = timezone.localdate()
        for product, city, price, age in (
            ("Maïs", "Douala", 150, 4), ("Maïs", "Douala", 275, 2),
            ("Maïs", "Douala", 999, -1), ("Maïs", "Yaoundé", 849, 1),
        ):
            PrixMarche.objects.create(produit=product, ville=city, prix_moyen=price, date_releve=today - timedelta(days=age))
        response = self.client.post(reverse("agro:assistant_ia"), {
            "agent_type": "marche", "question": "Quel est le prix du mais à Douala ?",
        })
        question = response.context["question_active"]
        self.assertIn("275", question.reponse)
        self.assertIn(f"{today - timedelta(days=2):%d/%m/%Y}", question.reponse)
        self.assertNotIn("849", question.reponse)
        self.assertNotIn("999", question.reponse)

    def test_market_answer_requests_missing_location_and_rejects_an_unknown_agent(self):
        PrixMarche.objects.create(produit="Maïs", ville="Douala", prix_moyen=275, date_releve=timezone.localdate())
        url = reverse("agro:assistant_ia")
        response = self.client.post(url, {"agent_type": "marche", "question": "Combien coûte le maïs ?"})
        self.assertIn("Indiquez un produit et une ville", response.context["question_active"].reponse)
        self.assertRedirects(self.client.post(url, {"agent_type": "inconnu", "question": "Bonjour"}), url)
        self.assertEqual(QuestionAgentIA.objects.count(), 1)
