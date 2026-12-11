from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import ContactWhatsApp, ConversationWhatsApp, MessageWhatsApp


class InboxTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_user(username="operator", is_staff=True))
        self.url = reverse("whatsapp_agent:wa_inbox")
        self.conversation = ConversationWhatsApp.objects.create(
            contact=ContactWhatsApp.objects.create(numero="+237699112233"),
            dernier_message_apercu="Merci pour votre message",
            dernier_message_le=timezone.now(),
        )

    def test_search_finds_history_once_even_when_multiple_messages_match(self):
        MessageWhatsApp.objects.create(conversation=self.conversation, texte="Aide pour créer ma fiche")
        MessageWhatsApp.objects.create(conversation=self.conversation, texte="Comment créer ma fiche ?")

        response = self.client.get(self.url, {"q": "créer ma fiche"})

        self.assertEqual(list(response.context["conversations"]), [self.conversation])
        self.assertContains(response, "Aide pour créer ma fiche")

    def test_latest_conversation_is_first_and_empty_threads_are_last(self):
        older = ConversationWhatsApp.objects.create(
            contact=ContactWhatsApp.objects.create(numero="+237699112235"),
            dernier_message_le=self.conversation.dernier_message_le - timedelta(hours=1),
        )
        empty = ConversationWhatsApp.objects.create(
            contact=ContactWhatsApp.objects.create(numero="+237699112234"),
        )

        response = self.client.get(self.url)
        api_response = self.client.get(reverse("whatsapp_agent:wa_api_conversations"))

        self.assertEqual(list(response.context["conversations"]), [self.conversation, older, empty])
        self.assertEqual(
            [item["id"] for item in api_response.json()["conversations"]],
            [self.conversation.pk, older.pk, empty.pk],
        )

    def test_unmatched_search_explains_how_to_clear_filters(self):
        response = self.client.get(self.url, {"q": "résultat introuvable"})

        self.assertContains(response, "Afficher toutes les conversations")
        self.assertNotContains(response, "Aucune réponse reçue pour le moment.")
