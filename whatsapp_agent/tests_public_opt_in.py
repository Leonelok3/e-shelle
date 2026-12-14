import hmac
import json
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import salted_hmac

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

    def confirmation_text(self, source="formations"):
        response = self.client.post(self.url, {"phone": self.number, "consent": "on", "source": source})
        self.assertContains(response, "Confirmez votre inscription", status_code=200)
        link = urlsplit(response.context["confirmation_url"])
        self.assertEqual((link.netloc, link.path), ("wa.me", "/237699123456"))
        text = parse_qs(link.query)["text"][0]
        declaration, code_line = text.splitlines()
        self.assertEqual(declaration, "J’accepte de recevoir les offres et nouveautés d’E-Shelle sur WhatsApp.")
        self.assertRegex(code_line, r"^Code E-Shelle : [A-Za-z0-9_-]{24}$")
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
                self.assertContains(response, f'href="#whatsapp-opt-in-{source}"')
                self.assertContains(response, f'id="whatsapp-opt-in-{source}"', count=1)
                self.assertContains(response, 'data-wa-opt-in-popup', count=1)
                self.assertContains(response, 'name="source" value="site-popup"', count=1)
                self.assertContains(response, 'data-wa-opt-in-close aria-label="Fermer"')
        for page in (reverse("business:hospitality_sales"), reverse("pharma:vente")):
            self.assertContains(client.get(page), 'data-wa-opt-in-popup', count=1)
        for page in (self.url, reverse("privacy_policy")):
            self.assertNotContains(client.get(page), 'data-wa-opt-in-popup')
        response = client.post(self.url, {"phone": self.number, "source": "direct", "consent": "on"})
        self.assertEqual(response.status_code, 403)
        for data in (
            {"phone": self.number, "source": "direct"},
            {"phone": "33612345678", "source": "direct", "consent": "on"},
            {"phone": self.number, "source": "other-business", "consent": "on"},
        ):
            self.assertEqual(self.client.post(self.url, data).status_code, 400)
        self.assertFalse(ContactWhatsApp.objects.exists())
        text = self.confirmation_text(source="site-popup")
        self.assertFalse(ContactWhatsApp.objects.exists())
        self.assertEqual(self.incoming(text).status_code, 200)
        self.assertEqual(ContactWhatsApp.objects.get(numero=self.number).consent_source, "site_opt_in:v1:site-popup:fr")

    def test_public_ctas_open_the_signup_form_with_the_originating_page(self):
        for route, source in (
            ("tarifs", "tarifs"), ("restaurant_landing", "restaurant"),
            ("shop_landing", "boutique-en-ligne"), ("immobilier:offres_agences", "immobilier"),
            ("public_agents", "agents-ia"),
        ):
            with self.subTest(route=route):
                signup = f"{self.url}?source={source}"
                response = self.client.get(reverse(route), HTTP_ACCEPT_LANGUAGE="en")
                self.assertContains(response, "Get E-Shelle offers on WhatsApp")
                self.assertContains(response, f'href="{signup}"')
                self.assertContains(self.client.get(signup), f'name="source" value="{source}"')

        text = self.confirmation_text(source="immobilier")
        self.assertFalse(ContactWhatsApp.objects.exists())
        self.assertEqual(self.incoming(text).status_code, 200)
        contact = ContactWhatsApp.objects.get(numero=self.number)
        self.assertTrue(contact.consent_marketing)
        self.assertEqual(contact.consent_source, "site_opt_in:v1:immobilier:fr")

    @override_settings(WHATSAPP_MARKETING_OPT_IN_NUMBER="")
    def test_public_forms_remain_hidden_until_the_receiving_number_is_configured(self):
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertNotContains(self.client.get(reverse("formations:catalogue")), f'action="{self.url}"')
        self.assertNotContains(self.client.get(reverse("tarifs")), f'href="{self.url}?source=tarifs"')
        self.assertNotContains(self.client.get(reverse("home")), 'data-wa-opt-in-popup')

    def test_english_subscription_can_be_confirmed(self):
        response = self.client.post(
            self.url, {"phone": self.number, "consent": "on", "source": "direct"},
            HTTP_ACCEPT_LANGUAGE="en",
        )
        self.assertContains(response, "Confirm your subscription in WhatsApp")
        text = parse_qs(urlsplit(response.context["confirmation_url"]).query)["text"][0]
        self.assertTrue(text.startswith("I agree to receive offers and updates"))
        self.assertRegex(text.splitlines()[1], r"^E-Shelle code: [A-Za-z0-9_-]{24}$")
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
        changed_code = text[:-1] + ("B" if text.endswith("A") else "A")
        self.assertEqual(self.incoming(changed_code).status_code, 200)
        self.assertFalse(ContactWhatsApp.objects.exists())

        self.assertEqual(self.incoming(text).status_code, 200)
        original = ContactWhatsApp.objects.get(numero=self.number)
        inbox = MessageWhatsApp.objects.get()
        self.assertIn("Inscription", inbox.texte)
        self.assertNotIn("Code E-Shelle", inbox.texte)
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
        with patch("whatsapp_agent.public_opt_in.timezone.now", return_value=timezone.now() + timedelta(seconds=901)):
            self.incoming(text)
        self.assertFalse(ContactWhatsApp.objects.exists())

    def test_old_format_still_confirms_during_its_original_validity(self):
        salt = "whatsapp-agent.website-marketing-v1"
        token = signing.dumps({
            "phone": salted_hmac(salt, self.number, algorithm="sha256").hexdigest(),
            "source": "formations",
            "language": "fr",
            "issued_at": timezone.now().timestamp(),
            "inbox": settings.WHATSAPP_PHONE_ID,
        }, salt=salt)
        message = "J’accepte de recevoir les offres et nouveautés d’E-Shelle sur WhatsApp.\nE-SHELLE OPTIN " + token

        self.assertEqual(self.incoming(message).status_code, 200)
        self.assertTrue(ContactWhatsApp.objects.get(numero=self.number).consent_marketing)
