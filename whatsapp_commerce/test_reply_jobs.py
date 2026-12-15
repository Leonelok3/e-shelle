import json
from datetime import timedelta
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from business.models import BusinessProfile

from .inbox import _save_inbound
from .models import BusinessWhatsAppConnection, BusinessWhatsAppReplyJob
from .onboarding import MetaOnboardingError
from .reply_jobs import dispatch_pending_jobs, process_reply_job

Status = BusinessWhatsAppReplyJob.Status


@override_settings(WHATSAPP_COMMERCE_AI_ENABLED=True)
class BusinessWhatsAppReplyQueueTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="reply-queue-owner")
        self.business = BusinessProfile.objects.create(
            owner=self.owner, module=BusinessProfile.Module.RESTO, name="Test de file",
            plan=BusinessProfile.Plan.BUSINESS, activation_status=BusinessProfile.ActivationStatus.ACTIVE,
            subscription_expires_at=timezone.now() + timedelta(days=1), ai_credits=20,
        )
        self.connection = BusinessWhatsAppConnection.objects.create(
            business=self.business, waba_id="queue-waba", phone_number_id="queue-phone",
            status=BusinessWhatsAppConnection.Status.ACTIVE, agent_enabled=True,
        )
        self.connection.set_access_token("test-token")
        self.connection.save(update_fields=["access_token_encrypted"])

    def receive(self, message_id, *, body="Bonjour"):
        return _save_inbound(
            self.connection,
            {"from": "237699123456", "id": message_id, "type": "text", "text": {"body": body}},
            "", timezone.now(),
        )

    def test_inbox_history_and_attention_filter_exclude_test_messages(self):
        from .models import BusinessWhatsAppContact, BusinessWhatsAppMessage

        contact, _, _ = self.receive("first-visible", body="Ancien message")
        contact.agent_paused = True
        contact.save()
        BusinessWhatsAppContact.objects.create(business=self.business, phone="+237699123455", display_name="Hors filtre")
        BusinessWhatsAppMessage.objects.bulk_create([
            BusinessWhatsAppMessage(contact=contact, direction="inbound", body=f"Message {n}", wa_message_id=f"demo-{n}")
            for n in range(100)
        ])
        contact.messages.create(direction="inbound", body="Message de test privé", wa_message_id="test-hidden", is_activation_test=True)
        self.client.force_login(self.owner)
        url = reverse("whatsapp_commerce:business_dashboard", args=[self.business.pk])
        page = self.client.get(url, {"contact": contact.pk, "attention": "1"})
        self.assertNotContains(page, "Hors filtre")
        self.assertNotContains(page, "Message de test privé")
        self.assertNotContains(page, "Ancien message")
        self.assertContains(page, "Plus anciens")
        self.assertEqual(page.context["contacts"][0].preview, "Message 99")
        self.assertContains(self.client.get(url, {"contact": contact.pk, "history": 2}), "Ancien message")
        self.assertIsNone(self.client.get(url, {"contact": "bad-id"}).context["selected_contact"])

    def test_duplicate_webhook_and_failed_publication_keep_one_pending_job(self):
        _, inbound, created = self.receive("queue-publish")
        self.assertTrue(created)
        _, duplicate, created = self.receive("queue-publish")
        self.assertFalse(created)
        self.assertEqual(duplicate.pk, inbound.pk)
        job = inbound.reply_job
        publish = Mock(side_effect=OSError("broker indisponible"))
        self.assertEqual(dispatch_pending_jobs(publish), 0)
        self.assertEqual(BusinessWhatsAppReplyJob.objects.count(), 1)
        job.refresh_from_db()
        self.assertEqual(job.status, Status.PENDING)
        publish.side_effect = None
        publish.reset_mock()
        self.assertEqual(dispatch_pending_jobs(publish), 0)
        publish.assert_not_called()
        BusinessWhatsAppReplyJob.objects.filter(pk=job.pk).update(dispatch_after=timezone.now() - timedelta(seconds=1))
        self.assertEqual(dispatch_pending_jobs(publish), 1)
        publish.assert_called_once_with(job.pk)

    def test_inbox_keeps_the_agent_control_visible_and_shows_when_the_reply_window_closes(self):
        contact, _, _ = self.receive("inbox-agent-control", body="Puis-je visiter le bien ?")
        contact.agent_paused = True
        contact.save(update_fields=["agent_paused"])
        self.client.force_login(self.owner)
        dashboard = reverse("whatsapp_commerce:business_dashboard", args=[self.business.pk])
        contact_url = f"{dashboard}?contact={contact.pk}"

        response = self.client.get(contact_url)
        page = response.content.decode()
        self.assertContains(response, 'class="wa-inbox__button" name="agent_mode" value="resume"')
        self.assertLess(page.index("Réactiver l’agent"), page.index("Puis-je visiter le bien ?"))
        self.assertContains(response, 'id="reply-body"')

        resume_url = reverse("whatsapp_commerce:business_contact_reply", args=[self.business.pk, contact.pk])
        result = self.client.post(resume_url, {"agent_mode": "resume"})
        self.assertRedirects(result, f"{contact_url}#conversation", fetch_redirect_response=False)
        contact.last_inbound_at = timezone.now() - timedelta(hours=25)
        contact.save(update_fields=["last_inbound_at"])

        response = self.client.get(contact_url)
        self.assertContains(response, "Reprendre la conversation")
        self.assertContains(response, "La fenêtre de réponse directe de 24 h est fermée.")
        self.assertNotContains(response, 'id="reply-body"')

    @patch("whatsapp_commerce.reply_jobs._respond", return_value=Status.SENT)
    def test_message_order_is_preserved_per_contact(self, respond):
        _, first, _ = self.receive("queue-first")
        _, second, _ = self.receive("queue-second")
        publish = Mock()
        self.assertEqual(dispatch_pending_jobs(publish), 1)
        publish.assert_called_once_with(first.reply_job.pk)
        self.assertFalse(process_reply_job(second.reply_job.pk))
        respond.assert_not_called()
        self.assertTrue(process_reply_job(first.reply_job.pk))
        self.assertTrue(process_reply_job(second.reply_job.pk))

    @patch("whatsapp_commerce.inbox._request_meta", side_effect=MetaOnboardingError("Délai Meta dépassé"))
    @patch("whatsapp_commerce.brain.call_llm")
    def test_uncertain_send_goes_to_review_without_replaying_or_recharging(self, llm, meta):
        llm.return_value = json.dumps({
            "intention": "qualification", "reponse": "Quel plat souhaites-tu ?", "action_next": "qualifier",
        })
        contact, inbound, _ = self.receive("queue-meta-timeout")
        job = inbound.reply_job
        self.assertTrue(process_reply_job(job.pk))
        self.assertFalse(process_reply_job(job.pk))
        job.refresh_from_db()
        contact.refresh_from_db()
        self.business.refresh_from_db()
        self.assertEqual(job.status, Status.REVIEW)
        self.assertTrue(contact.agent_paused)
        self.assertEqual(self.business.ai_credits, 19)
        meta.assert_called_once()

    @patch("whatsapp_commerce.reply_jobs._respond")
    def test_stalled_job_is_paused_and_owner_can_resume_for_new_messages(self, respond):
        contact, inbound, _ = self.receive("queue-stalled")
        _, waiting, _ = self.receive("queue-waiting")
        job = inbound.reply_job
        BusinessWhatsAppReplyJob.objects.filter(pk=job.pk).update(
            status=Status.PROCESSING, updated_at=timezone.now() - timedelta(minutes=10),
        )
        publish = Mock()
        self.assertEqual(dispatch_pending_jobs(publish), 0)
        publish.assert_not_called()
        self.assertFalse(process_reply_job(job.pk))
        job.refresh_from_db()
        waiting.reply_job.refresh_from_db()
        contact.refresh_from_db()
        self.assertEqual(job.status, Status.REVIEW)
        self.assertEqual(waiting.reply_job.status, Status.SKIPPED)
        self.assertTrue(contact.agent_paused)
        respond.assert_not_called()

        self.client.force_login(self.owner)
        url = reverse("whatsapp_commerce:business_contact_reply", args=[self.business.pk, contact.pk])
        self.assertEqual(self.client.post(url, {"agent_mode": "resume"}).status_code, 302)
        _, resumed, _ = self.receive("queue-resumed")
        self.assertEqual(resumed.reply_job.status, Status.PENDING)
        self.assertEqual(self.client.post(url, {"agent_mode": "pause"}).status_code, 302)
        resumed.reply_job.refresh_from_db()
        self.assertEqual(resumed.reply_job.status, Status.SKIPPED)
        _, manual, _ = self.receive("queue-manual")
        self.assertFalse(BusinessWhatsAppReplyJob.objects.filter(message=manual).exists())
