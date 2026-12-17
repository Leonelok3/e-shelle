import json
from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from business.models import BusinessProfile
from .inbox import _save_inbound, process_business_whatsapp_webhook
from .models import BusinessWhatsAppConnection, BusinessWhatsAppContact, BusinessWhatsAppMessage
from .voice_calls import claim_next_call, record_call_events


@override_settings(WHATSAPP_COMMERCE_ENABLED=True)
class BusinessInboxAttachmentAndCallTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="media-inbox-owner")
        cls.other = get_user_model().objects.create_user(username="media-inbox-other")
        cls.business = BusinessProfile.objects.create(
            owner=cls.owner, name="Commerce", module="services", plan=BusinessProfile.Plan.BUSINESS,
            activation_status=BusinessProfile.ActivationStatus.ACTIVE,
            subscription_expires_at=timezone.now() + timedelta(days=2),
        )
        cls.connection = BusinessWhatsAppConnection.objects.create(
            business=cls.business, phone_number_id="555", waba_id="123", webhook_subscribed=True,
            status=BusinessWhatsAppConnection.Status.ACTIVE,
        )
        cls.contact = BusinessWhatsAppContact.objects.create(
            business=cls.business, phone="+237699123456", last_inbound_at=timezone.now(),
        )

    def setUp(self):
        self.client.force_login(self.owner)
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings_override = override_settings(WHATSAPP_PRIVATE_MEDIA_ROOT=directory.name)
        settings_override.enable()
        self.addCleanup(settings_override.disable)
        token = patch.object(BusinessWhatsAppConnection, "get_access_token", return_value="test-token")
        token.start()
        self.addCleanup(token.stop)

    @patch("whatsapp_commerce.inbox._request_meta")
    def test_inline_reply_reports_rejection_without_retrying(self, meta):
        url = reverse("whatsapp_commerce:business_contact_reply", args=[self.business.pk, self.contact.pk])
        self.contact.last_inbound_at = timezone.now() - timedelta(hours=25)
        self.contact.save(update_fields=["last_inbound_at"])
        result = self.client.post(url, {"body": "Bonjour"}, HTTP_X_INBOX_REPLY="1")
        self.assertEqual(result.status_code, 400)
        self.assertIn("24 h", result.json()["error"])
        meta.assert_not_called()
        self.contact.last_inbound_at = timezone.now()
        self.contact.save(update_fields=["last_inbound_at"])
        meta.return_value = {"messages": [{"id": "wamid.direct"}]}
        accepted = self.client.post(url, {"body": "Bonjour"}, HTTP_X_INBOX_REPLY="1")
        self.assertEqual(accepted.json(), {"accepted": True})
        meta.assert_called_once()
        self.assertEqual(self.contact.messages.get().body, "Bonjour")

    @patch("whatsapp_commerce.inbox_media.retrieve_media")
    def test_webhook_media_is_securely_downloadable_and_cached(self, retrieve):
        def write_attachment(media_id, token, buffer, **kwargs):
            buffer.write(b"%PDF-1.4")
            buffer.seek(0)
            return "application/pdf"

        retrieve.side_effect = write_attachment
        payload = {"from": "237699123456", "id": "wamid.first", "type": "document", "document": {
            "id": "1234", "filename": "Devis été.pdf", "mime_type": "application/pdf",
        }}
        _, message, _ = _save_inbound(self.connection, payload, "", timezone.now())
        self.assertEqual(message.media_filename, "Devis été.pdf")
        url = reverse("whatsapp_commerce:business_message_attachment", args=[self.business.pk, message.pk])
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
        retrieve.assert_not_called()
        self.client.force_login(self.owner)
        dashboard = reverse("whatsapp_commerce:business_dashboard", args=[self.business.pk], query={"contact": self.contact.pk})
        page = self.client.get(dashboard)
        self.assertContains(page, f'href="{url}"')
        self.assertContains(page, 'name="attachment"')
        self.assertContains(page, "Appel vocal WhatsApp")
        response = self.client.get(url + "?inline=1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(b"".join(response.streaming_content), b"%PDF-1.4")
        self.assertEqual(retrieve.call_args.kwargs["phone_number_id"], "555")
        download = self.client.get(url)
        self.assertTrue(download["Content-Disposition"].startswith("attachment"))
        download.close()
        self.assertEqual(retrieve.call_count, 1)

    @patch("whatsapp_commerce.inbox_media._request_meta")
    def test_sends_audio_and_video_using_the_business_phone_id(self, meta):
        url = reverse("whatsapp_commerce:business_contact_reply", args=[self.business.pk, self.contact.pk])
        for kind, filename, data in (
            ("audio", "message.mp3", b"ID3\x00"),
            ("video", "message.mp4", b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"),
        ):
            with self.subTest(kind=kind):
                meta.reset_mock()
                meta.side_effect = [{"id": "9876"}, {"messages": [{"id": f"wamid.{kind}"}]}]
                response = self.client.post(url, {"attachment": SimpleUploadedFile(filename, data)})
                self.assertEqual(response.status_code, 302)
                self.assertEqual(meta.call_args_list[0].args, ("POST", "555/media"))
                payload = meta.call_args_list[1].kwargs["payload"]
                self.assertEqual((payload["to"], payload["type"], payload[kind]), ("237699123456", kind, {"id": "9876"}))
                message = BusinessWhatsAppMessage.objects.get(wa_message_id=f"wamid.{kind}")
                self.assertTrue(message.media_file.startswith("private:"))
                attachment = reverse("whatsapp_commerce:business_message_attachment", args=[self.business.pk, message.pk])
                partial = self.client.get(attachment + "?inline=1", HTTP_RANGE="bytes=0-1")
                self.assertEqual(partial.status_code, 206)
                self.assertEqual(b"".join(partial.streaming_content), data[:2])
        self.contact.last_inbound_at = timezone.now() - timedelta(hours=25)
        self.contact.save(update_fields=["last_inbound_at"])
        meta.reset_mock()
        self.client.post(url, {"attachment": SimpleUploadedFile("message.mp3", b"ID3\x00")})
        meta.assert_not_called()

    @patch("whatsapp_commerce.inbox_calls._request_meta")
    def test_call_requires_permission_and_uses_its_own_webhook(self, meta):
        url = reverse("whatsapp_commerce:business_contact_call", args=[self.business.pk, self.contact.pk])
        offer = {"action": "start", "sdp_offer": "v=0\r\n"}
        meta.return_value = {"actions": []}
        self.assertEqual(self.client.post(url, json.dumps(offer), content_type="application/json").status_code, 403)
        meta.side_effect = [
            {"actions": [{"action_name": "start_call", "can_perform_action": True}]},
            {"calls": [{"id": "wacid.outgoing"}]},
        ]
        call = self.client.post(url, json.dumps(offer), content_type="application/json").json()
        self.assertEqual(meta.call_args.args, ("POST", "555/calls"))
        record_call_events(self.connection, [{
            "direction": "BUSINESS_INITIATED", "event": "connect", "id": "wacid.outgoing",
            "session": {"sdp_type": "answer", "sdp": "v=0\r\na=answer"},
        }])
        status_request = json.dumps({"action": "status", "call_id": call["call_id"]})
        response = self.client.post(url, status_request, content_type="application/json")
        self.assertEqual(response.json(), {"status": "connecting", "sdp_answer": "v=0\r\na=answer"})
        self.assertIsNone(claim_next_call())
        process_business_whatsapp_webhook({"entry": [{
            "id": self.connection.waba_id, "changes": [{"field": "calls", "value": {
                "metadata": {"phone_number_id": "555"},
                "statuses": [{"id": "wacid.outgoing", "type": "call", "status": "REJECTED"}],
            }}],
        }]})
        response = self.client.post(url, status_request, content_type="application/json")
        self.assertEqual(response.json(), {"status": "failed", "sdp_answer": ""})
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(url, status_request, content_type="application/json").status_code, 404)
