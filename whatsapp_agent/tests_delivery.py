import hashlib
import hmac
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Campagne, MessageEnvoi, WhatsAppTestSend, WhatsAppWebhookHealth
from .services import WhatsAppService


@override_settings(WHATSAPP_APP_SECRET="test-secret")
class DeliveryTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="tester", first_name="Leonel", is_staff=True)
        self.client.force_login(self.user)
        self.campaign = Campagne.objects.create(nom="Test", message_template="Bonjour")
        self.original = MessageEnvoi.objects.create(campagne=self.campaign,
            numero_whatsapp="+237699000001", message_final="Bonjour")
        self.url = reverse("whatsapp_agent:wa_test", args=[self.campaign.pk])

    @override_settings(
        WHATSAPP_CONFIG_READY=True,
        WHATSAPP_COMMERCE_ENABLED=True,
        WHATSAPP_DRY_RUN=False,
    )
    def test_whatsapp_health_exposes_flags_pending_count_and_webhook_time(self):
        response = self.client.get(reverse("whatsapp_health"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(
            response.json(),
            {
                "WHATSAPP_CONFIG_READY": True,
                "WHATSAPP_COMMERCE_ENABLED": True,
                "WHATSAPP_DRY_RUN": False,
                "messages_en_attente": 1,
                "last_webhook_received_at": None,
            },
        )

    @override_settings(WHATSAPP_APP_SECRET="test-app-secret")
    def test_verified_webhook_updates_health_timestamp(self):
        payload = json.dumps(
            {"object": "whatsapp_business_account", "entry": []}
        ).encode()
        signature = "sha256=" + hmac.new(
            b"test-app-secret", payload, hashlib.sha256
        ).hexdigest()

        response = self.client.post(
            reverse("whatsapp_agent:wa_webhook"),
            data=payload,
            content_type="application/json",
            headers={"X-Hub-Signature-256": signature},
        )

        self.assertEqual(response.status_code, 200)
        health = WhatsAppWebhookHealth.objects.get(pk=1)
        self.assertIsNotNone(health.last_received_at)

    def test_message_status_choices_are_the_single_status_contract(self):
        status_values = {value for value, _label in MessageEnvoi.STATUTS}

        self.assertEqual(
            status_values,
            {
                MessageEnvoi.STATUT_EN_ATTENTE,
                MessageEnvoi.STATUT_ENVOYE,
                MessageEnvoi.STATUT_LIVRE,
                MessageEnvoi.STATUT_LU,
                MessageEnvoi.STATUT_ECHEC,
            },
        )
        self.assertNotIn("pret", status_values)

    @override_settings(WHATSAPP_DRY_RUN=False, WHATSAPP_TOKEN="test-token", WHATSAPP_PHONE_ID="123",
                       WHATSAPP_API_URL="https://graph.facebook.com/v23.0/123/messages")
    @patch("whatsapp_agent.services.requests.post")
    def test_hello_world_uses_english_and_no_body_parameters(self, post):
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"messages": [{"id": "wamid.test"}]}
        result = WhatsAppService.envoyer_message("+237699000002", "template:hello_world", template_params=["Client"])
        self.assertTrue(result["success"])
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["to"], "237699000002")
        self.assertEqual(payload["template"], {"name": "hello_world", "language": {"code": "en_US"}})

    @override_settings(WHATSAPP_DRY_RUN=False)
    @patch("whatsapp_agent.services.WhatsAppService.envoyer_message")
    def test_campaign_template_is_not_prefixed_with_free_text(self, send):
        send.return_value = {"success": True, "message_id": "wamid.test", "erreur": ""}
        self.original.message_final = "template:deutsch_space_decouvert"
        self.original.save()
        response = self.client.post(self.url, {"numero_test": "+237699000002"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(send.call_args.args[1], "template:deutsch_space_decouvert")
        self.assertEqual(send.call_args.kwargs["template_params"], ["Leonel"])
        record = WhatsAppTestSend.objects.get()
        self.assertEqual(record.statut, "accepte")
        self.assertEqual(record.numero, "+237699000002")
        self.original.refresh_from_db()
        self.assertEqual(self.original.statut, "en_attente")
        self.assertEqual(self.campaign.messages.count(), 1)

    @patch("whatsapp_agent.services.WhatsAppService.envoyer_message")
    def test_explicit_template_language_and_parameters(self, send):
        send.return_value = {"success": True, "message_id": "wamid.test", "erreur": ""}
        self.client.post(self.url, {"numero_test": "+237699000002", "template_name": "hello_world",
            "template_language": "en_US", "template_params": "[]"})
        self.assertEqual(send.call_args.kwargs["template_name"], "hello_world")
        self.assertEqual(send.call_args.kwargs["template_language"], "en_US")
        self.assertEqual(send.call_args.kwargs["template_params"], [])

    @patch("whatsapp_agent.services.WhatsAppService.envoyer_message")
    def test_invalid_number_or_parameters_never_send(self, send):
        for fields in ({"numero_test": "123"}, {"numero_test": "+237699000002", "template_params": "{}"}):
            self.client.post(self.url, fields)
        send.assert_not_called()
        self.assertFalse(WhatsAppTestSend.objects.exists())

    @override_settings(WHATSAPP_DRY_RUN=True)
    @patch("whatsapp_agent.services.requests.post")
    def test_simulation_cannot_claim_real_delivery(self, post):
        self.client.post(self.url, {"numero_test": "+237699000002"})
        post.assert_not_called()
        self.assertEqual(WhatsAppTestSend.objects.get().statut, "simulation")

    def webhook(self, status, errors=None, signature=True):
        payload = {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {
            "statuses": [{"id": "wamid.test", "status": status, "errors": errors or []}]
        }}]}]}
        body = json.dumps(payload)
        signed = "sha256=" + hmac.new(b"test-secret", body.encode(), hashlib.sha256).hexdigest()
        return self.client.post("/whatsapp/webhook/", body, content_type="application/json",
            HTTP_X_HUB_SIGNATURE_256=signed if signature else "invalid")

    def test_delivery_receipts_are_saved_and_out_of_order_sent_does_not_regress(self):
        record = WhatsAppTestSend.objects.create(campagne=self.campaign, numero="+237699000002",
            whatsapp_message_id="wamid.test", statut="accepte")
        for status in ["delivered", "read", "sent"]:
            self.assertEqual(self.webhook(status).status_code, 200)
        record.refresh_from_db()
        self.assertEqual(record.statut, "lu")

    def test_async_meta_error_is_visible(self):
        record = WhatsAppTestSend.objects.create(campagne=self.campaign, numero="+237699000002",
            whatsapp_message_id="wamid.test", statut="accepte")
        self.webhook("failed", [{"code": 131047, "title": "Re-engagement message"}])
        record.refresh_from_db()
        self.assertEqual(record.statut, "echec")
        self.assertIn("131047", record.erreur)

    def test_unsigned_receipt_is_rejected(self):
        self.assertEqual(self.webhook("delivered", signature=False).status_code, 403)

    @override_settings(WHATSAPP_DRY_RUN=False, WHATSAPP_TOKEN="test-token", WHATSAPP_PHONE_ID="123",
                       WHATSAPP_API_URL="https://graph.facebook.com/v23.0/123/messages")
    @patch("whatsapp_agent.services.requests.post")
    def test_meta_rejection_is_not_success(self, post):
        post.return_value.status_code = 400
        post.return_value.json.return_value = {"error": {"code": 132001, "message": "Template does not exist"}}
        result = WhatsAppService.envoyer_template("+237699000002", "unknown")
        self.assertFalse(result["success"])
        self.assertIn("132001", result["erreur"])

    @patch("whatsapp_agent.services.WhatsAppService.envoyer_message")
    def test_nonstaff_cannot_send_test(self, send):
        self.user.is_staff = False
        self.user.save()
        self.assertEqual(self.client.post(self.url, {"numero_test": "+237699000002"}).status_code, 302)
        send.assert_not_called()

    def test_incoming_document_webhook_is_saved(self):
        from .models import MessageWhatsApp
        payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "contacts": [{"wa_id": "237699112233", "profile": {"name": "Atlas Networks"}}],
                        "messages": [{
                            "from": "237699112233",
                            "id": "wamid.doc1",
                            "type": "document",
                            "document": {
                                "id": "media_meta_123",
                                "filename": "Devis_Eshelle.pdf",
                                "mime_type": "application/pdf"
                            }
                        }]
                    }
                }]
            }]
        }
        body = json.dumps(payload)
        signed = "sha256=" + hmac.new(b"test-secret", body.encode(), hashlib.sha256).hexdigest()
        resp = self.client.post("/whatsapp/webhook/", body, content_type="application/json", HTTP_X_HUB_SIGNATURE_256=signed)
        self.assertEqual(resp.status_code, 200)

        msg = MessageWhatsApp.objects.filter(whatsapp_msg_id="wamid.doc1").first()
        self.assertIsNotNone(msg)
        self.assertEqual(msg.media_type, "document")
        self.assertEqual(msg.display_filename, "Devis_Eshelle.pdf")
        self.assertTrue(msg.is_document)
        self.assertIn("Devis_Eshelle.pdf", msg.texte)

    def test_serve_whatsapp_media_requires_staff(self):
        from .models import ContactWhatsApp, ConversationWhatsApp, MessageWhatsApp
        contact = ContactWhatsApp.objects.create(numero="+237699000005")
        conv = ConversationWhatsApp.objects.create(contact=contact)
        msg = MessageWhatsApp.objects.create(
            conversation=conv,
            direction=MessageWhatsApp.DIRECTION_ENTRANT,
            media_type="image",
            media_url="12345"
        )
        self.user.is_staff = False
        self.user.save()
        media_url = reverse("whatsapp_agent:wa_media", args=[msg.id])
        resp = self.client.get(media_url)
        self.assertEqual(resp.status_code, 302)
