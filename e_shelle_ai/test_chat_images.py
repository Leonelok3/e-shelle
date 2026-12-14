import base64
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.files.storage import InMemoryStorage
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .models import AIConversation, AIMessage, AIQuota
from .services.openai_service import EshelleAIService
from .services.tools.image_generator import generate_image, image_model


class ChatImageTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="chat-image-test")
        self.client.force_login(self.user)

    def send(self, message, conversation_id=None):
        response = self.client.post(
            reverse("eshelle_ai:api_chat"), {"message": message, "conversation_id": conversation_id},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        return [json.loads(line[6:]) for line in b"".join(response.streaming_content).splitlines()
                if line.startswith(b"data: ")]

    @patch.object(EshelleAIService, "generate_image", return_value={"media_url": "/media/ai_images/restaurant.png"})
    @patch.object(EshelleAIService, "chat_stream")
    def test_chat_image_uses_image_quota_and_persists_result(self, chat, image):
        prompt = "cree une image pour mon restaurant"
        events = self.send(prompt)
        self.assertEqual([event["type"] for event in events], ["meta", "image", "done"])
        image.assert_called_once_with(prompt, user=self.user)
        chat.assert_not_called()
        reply = AIMessage.objects.get(role="assistant", conversation_id=events[0]["conversation_id"])
        self.assertEqual(reply.message_type, "image")
        self.assertEqual(reply.image_url, events[1]["image_url"])
        quota = AIQuota.objects.get(user=self.user)
        self.assertEqual((quota.messages_used, quota.images_used), (0, 1))

    @patch.object(EshelleAIService, "generate_image", return_value={"media_url": "/media/ai_images/visuel.png"})
    @patch.object(EshelleAIService, "chat_stream")
    def test_polite_image_request_in_existing_conversation(self, chat, image):
        conversation = AIConversation.objects.create(user=self.user, title="Une conversation")
        prompt = "bonjour tu peux me generer un visuel?"

        events = self.send(prompt, conversation.pk)

        self.assertEqual([event["type"] for event in events], ["meta", "image", "done"])
        self.assertEqual(events[0]["conversation_id"], conversation.pk)
        image.assert_called_once_with(prompt, user=self.user)
        chat.assert_not_called()
        quota = AIQuota.objects.get(user=self.user)
        self.assertEqual((quota.messages_used, quota.images_used), (0, 1))

    @patch.object(EshelleAIService, "generate_image", return_value={"error": "Détail interne"})
    def test_failed_image_leaves_quotas_unchanged(self, image):
        events = self.send("Génère-moi une photo de mon plat")
        self.assertEqual([event["type"] for event in events], ["meta", "error", "done"])
        self.assertNotIn("Détail interne", events[1]["text"])
        self.assertFalse(AIMessage.objects.filter(role="assistant").exists())
        quota = AIQuota.objects.get(user=self.user)
        self.assertEqual((quota.messages_used, quota.images_used), (0, 0))

    @patch.object(EshelleAIService, "chat_stream", side_effect=RuntimeError("Panne du fournisseur"))
    def test_failed_chat_leaves_message_quota_unchanged(self, chat):
        events = self.send("Bonjour, comment créer une image pour ma carte ?")
        chat.assert_called_once()
        self.assertEqual([event["type"] for event in events], ["meta", "error", "done"])
        self.assertEqual(AIQuota.objects.get(user=self.user).messages_used, 0)
        self.assertFalse(AIMessage.objects.filter(role="assistant").exists())

    def test_invalid_chat_payload_does_not_create_a_conversation(self):
        for body in ('[]', '{"message": 123}', '{"message": "Bonjour", "conversation_id": "incorrect"}'):
            with self.subTest(body=body):
                response = self.client.post(reverse("eshelle_ai:api_chat"), body, content_type="application/json")
                self.assertEqual(response.status_code, 400)
        self.assertFalse(AIConversation.objects.exists())

    @patch.object(EshelleAIService, "chat_stream", return_value=iter(()))
    def test_empty_chat_stream_reports_a_retry_without_charging(self, chat):
        events = self.send("Bonjour")
        self.assertEqual([event["type"] for event in events], ["meta", "error", "done"])
        self.assertEqual(AIQuota.objects.get(user=self.user).messages_used, 0)
        self.assertFalse(AIMessage.objects.filter(role="assistant").exists())

    @patch("e_shelle_ai.views.MemoryService", side_effect=RuntimeError("Mémoire indisponible"))
    @patch.object(EshelleAIService, "chat_stream", return_value=iter(("Bonjour !",)))
    def test_memory_failure_keeps_the_delivered_answer(self, chat, memory):
        events = self.send("Bonjour")
        self.assertEqual([event["type"] for event in events], ["meta", "chunk", "done"])
        self.assertEqual(AIMessage.objects.get(role="assistant").content, "Bonjour !")
        self.assertEqual(AIQuota.objects.get(user=self.user).messages_used, 1)


class ImageStorageTests(SimpleTestCase):
    def test_openai_image_is_saved_from_base64(self):
        storage = InMemoryStorage(base_url="/media/")
        client = Mock()
        generate = client.with_options.return_value.images.generate
        generate.return_value.data = [SimpleNamespace(b64_json=base64.b64encode(b"image").decode())]

        with patch("e_shelle_ai.services.tools.image_generator.default_storage", storage):
            result = generate_image("Une image pour mon restaurant", client=client)

        self.assertIsNone(result["error"])
        self.assertEqual(generate.call_args.kwargs["model"], image_model())
        self.assertEqual(result["media_url"], storage.url(result["local_path"]))
        with storage.open(result["local_path"], "rb") as image:
            self.assertEqual(image.read(), b"image")
