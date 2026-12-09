import hashlib
import hmac
import json
from io import StringIO
from unittest.mock import patch

from django.conf import settings
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from business.models import BusinessProfile
from core.branding import ESHELLE_WHATSAPP_NUMBER
from dashboard.models import ParametrePlateforme
from whatsapp_commerce.models import BusinessWhatsAppConnection, BusinessWhatsAppContact

from .models import Campagne, ContactWhatsApp, MessageEnvoi, MessageWhatsApp
from .sender import verify_official_sender
from .tasks import envoyer_message_task


@override_settings(
    WHATSAPP_APP_SECRET="test-official-webhook-secret",
    WHATSAPP_PHONE_ID="123",
    WHATSAPP_WABA_ID="456",
    WHATSAPP_API_URL="https://graph.facebook.com/v23.0/123/messages",
    WHATSAPP_TOKEN="test-official-token",
    WHATSAPP_DRY_RUN=False,
)
class OfficialNumberTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def make_connection(self, waba, phone_id):
        return BusinessWhatsAppConnection.objects.create(
            business=BusinessProfile.objects.create(name=f"Test {waba}"),
            waba_id=waba, phone_number_id=phone_id, status=BusinessWhatsAppConnection.Status.ACTIVE,
        )

    def incoming(self, waba, phone_id, sender="2348012345678", body="Bonjour", message_id="incoming"):
        payload = json.dumps({
            "object": "whatsapp_business_account",
            "entry": [{"id": waba, "changes": [{"field": "messages", "value": {
                "metadata": {"phone_number_id": phone_id},
                "messages": [{"id": message_id, "from": sender, "type": "text", "text": {"body": body}}],
            }}]}],
        }).encode()
        signature = hmac.new(settings.WHATSAPP_APP_SECRET.encode(), payload, hashlib.sha256).hexdigest()
        return self.client.post(
            reverse("whatsapp_agent:wa_webhook"), payload, content_type="application/json",
            headers={"X-Hub-Signature-256": "sha256=" + signature},
        )

    def test_official_number_is_used_on_public_contact_pages(self):
        for path in ("/", "/services/contact/", "/campagnes-whatsapp-sms/", reverse("about_us")):
            with self.subTest(path=path):
                response = self.client.get(path, follow=True)
                self.assertContains(response, f"https://wa.me/{ESHELLE_WHATSAPP_NUMBER}")
                self.assertNotContains(response, "237680625082")

    def test_meta_official_phone_routes_to_staff_inbox_and_keeps_international_sender(self):
        official = self.make_connection("456", "123")
        tenant = self.make_connection("789", "987")
        self.assertEqual(self.incoming("456", "123").status_code, 200)
        self.assertEqual(self.incoming("456", "123").status_code, 200)
        message = MessageWhatsApp.objects.get()
        self.assertEqual(message.conversation.contact.numero, "+2348012345678")
        self.assertFalse(BusinessWhatsAppContact.objects.filter(business=official.business).exists())

        self.assertEqual(self.incoming("789", "987", message_id="tenant").status_code, 200)
        self.assertTrue(BusinessWhatsAppContact.objects.filter(business=tenant.business, phone="+2348012345678").exists())
        self.assertFalse(MessageWhatsApp.objects.filter(whatsapp_msg_id="tenant").exists())

    @patch("whatsapp_agent.tasks.WhatsAppService.envoyer_message")
    @patch("whatsapp_agent.sender.requests.get")
    def test_mass_campaign_uses_verified_meta_sender(self, lookup, send):
        lookup.return_value.json.return_value = {"id": "123", "display_phone_number": "+237 680 625 082"}
        campaign = Campagne.objects.create(nom="Test", message_template="Bonjour")
        contact = ContactWhatsApp.objects.create(numero="+33612345678", consent_marketing=True)
        campaign.destinataires_contacts.add(contact)
        message = MessageEnvoi.objects.create(campagne=campaign, numero_whatsapp=contact.numero, message_final="Bonjour")
        envoyer_message_task.run(message.pk)
        send.assert_not_called()
        message.refresh_from_db()
        self.assertEqual(message.statut, MessageEnvoi.STATUT_ECHEC)
        self.assertIn(ESHELLE_WHATSAPP_NUMBER, message.erreur)

        cache.clear()
        lookup.return_value.json.return_value = {"id": "123", "display_phone_number": "+237 687 156 257"}
        verify_official_sender()
        verify_official_sender()
        self.assertEqual(lookup.call_count, 2)
        self.assertEqual(lookup.call_args.args[0], "https://graph.facebook.com/v23.0/123")

    @override_settings(WHATSAPP_API_URL="https://graph.facebook.com/v23.0/999/messages")
    def test_inconsistent_meta_endpoint_is_rejected(self):
        with patch("whatsapp_agent.sender.requests.get") as lookup:
            with self.assertRaisesRegex(ValueError, "WHATSAPP_PHONE_ID"):
                verify_official_sender()
        lookup.assert_not_called()

    def test_public_records_update_without_merging_contact_histories(self):
        config = ParametrePlateforme.objects.create(
            telephone="+237 680 625 082", whatsapp="+237680625082",
            lien_whatsapp="https://wa.me/237680625082?text=Bonjour",
        )
        listing = BusinessProfile.objects.create(name="Test", whatsapp="680625082", phone="237699888888")
        original_contact = ContactWhatsApp.objects.create(numero="+237680625082")
        stdout = StringIO()
        call_command("update_eshelle_whatsapp", stdout=stdout)
        self.assertIn(": 4", stdout.getvalue())
        config.refresh_from_db()
        self.assertEqual(config.whatsapp, "+237680625082")
        call_command("update_eshelle_whatsapp", "--apply", stdout=StringIO())
        config.refresh_from_db()
        listing.refresh_from_db()
        original_contact.refresh_from_db()
        self.assertEqual(config.whatsapp, f"+{ESHELLE_WHATSAPP_NUMBER}")
        self.assertEqual(config.lien_whatsapp, f"https://wa.me/{ESHELLE_WHATSAPP_NUMBER}?text=Bonjour")
        self.assertEqual(listing.whatsapp, "687156257")
        self.assertEqual(listing.phone, "237699888888")
        self.assertEqual(original_contact.numero, "+237680625082")
