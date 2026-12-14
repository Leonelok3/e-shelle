import json
from datetime import time, timedelta
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from business.models import BusinessCatalogItem, BusinessProfile
from immobilier_cameroun.models import Bien, StatutBien
from payments.campay import reconcile_transaction
from salonhub.salons.models import OpeningHour, Salon, Service

from .inbox import _save_inbound
from .models import (
    BusinessWhatsAppActivation, BusinessWhatsAppBooking, BusinessWhatsAppConnection, BusinessWhatsAppContact,
    BusinessWhatsAppReplyJob, WhatsAppDraftOrder,
)
from .orchestrator import confirm_draft_order
from .reply_jobs import process_reply_job


@override_settings(WHATSAPP_COMMERCE_AI_ENABLED=True, CAMPAY_PUBLIC_BASE_URL="https://e-shelle.com")
class FollowUpTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="follow-up-owner")
        self.business = self.create_business("Agence Bonapriso", BusinessProfile.Module.IMMOBILIER)
        self.connection = BusinessWhatsAppConnection.objects.create(
            business=self.business, waba_id="follow-up-waba", phone_number_id="follow-up-number",
            status=BusinessWhatsAppConnection.Status.ACTIVE, agent_enabled=True,
        )
        self.connection.set_access_token("fake-test-token")
        self.connection.save(update_fields=["access_token_encrypted"])
        self.activation = BusinessWhatsAppActivation.objects.create(connection=self.connection, answer_hours=False)
        self.sender = "237699000065"
        self.counter = 0
        self.client.force_login(self.owner)

    def create_business(self, name, module):
        return BusinessProfile.objects.create(
            owner=self.owner, module=module, name=name, city="Douala",
            plan=BusinessProfile.Plan.BUSINESS, activation_status=BusinessProfile.ActivationStatus.ACTIVE,
            subscription_expires_at=timezone.now() + timedelta(days=7),
        )

    def listing(self, title):
        return Bien.objects.create(
            agence=self.business, proprietaire=self.owner, titre=title, ville="Douala", quartier="Bonapriso",
            prix=250000, statut=StatutBien.PUBLIE,
        )

    def send(self, text):
        self.counter += 1
        _, message, _ = _save_inbound(self.connection, {
            "from": self.sender, "id": f"follow-up-in-{self.counter}", "type": "text", "text": {"body": text},
        }, "Client test", timezone.now())
        with patch("whatsapp_commerce.inbox._request_meta", return_value={
            "messages": [{"id": f"follow-up-out-{self.counter}"}],
        }) as meta:
            self.assertTrue(process_reply_job(message.reply_job.pk))
        message.reply_job.refresh_from_db()
        return message.reply_job, meta.call_args.kwargs["payload"]["text"]["body"] if meta.called else ""

    def list_url(self):
        return reverse("whatsapp_commerce:follow_up_list", args=[self.business.pk])

    def cases(self, kind):
        response = self.client.get(self.list_url(), {"type": kind})
        self.assertContains(response, "À reprendre")
        return list(response.context["page"])

    def test_review_displays_latest_question_and_owner_can_close_it_without_changing_pause(self):
        listing = self.listing("Appartement Bonapriso")
        self.send(f"BIEN {listing.pk}")
        job, _ = self.send("Avez-vous le titre foncier ?")
        self.assertEqual(job.status, BusinessWhatsAppReplyJob.Status.REVIEW)
        [case] = self.cases("conversations")
        self.assertEqual(case.follow_up_property, listing)
        response = self.client.get(self.list_url())
        self.assertContains(response, 'href="?type=conversations" aria-current="page"')
        self.assertContains(response, f"?contact={case.message.contact_id}&amp;case={case.pk}#conversation")
        close_url = reverse("whatsapp_commerce:follow_up_close", args=[self.business.pk, "conversations", job.pk])
        other = self.create_business("Autre entreprise", BusinessProfile.Module.SERVICES)
        wrong_url = reverse("whatsapp_commerce:follow_up_close", args=[other.pk, "conversations", job.pk])
        self.assertEqual(self.client.post(wrong_url).status_code, 404)
        self.assertEqual(self.client.get(close_url).status_code, 405)
        self.assertEqual(self.client.post(close_url).status_code, 302)
        self.assertEqual(self.client.post(close_url).status_code, 302)
        self.assertEqual(self.cases("conversations"), [])
        self.assertContains(self.client.get(self.list_url(), {"type": "conversations"}), "Aucun dossier à reprendre")
        self.assertTrue(BusinessWhatsAppContact.objects.get(pk=case.message.contact_id).agent_paused)

    def test_no_slots_creates_one_case_per_listing_and_confirmation_closes_the_correct_case(self):
        first = self.listing("Appartement A")
        second = self.listing("Appartement B")
        salon = Salon.objects.create(owner=self.owner, name="Agenda test", city="Douala", whatsapp_number=self.sender)
        service = Service.objects.create(salon=salon, name="Visite", price=0, duration_minutes=60)
        self.activation.booking_service = service
        self.activation.save(update_fields=["booking_service"])
        _, reply = self.send(f"Je souhaite visiter le BIEN {first.pk}")
        self.assertIn("Aucun créneau disponible", reply)
        _, reply = self.send("Aucun créneau ne me convient")
        self.assertIn("autre créneau", reply)
        self.send(f"Je souhaite visiter le BIEN {second.pk}")
        cases = self.cases("rendez-vous")
        self.assertEqual({case.follow_up_property_id for case in cases}, {first.pk, second.pk})
        self.assertEqual(len(cases), 2)
        self.assertFalse(cases[0].message.contact.agent_paused)
        day = timezone.localdate() + timedelta(days=1)
        OpeningHour.objects.create(salon=salon, weekday=day.weekday(), start_time=time(9), end_time=time(17))
        self.send(f"BIEN {first.pk}")
        _, reply = self.send(f"RDV {day} 09:00")
        self.assertIn("Visite confirmée", reply)
        self.assertEqual([case.follow_up_property_id for case in self.cases("rendez-vous")], [second.pk])

    def test_contact_reply_shares_the_business_numbers_without_calling_the_customer(self):
        self.business.phone = "+237 699 000 066"
        self.business.save(update_fields=["phone"])
        self.connection.display_phone_number = "+237 699 000 067"
        self.connection.save(update_fields=["display_phone_number"])
        job, reply = self.send("Je peux vous appeler directement ou sur WhatsApp ?")
        self.assertIn("Appel direct +237699000066", reply)
        self.assertIn("https://wa.me/237699000067", reply)
        self.assertIn("l’icône d’appel si elle est disponible", reply)
        self.assertNotIn(self.sender, reply)
        self.assertEqual(job.status, BusinessWhatsAppReplyJob.Status.SENT)
        self.assertEqual(self.cases("conversations"), [])

    def test_written_intake_works_without_a_model_and_preserves_the_customers_words(self):
        self.business.module = BusinessProfile.Module.SERVICES
        self.business.save(update_fields=["module"])
        self.activation.delete()
        first, question = self.send("Je ne peux pas causer au téléphone.")
        self.assertIn("De quoi avez-vous besoin", question)
        self.assertEqual(first.status, BusinessWhatsAppReplyJob.Status.SENT)
        self.assertEqual(self.cases("conversations"), [])

        need = "Deux places pour la formation du samedi, budget de 50 000 FCFA."
        case, reply = self.send(need)
        self.assertEqual(case.status, BusinessWhatsAppReplyJob.Status.REVIEW)
        self.assertEqual(case.follow_up_channel, BusinessWhatsAppReplyJob.FollowUpChannel.WHATSAPP)
        self.assertIn("ici sur WhatsApp", reply)
        self.assertIn("par écrit", reply)
        _, message, _ = _save_inbound(self.connection, {
            "from": self.sender, "id": "follow-up-extra-detail", "type": "text",
            "text": {"body": "Nous sommes disponibles après 14 h."},
        }, "Client test", timezone.now())
        self.assertFalse(BusinessWhatsAppReplyJob.objects.filter(message=message).exists())
        response = self.client.get(self.list_url(), {"type": "conversations"})
        self.assertContains(response, "Par écrit sur WhatsApp")
        self.assertContains(response, need)
        self.assertContains(response, "Nous sommes disponibles après 14 h.")

    def test_visit_details_in_multiple_messages_keep_one_open_case(self):
        listing = self.listing("Studio Bonapriso")
        self.send(f"BIEN {listing.pk}")
        initial, reply = self.send("Je souhaiterais une visite.")
        self.assertIn("Quel jour et à quelle heure", reply)
        self.send("16h30")
        self.send("Ce lundi. Est-ce possible ?")
        last, reply = self.send("Besoin d’une visite d’urgence s’il vous plaît")
        self.assertIn("J’ai ajouté vos précisions", reply)
        [case] = self.cases("rendez-vous")
        self.assertEqual(case.pk, last.pk)
        self.assertEqual(case.follow_up_property, listing)
        self.assertFalse(case.message.contact.agent_paused)
        _, reply = self.send("Allô ?")
        self.assertIn("en attente", reply)
        self.assertEqual([current.pk for current in self.cases("rendez-vous")], [last.pk])
        self.assertEqual(self.cases("conversations"), [])
        initial.refresh_from_db()
        self.assertIsNotNone(initial.follow_up_closed_at)
        response = self.client.get(self.list_url(), {"type": "rendez-vous"})
        self.assertContains(response, "16h30")
        self.assertContains(response, "Ce lundi. Est-ce possible ?")
        self.assertFalse(BusinessWhatsAppBooking.objects.filter(contact=case.message.contact).exists())
        inbox = reverse("whatsapp_commerce:business_dashboard", args=[self.business.pk])
        with patch("whatsapp_commerce.inbox._request_meta") as meta:
            response = self.client.get(inbox, {"contact": case.message.contact_id, "case": case.pk})
        meta.assert_not_called()
        self.assertContains(response, "Fiche de reprise")
        self.assertContains(response, "Vérifier le créneau demandé")
        self.assertContains(response, "Insérer le brouillon")
        self.assertIn("bien reçu le créneau souhaité", response.context["handoff_brief"]["draft"])
        BusinessWhatsAppContact.objects.filter(pk=case.message.contact_id).update(last_inbound_at=timezone.now() - timedelta(hours=25))
        response = self.client.get(inbox, {"contact": case.message.contact_id, "case": case.pk})
        self.assertContains(response, "Fiche de reprise")
        self.assertNotContains(response, "Insérer le brouillon")

    def test_inbox_brief_opens_the_requested_case_and_scopes_its_messages(self):
        first = self.listing("Studio Bonapriso")
        second = self.listing("Villa Bonapriso")
        initial, _ = self.send(f"Je voudrais visiter le BIEN {first.pk}")
        self.send("Lundi 16h30")
        [first_case] = self.cases("rendez-vous")
        second_case, _ = self.send(f"Je voudrais visiter le BIEN {second.pk}")
        inbox = reverse("whatsapp_commerce:business_dashboard", args=[self.business.pk])
        response = self.client.get(inbox, {"contact": initial.message.contact_id, "case": first_case.pk})
        brief = response.context["handoff_brief"]
        self.assertEqual(brief["subject"], first.titre)
        self.assertEqual(brief["case"], first_case)
        self.assertNotIn(second_case.message_id, [message.pk for message in brief["messages"]])
        response = self.client.get(inbox, {"contact": initial.message.contact_id})
        self.assertEqual(response.context["handoff_brief"]["case"], second_case)
        other = BusinessWhatsAppContact.objects.create(business=self.business, phone="+237699000069")
        response = self.client.get(inbox, {"contact": other.pk, "case": first_case.pk})
        self.assertIsNone(response.context["handoff_brief"])

    def test_callback_brief_offers_the_requested_channel(self):
        case, _ = self.send("Pouvez-vous me rappeler demain ?")
        inbox = reverse("whatsapp_commerce:business_dashboard", args=[self.business.pk])
        response = self.client.get(inbox, {"contact": case.message.contact_id, "case": case.pk})
        self.assertContains(response, f'href="tel:+{self.sender}"')
        self.assertContains(response, "Rappeler le client")
        self.assertNotContains(response, "Insérer le brouillon")

    def test_service_without_agenda_keeps_the_request_in_appointments(self):
        self.business.module = BusinessProfile.Module.SERVICES
        self.business.save(update_fields=["module"])
        case, reply = self.send("Je voudrais un rendez-vous lundi à 16h30.")
        self.assertEqual(case.booking_help, BusinessWhatsAppReplyJob.BookingHelp.NO_AGENDA)
        self.assertIn("J’ai transmis le jour et l’heure souhaités", reply)
        self.assertEqual(self.cases("rendez-vous"), [case])
        self.assertEqual(self.cases("conversations"), [])
        self.assertNotIn("rendez-vous confirmé", reply.casefold())

    @patch("whatsapp_commerce.brain.call_llm")
    def test_sales_assistant_keeps_the_answer_to_a_specific_question(self, model):
        self.business.module = BusinessProfile.Module.SERVICES
        self.business.ai_credits = 2
        self.business.save(update_fields=["module", "ai_credits"])
        self.activation.delete()
        BusinessCatalogItem.objects.create(business=self.business, title="Diagnostic", price_label="3 000 XAF")
        answer = "The diagnostic costs 3,000 XAF."
        model.return_value = json.dumps({"intention": "qualification", "reponse": answer, "action_next": "aucune"})
        _, first = self.send("How much is the diagnostic?")
        _, second = self.send("Could you confirm the price for me?")
        self.assertEqual(first, answer)
        self.assertEqual(second, answer)
        self.assertEqual(model.call_count, 2)

    def test_payment_queue_follows_verified_status_and_manual_close_is_not_payment(self):
        item = BusinessCatalogItem.objects.create(business=self.business, title="Service test", price_label="3 000 XAF")
        contact = BusinessWhatsAppContact.objects.create(business=self.business, phone="+" + self.sender, consent_service=True)

        def order():
            draft = WhatsAppDraftOrder.objects.create(
                business=self.business, contact=contact, connection=self.connection, catalog_item=item,
                unit_price=3000, total_price=3000, status=WhatsAppDraftOrder.Status.AWAITING_CONFIRMATION,
            )
            return draft, confirm_draft_order(contact.phone, "oui", business=self.business)["transaction"]

        with override_settings(WHATSAPP_CAMPAY_BUSINESS_IDS=str(self.business.pk)):
            first, payment = order()
        self.assertEqual([case.pk for case in self.cases("paiements")], [first.pk])
        payment.ref_operateur = "follow-up-verification"
        payment.save(update_fields=["ref_operateur"])
        provider = Mock(mode="sandbox")
        provider.get_transaction.return_value = {
            "reference": payment.ref_operateur, "amount": "3000", "currency": "XAF", "status": "SUCCESSFUL",
        }
        reconcile_transaction(payment, provider)
        self.assertEqual([case.pk for case in self.cases("paiements")], [first.pk])
        provider.mode = "production"
        reconcile_transaction(payment, provider)
        self.assertEqual(self.cases("paiements"), [])

        second, manual_payment = order()
        close_url = reverse("whatsapp_commerce:follow_up_close", args=[self.business.pk, "paiements", second.pk])
        self.client.post(close_url)
        self.assertEqual(self.cases("paiements"), [])
        manual_payment.refresh_from_db()
        self.assertEqual(manual_payment.statut, "pending_awaiting_manual_validation")
