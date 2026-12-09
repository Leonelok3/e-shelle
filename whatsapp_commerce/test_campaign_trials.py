import hmac
import json
import time
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from business.models import BusinessProfile
from whatsapp_agent.models import Campagne

from .campaign_trials import PREFIX, TEST_LIMIT, trial_expiry
from .models import BusinessCampaignTrial, BusinessWhatsAppConnection, BusinessWhatsAppContact


@override_settings(
    WHATSAPP_COMMERCE_ENABLED=True, WHATSAPP_APP_SECRET="trial-secret", WHATSAPP_PHONE_ID="998",
    WHATSAPP_WABA_ID="997", WHATSAPP_DRY_RUN=False,
)
class CampaignTrialTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="trial-owner")
        self.business = BusinessProfile.objects.create(owner=self.owner, name="Atelier")
        self.url = reverse("whatsapp_commerce:campaign_trial", args=[self.business.pk])
        self.connect = reverse("whatsapp_commerce:business_connect", args=[self.business.pk])
        self.complete = reverse("whatsapp_commerce:business_connect_complete", args=[self.business.pk])
        self.client.force_login(self.owner)

    def make_connection(self):
        connection = BusinessWhatsAppConnection.objects.create(
            business=self.business, waba_id="111", phone_number_id="123",
            display_phone_number="+237699111222", status=BusinessWhatsAppConnection.Status.ACTIVE,
            phone_registered=True, webhook_subscribed=True,
        )
        connection.set_access_token("test-token")
        connection.save(update_fields=["access_token_encrypted"])
        return connection

    def webhook(self, *, body="", sender="33612345678", valid=True, statuses=None):
        value = {"metadata": {"phone_number_id": "123"}}
        if statuses is not None:
            value["statuses"] = statuses
        else:
            value["messages"] = [{
                "id": str(uuid4()), "from": sender, "type": "text",
                "text": {"body": body}, "timestamp": str(int(timezone.now().timestamp())),
            }]
        payload = json.dumps({"object": "whatsapp_business_account", "entry": [{
            "id": "111", "changes": [{"field": "messages", "value": value}],
        }]}).encode()
        signature = hmac.new(settings.WHATSAPP_APP_SECRET.encode(), payload, "sha256").hexdigest()
        return self.client.post(
            reverse("whatsapp_agent:wa_webhook"), payload, content_type="application/json",
            headers={"X-Hub-Signature-256": "sha256=" + (signature if valid else "invalid")},
        )

    def verify(self):
        self.client.post(self.url, {"action": "enroll"})
        self.make_connection()
        self.assertRedirects(self.client.post(self.url, {"action": "challenge", "phone": "+33612345678"}), self.url)
        trial = BusinessCampaignTrial.objects.get()
        self.webhook(body=PREFIX + trial.challenge)
        trial.refresh_from_db()
        return trial

    def test_only_verified_inbound_starts_seven_days(self):
        self.assertRedirects(self.client.get(self.connect), reverse("tarifs"))
        self.assertContains(self.client.get(self.url), "Essai WhatsApp Business de 7 jours")
        self.client.post(self.url, {"action": "enroll"})
        self.assertEqual(self.client.get(self.connect).status_code, 200)
        self.make_connection()
        self.client.post(self.url, {"action": "challenge", "phone": "+33612345678"})
        trial = BusinessCampaignTrial.objects.get()
        code = PREFIX + trial.challenge
        self.assertContains(self.client.get(self.url), "https://wa.me/237699111222")
        self.assertEqual(self.webhook(body=code, valid=False).status_code, 403)
        self.webhook(body=code, sender="33612345679")
        trial.refresh_from_db()
        self.assertIsNone(trial.started_at)
        first = timezone.now()
        self.webhook(body=code)
        trial.refresh_from_db()
        started_at = trial.started_at
        self.assertGreaterEqual(started_at, first)
        self.assertEqual(trial_expiry(trial) - started_at, timedelta(days=7))
        self.webhook(body=code)
        trial.refresh_from_db()
        self.assertEqual(trial.started_at, started_at)
        self.assertFalse(BusinessWhatsAppContact.objects.exists())

    def test_embedded_signup_returns_to_trial_and_blocks_the_platform_number(self):
        self.client.post(self.url, {"action": "enroll"})
        session = self.client.session
        session["wa_embedded_signup"] = {"business_id": self.business.pk, "state": "test-state", "issued_at": int(time.time())}
        session.save()
        connection = self.make_connection()
        body = {"state": "test-state", "waba_id": "111", "phone_number_id": "998", "event": "FINISH"}
        with patch("whatsapp_commerce.views.connect_business", return_value=(connection, True)) as signup:
            response = self.client.post(self.complete, body, content_type="application/json")
            self.assertEqual(response.status_code, 400)
            signup.assert_not_called()
            body["phone_number_id"] = "123"
            response = self.client.post(self.complete, body, content_type="application/json")
            self.assertEqual(response.json()["redirect"], self.url)
            signup.assert_called_once()

    @patch("whatsapp_commerce.campaign_trials._request_meta")
    @patch("whatsapp_commerce.campaign_trials._template_catalog", return_value=[])
    def test_send_uses_only_verified_phone_and_tracks_delivery(self, catalog, meta):
        trial = self.verify()
        send_key = uuid4()
        meta.return_value = {"messages": [{"id": "wamid.trial"}]}
        data = {"action": "send", "submission_key": send_key, "body": "Offre test", "to": "+33600000000"}
        self.assertRedirects(self.client.post(self.url, data), self.url)
        self.assertRedirects(self.client.post(self.url, data), self.url)
        meta.assert_called_once()
        self.assertEqual(meta.call_args.kwargs["payload"]["to"], "33612345678")
        self.assertEqual(meta.call_args.args[1], "123/messages")
        self.webhook(statuses=[{"id": "wamid.trial", "status": "delivered"}])
        test = trial.test_sends.get()
        self.assertEqual(test.message.status, "delivered")
        self.assertTrue(test.message.is_activation_test)
        self.assertFalse(test.message.contact.consent_marketing)
        self.assertFalse(Campagne.objects.exists())

    @patch("whatsapp_commerce.campaign_trials._request_meta")
    @patch("whatsapp_commerce.campaign_trials.validate_connection_campaign_template")
    def test_approved_template_still_runs_after_text_window_and_quota_is_enforced(self, validate, meta):
        trial = self.verify()
        BusinessCampaignTrial.objects.filter(pk=trial.pk).update(
            started_at=timezone.now() - timedelta(days=2), verified_at=timezone.now() - timedelta(days=2),
        )
        validate.return_value = {"name": "promo", "language": "fr", "body": "Bonjour {{1}}"}
        meta.return_value = {"messages": [{"id": "wamid.template"}]}
        text = {"action": "send", "submission_key": uuid4(), "body": "Offre test"}
        with patch("whatsapp_commerce.campaign_trials._template_catalog", return_value=[]):
            self.assertContains(self.client.post(self.url, text), "rouvrir la fenêtre")
            meta.assert_not_called()
            for _ in range(TEST_LIMIT - 1):
                trial.test_sends.create(submission_key=uuid4(), description="Test précédent")
            payload = {"action": "send", "submission_key": uuid4(), "template": "promo|fr", "variables": '["Ada"]'}
            self.assertEqual(self.client.post(self.url, payload).status_code, 302)
            self.assertEqual(meta.call_args.kwargs["payload"]["template"]["components"][0]["parameters"][0]["text"], "Ada")
            response = self.client.post(self.url, {**payload, "submission_key": uuid4()})
            self.assertIn("quota", str(response.context["send_form"].non_field_errors()))
            self.assertEqual(meta.call_count, 1)

    @patch("whatsapp_commerce.campaign_trials._request_meta")
    def test_expiry_does_not_unlock_regular_campaigns_or_another_trial(self, meta):
        trial = self.verify()
        BusinessCampaignTrial.objects.filter(pk=trial.pk).update(started_at=timezone.now() - timedelta(days=7))
        self.assertContains(self.client.get(self.url), "Votre essai est terminé")
        self.client.post(self.url, {"action": "send", "submission_key": uuid4(), "body": "Late test"})
        self.assertRedirects(self.client.get(self.connect), reverse("tarifs"))
        another = BusinessProfile.objects.create(owner=self.owner, name="Autre fiche")
        another_url = reverse("whatsapp_commerce:campaign_trial", args=[another.pk])
        self.assertContains(self.client.post(another_url, {"action": "enroll"}), "une autre fiche")
        self.assertEqual(BusinessCampaignTrial.objects.count(), 1)
        launch = reverse("whatsapp_commerce:business_campaign_create", args=[self.business.pk])
        self.client.post(launch, {"nom": "Non permis"})
        meta.assert_not_called()
        self.assertFalse(Campagne.objects.exists())
