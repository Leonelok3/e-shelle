import hmac
import json
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Campagne, ContactWhatsApp, MessageEnvoi, MessageWhatsApp
from .tasks import envoyer_message_task, lancer_campagne_direct


@override_settings(
    WHATSAPP_APP_SECRET="test-webhook-secret",
    WHATSAPP_PHONE_ID="123",
    WHATSAPP_WABA_ID="456",
    WHATSAPP_MARKETING_OPT_IN_NUMBER="+237699123456",
)
class WebsiteOptInTests(TestCase):
    number = "+33612345678"

    def setUp(self):
        self.url = reverse("whatsapp_agent:wa_website_opt_in")
        self.webhook_url = reverse("whatsapp_agent:wa_webhook")

    def confirmation_text(self):
        response = self.client.post(self.url, {"phone": self.number, "consent": "on", "source": "formations"})
        self.assertContains(response, "Confirmez votre inscription", status_code=200)
        link = urlsplit(response.context["confirmation_url"])
        self.assertEqual((link.netloc, link.path), ("wa.me", "/237699123456"))
        text = parse_qs(link.query)["text"][0]
        self.assertNotIn(self.number, text)
        self.assertIn("no-store", response.headers["Cache-Control"])
        return text

    def incoming(self, text, number=None, phone_id="123", waba_id="456", valid_signature=True):
        body = json.dumps({"object": "whatsapp_business_account", "entry": [{
            "id": waba_id, "changes": [{"field": "messages", "value": {
                "metadata": {"phone_number_id": phone_id},
                "messages": [{"type": "text", "from": (number or self.number).lstrip("+"), "text": {"body": text}}],
            }}],
        }]}).encode()
        signature = hmac.new(settings.WHATSAPP_APP_SECRET.encode(), body, "sha256").hexdigest()
        return self.client.post(self.webhook_url, body, content_type="application/json", headers={
            "X-Hub-Signature-256": "sha256=" + (signature if valid_signature else "invalid"),
        })

    def test_public_forms_and_explicit_consent(self):
        client = Client(enforce_csrf_checks=True)
        for page, source in (
            ("/", "accueil"), (reverse("formations:catalogue"), "formations"),
            (reverse("boutique:index"), "boutique"), (reverse("message_campaigns_landing"), "campagnes"),
        ):
            with self.subTest(page=page):
                response = client.get(page)
                self.assertContains(response, f'action="{self.url}"')
                self.assertContains(response, f'name="source" value="{source}"')
                self.assertContains(response, 'name="csrfmiddlewaretoken"')
        response = client.post(self.url, {"phone": self.number, "source": "direct", "consent": "on"})
        self.assertEqual(response.status_code, 403)
        for data in (
            {"phone": self.number, "source": "direct"},
            {"phone": "33612345678", "source": "direct", "consent": "on"},
            {"phone": self.number, "source": "other-business", "consent": "on"},
        ):
            self.assertEqual(self.client.post(self.url, data).status_code, 400)
        self.assertFalse(ContactWhatsApp.objects.exists())

    @override_settings(WHATSAPP_MARKETING_OPT_IN_NUMBER="")
    def test_public_forms_remain_hidden_until_the_receiving_number_is_configured(self):
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertNotContains(self.client.get(reverse("formations:catalogue")), f'action="{self.url}"')

    def test_english_subscription_can_be_confirmed(self):
        response = self.client.post(
            self.url, {"phone": self.number, "consent": "on", "source": "direct"},
            HTTP_ACCEPT_LANGUAGE="en",
        )
        self.assertContains(response, "Confirm your subscription in WhatsApp")
        text = parse_qs(urlsplit(response.context["confirmation_url"]).query)["text"][0]
        self.assertTrue(text.startswith("I agree to receive offers and updates"))
        self.assertEqual(self.incoming(text).status_code, 200)
        self.assertEqual(ContactWhatsApp.objects.get(numero=self.number).consent_source, "site_opt_in:v1:direct:en")

    def test_only_matching_number_and_verified_webhook_can_confirm(self):
        text = self.confirmation_text()
        self.assertFalse(ContactWhatsApp.objects.exists())
        self.assertEqual(self.incoming(text, valid_signature=False).status_code, 403)
        self.assertEqual(self.incoming(text, number="+33612345679").status_code, 200)
        self.assertEqual(self.incoming(text, phone_id="999").status_code, 200)
        self.assertEqual(self.incoming(text, waba_id="999").status_code, 200)
        self.assertEqual(self.incoming(text.replace("offres", "échanges")).status_code, 200)
        self.assertFalse(ContactWhatsApp.objects.exists())

        self.assertEqual(self.incoming(text).status_code, 200)
        original = ContactWhatsApp.objects.get(numero=self.number)
        inbox = MessageWhatsApp.objects.get()
        self.assertIn("Inscription", inbox.texte)
        self.assertNotIn("E-SHELLE OPTIN", inbox.texte)
        self.assertTrue(original.consent_marketing)
        self.assertFalse(original.consent_service)
        self.assertIsNone(original.consent_entity)
        self.assertEqual(original.consent_source, "site_opt_in:v1:formations:fr")

        self.assertEqual(self.incoming(text).status_code, 200)
        self.assertEqual(ContactWhatsApp.objects.get(numero=self.number).consent_date, original.consent_date)
        staff = get_user_model().objects.create_user(username="staff", is_staff=True)
        self.client.force_login(staff)
        response = self.client.get(reverse("whatsapp_agent:wa_contacts"), {"source": "website"})
        self.assertContains(response, self.number)
        self.assertEqual(response.context["website_subscriptions"], 1)

    def test_stop_blocks_prepared_campaigns_and_old_confirmation(self):
        text = self.confirmation_text()
        self.incoming(text)
        campaign = Campagne.objects.create(
            nom="Test STOP", message_template="Test", statut=Campagne.STATUT_VALIDEE, filtre_role="selection_contacts",
        )
        campaign.destinataires_contacts.add(ContactWhatsApp.objects.get(numero=self.number))
        direct, queued = MessageEnvoi.objects.bulk_create([
            MessageEnvoi(campagne=campaign, numero_whatsapp=self.number, message_final="Test"),
            MessageEnvoi(campagne=campaign, numero_whatsapp=self.number, message_final="Test"),
        ])
        self.incoming("STOP")
        self.incoming(text)
        contact = ContactWhatsApp.objects.get(numero=self.number)
        self.assertTrue(contact.desinscrit)
        self.assertFalse(contact.consent_marketing)
        with patch("whatsapp_agent.tasks.WhatsAppService.envoyer_message") as send:
            envoyer_message_task.run(queued.pk)
            lancer_campagne_direct(campaign.pk)
            send.assert_not_called()
        for message in (direct, queued):
            message.refresh_from_db()
            self.assertEqual(message.statut, MessageEnvoi.STATUT_ECHEC)

        with patch("whatsapp_agent.public_opt_in.timezone.now", return_value=timezone.now() + timedelta(seconds=1)):
            fresh = self.confirmation_text()
            self.incoming(fresh)
        contact.refresh_from_db()
        self.assertFalse(contact.desinscrit)
        self.assertTrue(contact.consent_marketing)

    def test_stop_before_first_confirmation_and_expired_links(self):
        text = self.confirmation_text()
        self.incoming("STOP")
        self.incoming(text)
        self.assertTrue(ContactWhatsApp.objects.get(numero=self.number).desinscrit)
        ContactWhatsApp.objects.all().delete()
        with patch("django.core.signing.time.time", return_value=timezone.now().timestamp() + 901):
            self.incoming(text)
        self.assertFalse(ContactWhatsApp.objects.exists())
