import hashlib
import hmac
import json
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from business.models import BusinessProfile
from germany_opportunities.models import AusbildungOffer, ScholarshipOpportunity
from jobs.models import CanadaJobOffer, CanadaScholarship
from .immigration_agent import IMMIGRATION_BUSINESS_ID, STATE_EVENT, is_immigration_inbox
from .immigration_opportunities import _agency_jobs
from .models import BusinessWhatsAppAudit, BusinessWhatsAppConnection, BusinessWhatsAppReplyJob
from .reply_jobs import process_reply_job


@override_settings(
    IMMIGRATION97_WHATSAPP_AGENT_ENABLED=True, WHATSAPP_COMMERCE_AI_ENABLED=True,
    IMMIGRATION97_WHATSAPP_PILOT_PHONE="+237699000068", IMMIGRATION97_WHATSAPP_PUBLIC_ENABLED=False,
    WHATSAPP_APP_SECRET="signed-immigration-test", WHATSAPP_PHONE_ID="central-phone",
)
class ImmigrationWhatsAppTests(TestCase):
    def setUp(self):
        owner = get_user_model().objects.create_user(username="immigration-whatsapp")
        self.business = BusinessProfile.objects.create(
            pk=IMMIGRATION_BUSINESS_ID, owner=owner, name="Immigration97", public_slug="immigration-public-profile",
            module=BusinessProfile.Module.SERVICES,
            plan=BusinessProfile.Plan.BUSINESS, activation_status=BusinessProfile.ActivationStatus.ACTIVE,
            subscription_expires_at=timezone.now() + timedelta(days=7), ai_credits=5,
        )
        self.connection = BusinessWhatsAppConnection.objects.create(
            business=self.business, waba_id="imm-wa", phone_number_id="imm-id",
            display_phone_number="+237 693 649 944", status=BusinessWhatsAppConnection.Status.ACTIVE,
            agent_enabled=True, phone_registered=True, webhook_subscribed=True,
        )
        self.connection.set_access_token("test-immigration-token")
        self.connection.save(update_fields=["access_token_encrypted"])
        self.counter = 0

    def receive(self, text, sender="237699000068", *, message_id=None, phone_id=None):
        self.counter += 1
        message_id = message_id or f"immigration-test-in-{self.counter}"
        event = json.dumps({"object": "whatsapp_business_account", "entry": [{
            "id": self.connection.waba_id, "changes": [{"field": "messages", "value": {
                "metadata": {"phone_number_id": phone_id or self.connection.phone_number_id},
                "messages": [{"id": message_id, "from": sender, "type": "text",
                              "timestamp": str(int(timezone.now().timestamp())), "text": {"body": text}}],
            }}],
        }]}).encode()
        signature = hmac.new(settings.WHATSAPP_APP_SECRET.encode(), event, hashlib.sha256).hexdigest()
        response = self.client.post(reverse("whatsapp_agent:wa_webhook"), event, content_type="application/json",
                                    HTTP_X_HUB_SIGNATURE_256=f"sha256={signature}")
        self.assertEqual(response.status_code, 200)
        return BusinessWhatsAppReplyJob.objects.filter(message__wa_message_id=message_id).first()

    def reply(self, text, sender="237699000068"):
        job = self.receive(text, sender)
        self.assertIsNotNone(job)
        with patch("whatsapp_commerce.inbox._request_meta", return_value={
            "messages": [{"id": f"immigration-test-out-{self.counter}"}],
        }) as meta:
            self.assertTrue(process_reply_job(job.pk))
            self.assertFalse(process_reply_job(job.pk))
        job.refresh_from_db()
        meta.assert_called_once()
        self.assertEqual(meta.call_args.args[1], "imm-id/messages")
        return job, meta.call_args.kwargs["payload"]["text"]["body"]

    @override_settings(IMMIGRATION97_WHATSAPP_AGENT_ENABLED=False, WHATSAPP_CAMPAY_BUSINESS_IDS="")
    def test_quote_manual_payment_never_marks_paid_or_accepts_wrong_contact(self):
        from .immigration_catalog import install
        from .models import BusinessWhatsAppActivation, ServiceInquiry, WhatsAppQuote, WhatsAppDraftOrder
        from .quote_views import accept_quote
        from .order_operations import paid_orders
        from .training_engine import trained_reply

        BusinessWhatsAppActivation.objects.create(connection=self.connection, opening_hours="9h à 17h",
                                                  activated_at=timezone.now()-timedelta(days=1))
        self.business.ai_credits = 0
        self.business.activation_status = BusinessProfile.ActivationStatus.DEMO
        self.business.save()
        install()
        self.reply("DEVIS CV")
        inquiry = ServiceInquiry.objects.get()
        contact = inquiry.job.message.contact
        quote = WhatsAppQuote.objects.create(contact=contact, subject=inquiry.item.title, amount=5000, currency="XAF",
                                              status="sent", valid_until=timezone.localdate())
        inquiry.quote = quote
        inquiry.save()
        command = "ACCEPTER DEVIS "+quote.code
        other = self.business.whatsapp_contacts.create(phone="+237699111111", consent_service=True)
        accept_quote(other, command)
        self.assertFalse(WhatsAppDraftOrder.objects.exists())
        _, answer = self.reply(command)
        self.assertIn("Paiement en attente", answer)
        self.assertNotIn("https://", answer)
        draft = WhatsAppDraftOrder.objects.get()
        self.assertFalse(paid_orders(WhatsAppDraftOrder.objects.all()).exists())
        self.assertEqual(draft.payment_transaction.statut, "pending_awaiting_manual_validation")
        self.connection.agent_catalog_items.remove(inquiry.item)
        self.assertNotIn("DEVIS CV", trained_reply(self.business, self.connection, "SERVICE CV", history=[]) or "")

    @override_settings(IMMIGRATION97_WHATSAPP_AGENT_ENABLED=False, WHATSAPP_CAMPAY_BUSINESS_IDS="58",
                       CAMPAY_PUBLIC_BASE_URL="https://e-shelle.com")
    def test_service_catalog_to_accepted_quote_and_sandbox_payment(self):
        from urllib.parse import urlsplit
        from unittest.mock import Mock
        from .immigration_catalog import install, SERVICES
        from .models import BusinessWhatsAppActivation, ServiceInquiry, WhatsAppDraftOrder
        from .quote_views import accept_quote
        from .training_engine import trained_reply
        from payments.campay import reconcile_transaction

        BusinessWhatsAppActivation.objects.create(connection=self.connection, opening_hours="9h à 17h",
                                                  activated_at=timezone.now()-timedelta(days=1))
        install()
        install()
        self.assertEqual(self.connection.agent_catalog_items.count(), 8)
        self.assertEqual(self.business.catalog_items.count(), 8)
        for code, (title, *_) in SERVICES.items():
            self.assertIn(title, trained_reply(self.business, self.connection, "SERVICE "+code, history=[]))
        trained_reply(self.business, self.connection, "DEVIS CV", history=[])
        self.assertFalse(ServiceInquiry.objects.exists())
        _, menu = self.reply("Catalogue")
        self.assertIn("Lebenslauf", menu)
        _, info = self.reply("Combien coûte le TCF ?")
        self.assertIn("DEVIS TCF", info)
        self.assertIn("Aucun paiement", trained_reply(
            self.business, self.connection, "Je voudrais un devis pour le TCF", history=[]))
        self.assertFalse(ServiceInquiry.objects.exists())
        _, response = self.reply("DEVIS TCF")
        self.assertIn("Aucun paiement", response)
        inquiry = ServiceInquiry.objects.get()
        self.client.force_login(self.business.owner)
        url = reverse("whatsapp_commerce:quotes", args=[self.business.pk])
        self.assertContains(self.client.get(url), "Demandes WhatsApp")
        pilot = self.client.get(reverse("whatsapp_commerce:workspace", args=[self.business.pk]))
        self.assertContains(pilot, "wa.me/237693649944?text=SERVICE%20", count=8)
        self.assertContains(pilot, "Demandes à chiffrer · 1")
        self.business.activation_status = BusinessProfile.ActivationStatus.DEMO
        self.business.whatsapp = "+237693649944"
        self.business.save()
        shared = self.client.get(reverse("whatsapp_commerce:offer_report", args=[self.business.pk]))
        self.assertContains(shared, 'data-url="https://wa.me/237693649944?text=CATALOGUE"')
        for code in SERVICES:
            self.assertContains(shared, 'data-url="https://wa.me/237693649944?text=SERVICE%20'+code+'"')
        form_url = url+"?demande="+str(inquiry.pk)
        data = {"description": "Séance test", "amount": "4000", "currency": "USD",
                "valid_until": str(timezone.localdate()+timedelta(days=2))}
        self.assertEqual(self.client.post(form_url, data).status_code, 302)
        self.assertEqual(self.client.post(form_url, data).status_code, 404)
        inquiry.refresh_from_db()
        quote = inquiry.quote
        self.assertEqual(quote.currency, "XAF")
        self.assertEqual(quote.subject, inquiry.item.title)
        with patch("whatsapp_commerce.quote_views.send_business_reply") as send:
            self.client.post(reverse("whatsapp_commerce:quote_update", args=[self.business.pk, quote.pk]), {"action": "send"})
            send.assert_called_once()
        self.assertFalse(WhatsAppDraftOrder.objects.exists())
        command = "ACCEPTER DEVIS "+quote.code
        _, answer = self.reply(command)
        self.assertIn("Paiement en attente", answer)
        accept_quote(quote.contact, command)
        draft = WhatsAppDraftOrder.objects.get()
        payment = draft.payment_transaction
        self.assertEqual(payment.montant, 4000)
        self.assertEqual(payment.methode, "campay")
        self.assertContains(self.client.get(url), "Voir la commande")
        path = urlsplit(answer.splitlines()[-1]).path
        with patch("payments.views.CampayClient") as provider:
            provider.return_value.mode = "sandbox"
            provider.return_value.create_payment_link.return_value = ("https://www.campay.net/pay/mock", "test-reference")
            self.assertEqual(self.client.post(path).status_code, 302)
        payment.refresh_from_db()
        api = Mock(mode="sandbox")
        api.get_transaction.return_value = {"reference": payment.ref_operateur, "currency": "XAF",
                                            "amount": "4000", "status": "SUCCESSFUL"}
        reconcile_transaction(payment, api)
        self.assertContains(self.client.get(path), "Paiement de test vérifié")

    @override_settings(IMMIGRATION97_WHATSAPP_AGENT_ENABLED=False)
    @patch("whatsapp_commerce.immigration_agent.call_llm")
    def test_mixed_storefront_public_links_do_not_pause_or_start_private_coaching(self, model):
        from .models import BusinessWhatsAppActivation

        self.business.module = BusinessProfile.Module.IMMOBILIER
        self.business.save(update_fields=["module"])
        BusinessWhatsAppActivation.objects.create(connection=self.connection, answer_hours=False)
        for question, expected in (
            ("Bonjour", "BIENS"),
            ("Immigration", "Canada"),
            ("Je veux immigrer", "Allemagne"),
            ("Bonjour je peux avoir des informations sur les programmes de voyage ?", "Canada"),
            ("Je veux immigrer au canada", reverse("canada_resume:programs_hub")),
            ("Études", reverse("canada_resume:program_study")),
            ("Allemagne", reverse("allemagne_travel_project")),
        ):
            job, reply = self.reply(question, sender="237699000069")
            self.assertEqual(job.status, job.Status.SENT, question)
            self.assertFalse(job.message.contact.agent_paused)
            self.assertIn(expected, reply)
        model.assert_not_called()
        self.assertFalse(BusinessWhatsAppAudit.objects.filter(event_type=STATE_EVENT).exists())
        job, _ = self.reply("Je veux parler à un conseiller pour immigrer", sender="237699000069")
        self.assertEqual(job.status, job.Status.REVIEW)
        self.assertTrue(job.message.contact.agent_paused)

    @override_settings(IMMIGRATION97_WHATSAPP_AGENT_ENABLED=False)
    def test_services_greeting_and_guidance_without_estate_or_private_coaching(self):
        from .models import BusinessWhatsAppActivation

        BusinessWhatsAppActivation.objects.create(connection=self.connection, answer_hours=False)
        for question, expected in (
            ("Bonjour", "Immigration 97"),
            ("Je souhaite avoir des informations sur vos programmes d’immigration", "Canada"),
            ("Canada", reverse("canada_resume:programs_hub")),
            ("Études", reverse("canada_resume:program_study")),
            ("Merci", "Avec plaisir"),
        ):
            job, answer = self.reply(question)
            self.assertEqual(job.status, job.Status.SENT)
            self.assertIn(expected, answer)
            self.assertNotIn("BIENS", answer)
        self.assertFalse(BusinessWhatsAppAudit.objects.filter(event_type=STATE_EVENT).exists())

    @override_settings(IMMIGRATION97_WHATSAPP_AGENT_ENABLED=False)
    def test_training_with_no_credits_and_real_client_phrasing(self):
        from .models import BusinessWhatsAppActivation
        BusinessWhatsAppActivation.objects.create(connection=self.connection, answer_hours=False)
        self.business.ai_credits = 0
        self.business.save(update_fields=["ai_credits"])
        for question, expected in (
            ("Bonjour", "Immigration 97"),
            ("je suis intéressé par le canada", "programmes/"),
            ("je souhaite me preparer au tcf", reverse("preparation_tests:tcf_daily")),
            ("je veux la lecons du jour tcf canada", reverse("preparation_tests:tcf_daily")),
            ("je veux adapter mon cv", reverse("canada_resume:dashboard")),
            ("et en Allemagne ?", reverse("lebenslauf:dashboard")),
            ("je recherche un emploi", "arbeitsagentur.de"),
            ("actualité immigration Allemagne", "make-it-in-germany.com/en/advice-support/news"),
            ("les actualités Canada", reverse("jobs:canada_news")),
            ("apprendre l’allemand", reverse("germanprep:exam_hub")),
            ("Je cherche une Ausbildung", reverse("germany_opportunities:catalogue")),
            ("Menu", "Trouver un emploi"),
            ("2", "Pour quel pays"),
            ("Canada", reverse("jobs:canada_jobs")),
            ("électricien", "électricien"),
        ):
            job, answer = self.reply(question)
            self.assertEqual(job.status, job.Status.SENT, question)
            self.assertIn(expected, answer)
            self.assertFalse(job.message.contact.agent_paused)

    @override_settings(IMMIGRATION97_WHATSAPP_AGENT_ENABLED=False)
    def test_owner_private_draft_preview_publish_pause_and_import(self):
        from .models import BusinessWhatsAppActivation
        from django.core.files.uploadedfile import SimpleUploadedFile
        BusinessWhatsAppActivation.objects.create(connection=self.connection, answer_hours=False)
        url = reverse("whatsapp_commerce:training", args=[self.business.pk])
        self.client.force_login(self.business.owner)
        self.assertContains(self.client.get(url), "Entraîner mon agent")
        self.assertContains(self.client.post(url, {"action": "simulate", "question": "Canada\nJe veux adapter mon CV"}), reverse("canada_resume:dashboard"))
        self.client.post(url, {"action": "settings", "greeting": "Bienvenue chez nous", "instructions": "Vouvoiement"})
        self.assertEqual(self.reply("Bonjour")[1], "Bienvenue chez nous")
        self.client.post(url, {"action": "save", "questions": "Je veux adapter mon CV", "answer": "Voici le guide privé", "link": "https://example.org/cv"})
        row = self.business.agent_answers.get()
        self.assertFalse(row.published)
        payload = {"lesson": row.pk, "action": "simulate", "question": "Je veux adapter mon CV"}
        self.assertContains(self.client.post(url, payload), "Voici le guide privé")
        self.assertNotIn("guide privé", self.reply("Je veux adapter mon CV")[1])
        self.client.post(url, {"lesson": row.pk, "action": "publish"})
        self.assertIn("guide privé", self.reply("Je veux adaptér mon CV !")[1])
        self.client.post(url, {"lesson": row.pk, "action": "pause"})
        self.assertNotIn("guide privé", self.reply("Je veux adapter mon CV")[1])
        upload = SimpleUploadedFile("test.csv", b"question,reponse,lien\nQuand commence le cours ?,Lundi,\n")
        self.client.post(url, {"action": "import", "file": upload})
        self.assertEqual(self.business.agent_answers.filter(published=False).count(), 2)
        self.client.force_login(get_user_model().objects.create_user(username="third"))
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, payload).status_code, 404)

    def test_travel_question_starts_enabled_coach(self):
        job, reply = self.reply("Bonjour je peux avoir des informations sur les programmes de voyage ?")
        self.assertEqual(job.status, job.Status.SENT)
        self.assertIn("Canada ou Allemagne", reply)
        self.assertTrue(BusinessWhatsAppAudit.objects.filter(event_type=STATE_EVENT).exists())

    def test_inbox_draft_switches_topic_without_changing_the_selected_property(self):
        from immobilier_cameroun.models import Bien, StatutBien

        self.business.module = BusinessProfile.Module.IMMOBILIER
        self.business.save(update_fields=["module"])
        listing = Bien.objects.create(agence=self.business, proprietaire=self.business.owner,
            titre="Studio du quartier", ville="Douala", quartier="Bonapriso", prix=120000,
            description="Studio de démonstration", statut=StatutBien.PUBLIE)
        contact = self.receive("Immigration").message.contact
        contact.selected_property = listing
        contact.agent_paused = True
        contact.save()
        self.client.force_login(self.business.owner)
        path = reverse("whatsapp_commerce:business_dashboard", args=[self.business.pk])
        with patch("whatsapp_commerce.inbox._request_meta") as meta:
            page = self.client.get(path, {"contact": contact.pk})
            meta.assert_not_called()
        self.assertContains(page, "Votre projet concerne-t-il le Canada ou l’Allemagne")
        self.assertNotContains(page, listing.titre)
        self.assertIn("no-store", page["Cache-Control"])
        contact.refresh_from_db()
        self.assertEqual(contact.selected_property_id, listing.pk)
        self.assertTrue(contact.agent_paused)
        self.receive("Je veux visiter le studio")
        self.assertContains(self.client.get(path, {"contact": contact.pk}), listing.titre)

    def test_signed_conversation_quiz_and_handoff_remain_on_the_exact_inbox(self):
        self.assertIsNone(self.receive("Bonjour", phone_id="other-number"))
        job, menu = self.reply("Immigration")
        self.assertIn("Immigration97", menu)
        self.assertNotIn("IMMOBILIER", menu)
        self.assertEqual(job.status, job.Status.SENT)
        self.assertEqual(self.receive("Immigration", message_id=job.message.wa_message_id).pk, job.pk)
        self.assertIn("TCF Canada", self.reply("TCF")[1])
        self.assertIn("Bonne réponse", self.reply("B")[1])
        self.assertIn("SUIVANT", self.reply("A")[1])
        self.assertIn("2/2", self.reply("Suivant")[1])
        self.assertIn(reverse("preparation_tests:tcf_hub"), self.reply("COURS")[1])
        other = self.receive("B", sender="237699000069")
        with patch("whatsapp_commerce.reply_jobs._run_sales_agent", return_value=other.Status.SKIPPED) as existing:
            self.assertTrue(process_reply_job(other.pk))
        existing.assert_called_once()
        self.assertIsNone(self.receive("STOP", sender="237699000069"))
        self.assertIsNone(self.receive("TCF", sender="237699000069"))
        job, message = self.reply("HUMAIN")
        self.assertIn("équipe Immigration97", message)
        self.assertEqual(job.status, job.Status.REVIEW)
        self.assertEqual(job.follow_up_channel, job.FollowUpChannel.WHATSAPP)
        self.assertTrue(job.message.contact.agent_paused)
        self.assertIsNone(self.receive("Nouvelle question"))
        self.assertFalse(BusinessWhatsAppAudit.objects.filter(event_type=STATE_EVENT, contact=None).exists())

    @patch("whatsapp_commerce.immigration_agent.call_llm", return_value="On peut commencer par regarder le parcours études.")
    def test_ai_sends_official_links_and_keeps_context_with_privacy_and_cost_limits(self, model):
        _, answer = self.reply("Je souhaite étudier au Canada, quelles étapes suivre ?")
        self.assertIn("https://www.canada.ca/", answer)
        self.assertIn("parcours études", answer)
        self.assertIn("Canada", self.reply("Et ensuite, par quoi commencer ?")[1])
        self.assertIn("étudier au Canada", json.loads(model.call_args.args[1])["question_precedente"])
        self.assertIn("confidentialité", self.reply("Mon numéro de passeport est AB1234567")[1])
        self.assertIn("Source officielle", self.reply("Combien coûtent les frais ?")[1])
        self.assertEqual(model.call_count, 2)

        self.assertIn("Expression écrite", self.reply("Écrit IELTS")[1])
        self.assertIn("parcours études", self.reply("Dear Sir, I would like to learn English at your centre in Canada.")[1])
        self.business.refresh_from_db()
        self.assertEqual(self.business.ai_credits, 2)

    def test_readiness_is_read_only_and_feature_flag_does_not_match_other_connections(self):
        out = StringIO()
        call_command("check_immigration_whatsapp", stdout=out)
        self.assertIn("Connexion Immigration97 prête", out.getvalue())
        self.assertTrue(is_immigration_inbox(self.connection))
        self.connection.business_id = 59
        self.assertFalse(is_immigration_inbox(self.connection))
        self.connection.business_id = IMMIGRATION_BUSINESS_ID
        self.connection.display_phone_number = "+237 687 156 257"
        self.assertFalse(is_immigration_inbox(self.connection))
        self.connection.save(update_fields=["display_phone_number"])
        with self.assertRaisesMessage(CommandError, "ne confirme pas le numéro"):
            call_command("check_immigration_whatsapp")

    def test_property_requests_and_non_pilot_contacts_continue_in_existing_flow(self):
        from .models import BusinessWhatsAppActivation

        self.business.module = BusinessProfile.Module.IMMOBILIER
        self.business.save(update_fields=["module"])
        BusinessWhatsAppActivation.objects.create(connection=self.connection, answer_hours=False)

        def check_existing(text, sender="237699000068"):
            job = self.receive(text, sender)
            with patch("whatsapp_commerce.reply_jobs._respond_with_scope", return_value=job.Status.SKIPPED) as existing:
                self.assertTrue(process_reply_job(job.pk))
            existing.assert_called_once()

        check_existing("Bonjour")
        check_existing("TCF", sender="237699000069")
        self.assertIn("TCF Canada", self.reply("TCF")[1])
        check_existing("Je cherche un appartement à louer à Douala")
        self.assertEqual(BusinessWhatsAppAudit.objects.filter(event_type=STATE_EVENT).first().action, "exit")
        check_existing("Je peux visiter demain ?")
        with override_settings(IMMIGRATION97_WHATSAPP_PILOT_PHONE="", IMMIGRATION97_WHATSAPP_PUBLIC_ENABLED=False):
            check_existing("Immigration")
        with override_settings(IMMIGRATION97_WHATSAPP_PILOT_PHONE="", IMMIGRATION97_WHATSAPP_PUBLIC_ENABLED=True):
            self.assertIn("Bonjour", self.reply("Immigration", sender="237699000069")[1])

    @patch("whatsapp_commerce.immigration_opportunities._agency_jobs")
    def test_job_search_uses_live_catalogue_rows_and_distinguishes_employment_from_training(self, german_jobs):
        today = timezone.localdate()
        common = {"company": "Atelier public", "city": "Montréal", "province": "Québec"}
        CanadaJobOffer.objects.create(ref_nr="live-1", title="Électricien de chantier", source_posted_date=today,
                                     url_apply="https://www.jobbank.gc.ca/jobsearch/jobposting/11", **common)
        CanadaJobOffer.objects.create(ref_nr="expired", title="Électricien poste expiré", deadline=(today - timedelta(days=1)).isoformat(),
                                     url_apply="https://www.jobbank.gc.ca/jobsearch/jobposting/12", **common)
        CanadaJobOffer.objects.create(ref_nr="other", title="Plombier de chantier", source_posted_date=today,
                                     url_apply="https://www.jobbank.gc.ca/jobsearch/jobposting/13", **common)
        training_offer = AusbildungOffer.objects.create(ref_nr="training-1", title="Elektroniker für Betriebstechnik",
                                                 company="Werkstatt", city="Berlin", url_apply="https://www.arbeitsagentur.de/")
        german_jobs.return_value = [("job-123", "Elektroniker Stelle", "Werkstatt", "Berlin", today)]

        _, results = self.reply("Je suis électricien, il y a de nouvelles offres d’emploi au Canada ou en Allemagne ?")
        self.assertIn("Électricien de chantier", results)
        self.assertIn("Elektroniker Stelle", results)
        self.assertIn("jobsuche/jobdetail/job-123", results)
        self.assertNotIn("poste expiré", results)
        self.assertNotIn("Plombier", results)
        self.assertNotIn(reverse("germany_opportunities:offer_detail", args=[training_offer.pk]), results)
        german_jobs.assert_called_once_with("Elektroniker")

        _, training = self.reply("Offres Ausbildung électricien")
        self.assertIn("formation en alternance", training)
        self.assertIn(reverse("germany_opportunities:offer_detail", args=[training_offer.pk]), training)
        self.assertNotIn("Elektroniker Stelle", training)
        german_jobs.assert_called_once()

    @patch("whatsapp_commerce.immigration_opportunities._agency_jobs", return_value=None)
    def test_search_followup_remembers_the_trade_and_source_failure_has_an_official_fallback(self, german_jobs):
        self.assertIn("Aucun résultat", self.reply("Emploi électricien au Canada")[1])
        _, answer = self.reply("Et en Allemagne ?")
        self.assertIn("électricien", answer)
        self.assertIn("https://www.arbeitsagentur.de/jobsuche/", answer)
        self.assertIn("pas pu confirmer des résultats", answer)
        german_jobs.assert_called_once_with("Elektroniker")

    @patch("whatsapp_commerce.immigration_opportunities.requests.get")
    def test_employment_source_uses_the_job_filter_and_reuses_the_response(self, fetch):
        cache.clear()
        self.addCleanup(cache.clear)
        today = timezone.localdate()
        fetch.return_value.status_code = 200
        fetch.return_value.json.return_value = {"stellenangebote": [
            {"referenznummer": "test-123", "stellenangebotsTitel": "Elektroniker", "arbeitgeber": {"name": "Werkstatt"},
             "stellenlokationen": [{"adresse": {"ort": "Berlin"}}], "aktuelleVeroeffentlichungsdatum": today.isoformat()},
            {"refnr": "training-456", "titel": "Ausbildung Elektroniker"},
            {"refnr": "bad link", "titel": "Unzulässige Referenz"},
        ]}
        expected = [("test-123", "Elektroniker", "Werkstatt", "Berlin", today)]
        self.assertEqual(_agency_jobs("Elektroniker"), expected)
        self.assertEqual(_agency_jobs("Elektroniker"), expected)
        fetch.assert_called_once()
        self.assertEqual(fetch.call_args.kwargs["params"]["angebotsart"], 1)
        self.assertFalse(fetch.call_args.kwargs["allow_redirects"])

    def test_scholarships_and_project_links_come_from_existing_public_spaces(self):
        today = timezone.localdate()
        CanadaScholarship.objects.create(ref_nr="grant-ca", title="Bourse Canada ouverte", provider="Université",
                                         deadline=(today + timedelta(days=1)).isoformat(), url_apply="https://example.org/grant-ca")
        ScholarshipOpportunity.objects.create(title="Bourse Allemagne ouverte", provider="DAAD", level="master",
                                              deadline=today + timedelta(days=1), url="https://example.org/grant-de")
        self.assertIn("Bourse Canada ouverte", self.reply("Bourses au Canada")[1])
        self.assertIn("Bourse Allemagne ouverte", self.reply("Bourses Allemagne")[1])
        self.assertIn(reverse("canada_resume:dashboard"), self.reply("CV canadien")[1])
        self.assertIn(reverse("lebenslauf:dashboard"), self.reply("CV allemand")[1])

    def test_germany_public_support_points_to_the_immigration_number(self):
        for route in ("allemagne_hub", "germany_opportunities:catalogue", "germanprep:home"):
            with self.subTest(route=route):
                response = self.client.get(reverse(route))
                self.assertContains(response, "https://wa.me/237693649944?text=Immigration%20Allemagne")
        response = self.client.get(reverse("home"))
        self.assertNotContains(response, "?text=Immigration%20Allemagne")
