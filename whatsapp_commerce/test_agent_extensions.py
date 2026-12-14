from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from business.models import BusinessProfile

from .models import BusinessWhatsAppConnection, BusinessWhatsAppContact, BusinessWhatsAppVoiceCall, WhatsAppQuote
from .voice_calls import save_follow_up


class AgentExtensionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="extension-owner")
        cls.outsider = get_user_model().objects.create_user(username="extension-other")
        cls.business = BusinessProfile.objects.create(
            owner=cls.owner, name="Pilote", plan=BusinessProfile.Plan.BUSINESS,
            activation_status=BusinessProfile.ActivationStatus.ACTIVE,
            subscription_expires_at=timezone.now() + timedelta(days=10),
        )
        cls.connection = BusinessWhatsAppConnection.objects.create(
            business=cls.business, waba_id="waba", phone_number_id="phone",
            status=BusinessWhatsAppConnection.Status.ACTIVE,
        )
        cls.contact = BusinessWhatsAppContact.objects.create(
            business=cls.business, phone="+237699000860", consent_service=True, last_inbound_at=timezone.now(),
        )

    def setUp(self):
        self.client.force_login(self.owner)

    def test_call_note_requires_permission_and_prefills_only_one_owned_quote(self):
        call = BusinessWhatsAppVoiceCall.objects.create(
            connection=self.connection, waba_id="waba", phone_number_id="phone",
            meta_call_id="wacid.test", contact=self.contact, status=BusinessWhatsAppVoiceCall.Status.ENDED,
            answered_at=timezone.now(),
        )
        request = {"kind": "quote", "need": "Réception familiale contact@example.test", "timing": "2026-12-15"}
        self.assertEqual(save_follow_up(call, request), {"saved": False})
        self.assertEqual(save_follow_up(call, {**request, "permission": True}), {"saved": True})
        save_follow_up(call, {**request, "need": "Autre demande", "permission": True})
        call.refresh_from_db()
        self.assertEqual(call.follow_up_need, "Réception familiale [removed]")
        self.assertEqual(call.follow_up_timing, "2026-12-15")
        today = reverse("whatsapp_commerce:today", args=[self.business.pk])
        self.assertContains(self.client.get(today), "Réception familiale")
        quotes = reverse("whatsapp_commerce:quotes", args=[self.business.pk]) + f"?appel={call.pk}"
        self.assertContains(self.client.get(quotes), "Brouillon prérempli")
        data = {"contact": 999999, "subject": "Réception familiale", "description": "Menu",
                "amount": 2500, "currency": "XAF", "valid_until": timezone.localdate().isoformat()}
        self.assertEqual(self.client.post(quotes, data).status_code, 302)
        self.assertEqual(self.client.post(quotes, data).status_code, 302)
        self.assertEqual(WhatsAppQuote.objects.get(source_call=call).contact_id, self.contact.pk)
        self.assertNotContains(self.client.get(today), "Réception familiale")
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(quotes).status_code, 404)

    @patch("whatsapp_commerce.quote_views.send_business_reply")
    def test_reminder_has_portuguese_preview_and_one_approved_send(self, send):
        quote = WhatsAppQuote.objects.create(
            contact=self.contact, subject="Menu", amount=2500, valid_until=timezone.localdate(),
            status=WhatsAppQuote.Status.SENT,
        )
        WhatsAppQuote.objects.filter(pk=quote.pk).update(updated_at=timezone.now() - timedelta(days=2))
        url = reverse("whatsapp_commerce:quote_reminder", args=[self.business.pk, quote.pk])
        self.assertContains(self.client.get(url, {"language": "pt"}), "Olá, tem alguma pergunta")
        send.assert_not_called()
        self.contact.last_inbound_at = timezone.now() - timedelta(days=2)
        self.contact.save(update_fields=["last_inbound_at"])
        self.client.post(url, {"language": "pt"})
        send.assert_not_called()
        self.contact.last_inbound_at = timezone.now()
        self.contact.save(update_fields=["last_inbound_at"])
        self.client.post(url, {"language": "pt"})
        self.client.post(url, {"language": "pt"})
        self.assertEqual(send.call_count, 1)
        self.assertIn(f"ACCEPTER DEVIS {quote.code}", send.call_args.args[1])
        quote.refresh_from_db()
        self.assertIsNotNone(quote.reminder_sent_at)

    @patch("whatsapp_commerce.quality.call_llm")
    def test_quality_flags_unpublished_number_and_remains_private(self, call_llm):
        self.business.catalog_items.create(title="Menu", price_label="2500 XAF")
        call_llm.return_value = '{"hours":"Olá, abre às 7 horas.", "price":"Olá, o preço é 2500 XAF."}'
        url = reverse("whatsapp_commerce:quality_checks", args=[self.business.pk])
        cache.delete(f"whatsapp-voice-quality:{self.business.pk}")
        response = self.client.post(url, {"language": "pt"})
        self.assertEqual([result["consistent"] for result in response.context["results"]], [False, True])
        self.assertContains(response, "Réponse à vérifier")
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.post(url, {"language": "pt"}).status_code, 404)
        self.assertEqual(call_llm.call_count, 1)

    @patch("whatsapp_commerce.quality.call_llm")
    def test_quality_accepts_an_explicit_unknown_instead_of_an_invented_answer(self, call_llm):
        call_llm.return_value = (
            '{"hours":"Bonjour. Je ne peux pas confirmer cette information. Tu peux la demander à notre équipe.", '
            '"price":"Bonjour. Le prix est de 2000 XAF."}'
        )
        cache.delete(f"whatsapp-voice-quality:{self.business.pk}")
        url = reverse("whatsapp_commerce:quality_checks", args=[self.business.pk])
        response = self.client.post(url, {"language": "fr"})
        self.assertEqual([row["expected"] for row in response.context["results"]], ["", ""])
        self.assertEqual([row["consistent"] for row in response.context["results"]], [True, False])

    @patch("whatsapp_commerce.quality.call_llm")
    def test_quality_shows_reference_answers_when_simulation_fails_without_whatsapp(self, call_llm):
        self.connection.delete()
        self.business.catalog_items.create(title="Menu", price_label="2500 XAF")
        url = reverse("whatsapp_commerce:quality_checks", args=[self.business.pk])
        failures = (RuntimeError("AI service unavailable"), "invalid JSON")
        for failure in failures:
            with self.subTest(failure=failure):
                cache.delete(f"whatsapp-voice-quality:{self.business.pk}")
                if isinstance(failure, RuntimeError):
                    call_llm.side_effect = failure
                else:
                    call_llm.side_effect = None
                    call_llm.return_value = failure
                response = self.client.post(url, {"language": "fr"})
                self.assertTrue(response.context["using_reference"])
                hours, price = response.context["results"]
                self.assertEqual(hours["expected"], "")
                self.assertIn("Je ne peux pas confirmer", hours["answer"])
                self.assertIn("2500 XAF", price["answer"])
                self.assertNotContains(response, "Contrôles automatiques réussis")
