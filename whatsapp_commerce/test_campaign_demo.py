import hmac
import json
from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from business.models import BusinessProfile
from core.branding import ESHELLE_WHATSAPP_NUMBER
from whatsapp_agent.models import ContactWhatsApp, MessageWhatsApp

from .campaign_demo import MESSAGE
from .models import BusinessCampaignTrial, CampaignInboxDemo


@override_settings(
    WHATSAPP_COMMERCE_ENABLED=True, WHATSAPP_APP_SECRET="demo-secret",
    WHATSAPP_PHONE_ID="123", WHATSAPP_WABA_ID="456",
)
class CampaignInboxDemoTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="demo-owner")
        self.other = get_user_model().objects.create_user(username="demo-other")
        self.url = reverse("whatsapp_commerce:campaign_demo")
        self.status = reverse("whatsapp_commerce:campaign_demo_status")
        self.qr = reverse("whatsapp_commerce:campaign_demo_qr")
        self.client.force_login(self.owner)

    def start(self):
        self.assertRedirects(self.client.post(self.url), self.url)
        return CampaignInboxDemo.objects.get(owner=self.owner)

    def webhook(self, preview, *, waba="456", phone_id="123", signed=True, message=MESSAGE):
        payload = json.dumps({
            "object": "whatsapp_business_account",
            "entry": [{"id": waba, "changes": [{"field": "messages", "value": {
                "metadata": {"phone_number_id": phone_id},
                "messages": [{
                    "id": str(uuid4()), "from": "33612345678", "type": "text",
                    "text": {"body": f"{message} [ES-INBOX-{preview.reference.hex}]"},
                    "timestamp": str(int(timezone.now().timestamp())),
                }],
            }}]}],
        }).encode()
        signature = hmac.new(settings.WHATSAPP_APP_SECRET.encode(), payload, "sha256").hexdigest()
        return self.client.post(
            reverse("whatsapp_agent:wa_webhook"), payload, content_type="application/json",
            headers={"X-Hub-Signature-256": "sha256=" + (signature if signed else "invalid")},
        )

    def test_scan_to_private_inbox_then_continue_to_trial(self):
        business = BusinessProfile.objects.create(name="Atelier", owner=self.owner)
        trial_url = reverse("whatsapp_commerce:campaign_trial", args=[business.pk])
        self.assertContains(self.client.get("/campagnes-whatsapp-sms/"), self.url)
        self.assertContains(self.client.get(reverse("whatsapp_commerce:campaigns_home")), self.url)
        preview = self.start()
        self.assertEqual(self.start().reference, preview.reference)
        page = self.client.get(self.url)
        self.assertContains(page, f"https://wa.me/{ESHELLE_WHATSAPP_NUMBER}?text=")
        self.assertContains(page, trial_url)
        qr = self.client.get(self.qr)
        self.assertEqual(qr["Content-Type"], "image/png")
        self.assertTrue(qr.content.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(self.client.get(self.status).json(), {"active": True, "received": False})
        self.assertEqual(self.webhook(preview).status_code, 200)
        preview.refresh_from_db()
        received_at = preview.received_at
        self.assertIsNotNone(received_at)
        self.webhook(preview)
        preview.refresh_from_db()
        self.assertEqual(preview.received_at, received_at)
        self.assertEqual(self.client.get(self.status).json(), {"active": True, "received": True})
        self.assertContains(self.client.get(self.url), "Message reçu sur WhatsApp")
        self.assertFalse(ContactWhatsApp.objects.exists())
        self.assertFalse(MessageWhatsApp.objects.exists())
        self.assertFalse(BusinessCampaignTrial.objects.exists())

        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.status).json(), {"active": False, "received": False})
        self.assertEqual(self.client.get(self.qr).status_code, 404)
        self.assertNotContains(self.client.get(self.url), "Message reçu sur WhatsApp")

    def test_only_current_reference_on_signed_official_webhook_is_accepted(self):
        preview = self.start()
        self.assertEqual(self.webhook(preview, signed=False).status_code, 403)
        self.webhook(preview, waba="789")
        self.webhook(preview, phone_id="789")
        self.webhook(preview, message="Message modifié")
        self.assertFalse(self.client.get(self.status).json()["received"])
        CampaignInboxDemo.objects.filter(pk=preview.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.webhook(preview)
        self.assertEqual(self.client.get(self.status).json(), {"active": False, "received": False})
        renewed = self.start()
        self.assertNotEqual(renewed.reference, preview.reference)
        self.webhook(preview)
        self.assertFalse(self.client.get(self.status).json()["received"])
        self.assertFalse(ContactWhatsApp.objects.exists())

    @override_settings(WHATSAPP_PHONE_ID="")
    def test_unconfigured_demo_cannot_start(self):
        self.assertContains(self.client.get(self.url), "momentanément indisponible")
        self.assertEqual(self.client.post(self.url).status_code, 404)
        self.assertFalse(CampaignInboxDemo.objects.exists())
