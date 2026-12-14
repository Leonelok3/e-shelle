import os
import json
import hashlib
import hmac
from unittest.mock import Mock, patch

import requests
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from business.models import BusinessCatalogItem, BusinessProfile
from whatsapp_agent.models import Campagne, MessageEnvoi
from .inbox import _run_sales_agent, process_business_whatsapp_webhook, send_business_reply
from .models import (
	BusinessWhatsAppAudit,
	BusinessWhatsAppConnection,
	BusinessWhatsAppContact,
	BusinessWhatsAppMessage,
	BusinessCatalogWhatsAppSync,
	ProductView,
	ProductWhatsAppSync,
	ScheduledBusinessWhatsAppMessage,
	WhatsAppDraftOrder,
	WhatsAppProviderReferral,
)
from .onboarding import (
	MetaOnboardingError,
	connect_business,
	get_assigned_applications,
	sync_existing_waba,
)
from .services import get_whatsapp_schema_extension, send_abandoned_cart_whatsapp, sync_product_to_whatsapp_catalog
from .entitlements import whatsapp_entitlements
from .automations import (
	schedule_sales_follow_ups,
	schedule_template_follow_up,
	send_due_template_follow_ups,
)
from .brain import generate_sales_decision
from .orchestrator import confirm_draft_order
from boutique.models import Commande, LigneCommande
from payments.models import Transaction
from .orchestrator import can_create_order
from .campaigns import (
	_connection_for_business,
	accept_njangi_invitation,
	lancer_njangi_achat,
	send_vocal_campaign,
)
from njangi.models import NjangiAchatGroupe, NjangiAchatParticipation


class BusinessWhatsAppTests(TestCase):
	def setUp(self):
		user_model = get_user_model()
		self.owner = user_model.objects.create_user(username="wa-owner", password="not-used")
		self.other_owner = user_model.objects.create_user(username="wa-other", password="not-used")
		self.business = BusinessProfile.objects.create(
			owner=self.owner,
			module=BusinessProfile.Module.GENERAL,
			name="Boutique A",
		)
		self.other_business = BusinessProfile.objects.create(
			owner=self.other_owner,
			module=BusinessProfile.Module.GENERAL,
			name="Boutique B",
		)

	def create_verified_provider_payment(self, business):
		business.plan = BusinessProfile.Plan.BUSINESS
		business.activation_status = BusinessProfile.ActivationStatus.ACTIVE
		business.subscription_expires_at = timezone.now() + timezone.timedelta(days=30)
		business.is_trial = False
		business.save(update_fields=[
			"plan",
			"activation_status",
			"subscription_expires_at",
			"is_trial",
			"updated_at",
		])
		return Transaction.objects.create(
			utilisateur=business.owner,
			type_tx="abonnement",
			methode="campay",
			montant="3000",
			devise="XAF",
			statut="pending_awaiting_manual_validation",
			ref_operateur="verified-provider-payment",
			metadata={
				"product_type": "provider_whatsapp_onboarding",
				"provider_whatsapp_business_id": business.pk,
				"provider_whatsapp_activated_at": timezone.now().isoformat(),
				"campay": {
					"provider_status": "SUCCESSFUL",
					"verified_at": timezone.now().isoformat(),
				},
			},
		)

	def set_as_immigration_target(self):
		self.business.pk = 44
		self.business.public_slug = "immigration-canada-douala"
		self.business.save()

	@override_settings(WHATSAPP_COMMERCE_ENABLED=True)
	def test_tech_provider_dashboard_is_staff_only_and_lists_customer_accounts(self):
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="provider-dashboard-waba",
			phone_number_id="provider-dashboard-phone",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
			display_phone_number="+237 699 000 111",
		)
		connection.set_access_token("never-render-this-token")
		connection.save(update_fields=["access_token_encrypted"])

		response = self.client.get(reverse("whatsapp_commerce:tech_provider_dashboard"))
		self.assertEqual(response.status_code, 302)

		staff = get_user_model().objects.create_user(username="waba-provider-admin", is_staff=True)
		self.client.force_login(staff)
		response = self.client.get(reverse("whatsapp_commerce:tech_provider_dashboard"))

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, self.business.name)
		self.assertContains(response, "+237 699 000 111")
		self.assertNotContains(response, "never-render-this-token")

	@override_settings(WHATSAPP_COMMERCE_ENABLED=True)
	def test_provider_referral_click_is_recorded_before_whatsapp_redirect(self):
		response = self.client.get(reverse("whatsapp_commerce:provider_referral_click"))

		self.assertEqual(response.status_code, 302)
		self.assertTrue(response["Location"].startswith("https://wa.me/237687156257?text="))
		referral = WhatsAppProviderReferral.objects.get()
		self.assertEqual(referral.status, WhatsAppProviderReferral.Status.CLICKED)
		self.assertEqual(
			self.client.session["whatsapp_provider_referral_id"],
			referral.pk,
		)

		self.business.plan = BusinessProfile.Plan.BUSINESS
		self.business.subscription_expires_at = timezone.now() + timezone.timedelta(days=5)
		self.business.save(update_fields=["plan", "subscription_expires_at", "updated_at"])
		self.create_verified_provider_payment(self.business)
		self.client.force_login(self.owner)
		response = self.client.get(
			reverse("whatsapp_commerce:business_connect", args=[self.business.pk])
		)

		self.assertEqual(response.status_code, 200)
		referral.refresh_from_db()
		self.assertEqual(referral.status, WhatsAppProviderReferral.Status.ONBOARDING)
		self.assertEqual(referral.business, self.business)

	@override_settings(WHATSAPP_COMMERCE_ENABLED=True)
	@patch("whatsapp_commerce.views.refresh_connection_metadata")
	def test_provider_refresh_caches_meta_phone_status_without_exposing_token(self, refresh_meta):
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="provider-refresh-waba",
			phone_number_id="provider-refresh-phone",
		)
		connection.set_access_token("refresh-token-secret")
		connection.save(update_fields=["access_token_encrypted"])
		refresh_meta.return_value = {
			"id": "provider-refresh-phone",
			"display_phone_number": "+237 699 000 112",
			"verified_name": "Boutique A Verified",
			"status": "CONNECTED",
			"quality_rating": "GREEN",
			"whatsapp_business_manager_messaging_limit": "250",
		}
		staff = get_user_model().objects.create_user(username="waba-refresh-admin", is_staff=True)
		self.client.force_login(staff)

		response = self.client.post(
			reverse("whatsapp_commerce:tech_provider_refresh", args=[connection.pk])
		)

		self.assertRedirects(response, reverse("whatsapp_commerce:tech_provider_dashboard"))
		dashboard = self.client.get(reverse("whatsapp_commerce:tech_provider_dashboard"))
		connection.refresh_from_db()
		self.assertEqual(connection.display_phone_number, "+237 699 000 112")
		self.assertEqual(connection.meta_verified_name, "Boutique A Verified")
		self.assertEqual(connection.meta_phone_status, "CONNECTED")
		self.assertEqual(connection.meta_quality_rating, "GREEN")
		self.assertEqual(connection.meta_messaging_limit, "250")
		self.assertIsNotNone(connection.last_meta_sync_at)
		self.assertTrue(
			BusinessWhatsAppAudit.objects.filter(
				connection=connection,
				event_type="provider_metadata_refreshed",
			).exists()
		)
		self.assertNotContains(dashboard, "refresh-token-secret")
		audit = BusinessWhatsAppAudit.objects.get(
			connection=connection,
			event_type="provider_metadata_refreshed",
		)
		self.assertEqual(audit.details["staff_username"], staff.get_username())

	@override_settings(WHATSAPP_COMMERCE_ENABLED=True)
	@patch("whatsapp_commerce.views.resubscribe_connection_webhook")
	def test_provider_webhook_resubscribe_requires_explicit_confirmation(self, resubscribe):
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="provider-webhook-waba",
			phone_number_id="provider-webhook-phone",
			webhook_subscribed=False,
		)
		staff = get_user_model().objects.create_user(username="waba-webhook-admin", is_staff=True)
		self.client.force_login(staff)

		response = self.client.post(
			reverse("whatsapp_commerce:tech_provider_resubscribe", args=[connection.pk]),
			{"confirm": "wrong"},
		)

		self.assertRedirects(response, reverse("whatsapp_commerce:tech_provider_dashboard"))
		resubscribe.assert_not_called()
		connection.refresh_from_db()
		self.assertFalse(connection.webhook_subscribed)

		response = self.client.post(
			reverse("whatsapp_commerce:tech_provider_resubscribe", args=[connection.pk]),
			{"confirm": "RESUBSCRIBE"},
		)

		self.assertRedirects(response, reverse("whatsapp_commerce:tech_provider_dashboard"))
		resubscribe.assert_called_once_with(connection)
		connection.refresh_from_db()
		self.assertTrue(connection.webhook_subscribed)

	@override_settings(WHATSAPP_COMMERCE_ENABLED=True)
	@patch("whatsapp_commerce.views.deregister_connection_phone")
	def test_provider_phone_deregister_requires_company_name_and_audit(self, deregister):
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="provider-deregister-waba",
			phone_number_id="provider-deregister-phone",
			phone_registered=True,
			webhook_subscribed=True,
		)
		staff = get_user_model().objects.create_user(username="waba-deregister-admin", is_staff=True)
		self.client.force_login(staff)
		url = reverse("whatsapp_commerce:tech_provider_deregister", args=[connection.pk])

		response = self.client.post(url, {"confirm": "DEREGISTER", "business_name": "Wrong name"})
		self.assertRedirects(response, reverse("whatsapp_commerce:tech_provider_dashboard"))
		deregister.assert_not_called()

		response = self.client.post(
			url,
			{"confirm": "DEREGISTER", "business_name": self.business.name},
		)

		self.assertRedirects(response, reverse("whatsapp_commerce:tech_provider_dashboard"))
		deregister.assert_called_once_with(connection)
		connection.refresh_from_db()
		self.assertFalse(connection.phone_registered)
		self.assertTrue(connection.webhook_subscribed)
		self.assertEqual(connection.status, BusinessWhatsAppConnection.Status.ACTION_REQUIRED)
		self.assertEqual(connection.meta_phone_status, "DEREGISTERED")
		self.assertTrue(
			BusinessWhatsAppAudit.objects.filter(
				connection=connection,
				event_type="provider_phone_deregistered",
			).exists()
		)

	@override_settings(WHATSAPP_DRY_RUN=False)
	@patch("whatsapp_commerce.campaigns._request_meta")
	@patch("whatsapp_commerce.campaigns._generate_business_vocal")
	def test_vocal_pidgin_sends_via_business_waba(self, generate_audio, meta_request):
		self.create_verified_provider_payment(self.business)
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="vocal-waba",
			phone_number_id="vocal-phone",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
			phone_registered=True,
			webhook_subscribed=True,
		)
		connection.set_access_token("vocal-test-token")
		connection.save(update_fields=["access_token_encrypted"])
		self.business.language = BusinessProfile.Language.PIDGIN
		self.business.save(update_fields=["language", "updated_at"])
		product = BusinessCatalogItem.objects.create(
			business=self.business,
			title="Ciment 32.5",
			price_label="4850 FCFA",
			stock_quantity=120,
		)
		contact = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000041",
			marketing_opt_in=True,
			consent_marketing=True,
		)
		unconsented = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000042",
			marketing_opt_in=False,
			consent_marketing=False,
		)
		generate_audio.return_value.audio_file.url = "https://cdn.example/vocal.mp3"
		meta_request.return_value = {"messages": [{"id": "wamid-pidgin-audio"}]}

		result = send_vocal_campaign(self.business, [contact, unconsented], product, "pidgin")

		self.assertEqual(result["sent"], 1)
		self.assertEqual(result["skipped"], 1)
		self.assertEqual(meta_request.call_args.args[:2], ("POST", "vocal-phone/messages"))
		self.assertEqual(meta_request.call_args.kwargs["payload"]["type"], "audio")
		self.assertEqual(
			contact.messages.get(wa_message_id="wamid-pidgin-audio").language,
			"pidgin",
		)
		generate_audio.assert_called_once_with(self.business, product, "pidgin")

	@override_settings(WHATSAPP_DRY_RUN=True)
	def test_njangi_achat_atteint_prix_groupe(self):
		product = BusinessCatalogItem.objects.create(
			business=self.business,
			title="Ciment 32.5",
			price_label="4700 FCFA",
			prix_gros_xaf=4000,
			stock_quantity=1200,
		)
		group = NjangiAchatGroupe.objects.create(
			product=product,
			quantite_cible=1000,
			quantite_actuelle=950,
			prix_njangi="4000.00",
			prix_normal="4700.00",
			date_cloture=timezone.now() + timezone.timedelta(days=2),
		)
		shop = BusinessProfile.objects.create(
			owner=self.other_owner,
			module=BusinessProfile.Module.QUINCAILLERIE,
			name="Quincaillerie Akwa",
			city="Douala",
			district="Akwa",
		)
		self.create_verified_provider_payment(shop)
		connection = BusinessWhatsAppConnection.objects.create(
			business=shop,
			waba_id="njangi-waba",
			phone_number_id="njangi-phone",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
			phone_registered=True,
			webhook_subscribed=True,
		)
		connection.set_access_token("njangi-test-token")
		connection.save(update_fields=["access_token_encrypted"])
		contact = BusinessWhatsAppContact.objects.create(
			business=shop,
			phone="+237699000051",
			marketing_opt_in=True,
			consent_marketing=True,
			last_inbound_at=timezone.now(),
		)

		result = lancer_njangi_achat(group.pk)
		accepted = accept_njangi_invitation(contact, "OUI")

		group.refresh_from_db()
		participation = NjangiAchatParticipation.objects.get(achat_groupe=group, business=shop)
		self.assertEqual(result["sent"], 1)
		self.assertEqual(participation.status, NjangiAchatParticipation.Status.ACCEPTED)
		self.assertEqual(group.quantite_actuelle, 1000)
		self.assertEqual(group.status, NjangiAchatGroupe.Status.REACHED)
		self.assertEqual(group.progress_pct, 100)
		self.assertEqual(group.economie_par_boutique(), 35000)
		self.assertSetEqual(set(group.businesses_participants.all()), {shop})
		self.assertTrue(accepted["reached"])

	@patch("whatsapp_commerce.onboarding._request_meta")
	@patch("whatsapp_commerce.onboarding._exchange_signup_code", return_value="test-token")
	def test_coexistence_resolves_existing_phone_and_subscribes_without_registration(self, exchange, meta):
		meta.side_effect = [
			{"data": [{
				"id": "654321",
				"is_on_biz_app": True,
				"platform_type": "CLOUD_API",
				"display_phone_number": "+237 680 625 082",
			}]},
			{"success": True},
		]

		connection, active = connect_business(
			self.business, code="one-time-code", waba_id="123456",
			phone_number_id="", meta_business_id="", pin="", coexistence=True,
		)

		exchange.assert_called_once_with("one-time-code")
		self.assertTrue(active)
		self.assertTrue(connection.phone_registered)
		self.assertEqual(connection.phone_number_id, "654321")
		self.assertEqual(connection.display_phone_number, "+237 680 625 082")
		self.assertEqual(
			[call.args for call in meta.call_args_list],
			[("GET", "123456/phone_numbers"), ("POST", "123456/subscribed_apps")],
		)

	@patch("whatsapp_commerce.onboarding.requests.request")
	def test_embedded_signup_exchanges_token_registers_and_subscribes(self, request):
		responses = []
		for data in (
			{"access_token": "business-token-secret"},
			{"success": True},
			{"success": True},
		):
			response = Mock(ok=True)
			response.json.return_value = data
			responses.append(response)
		request.side_effect = responses

		with self.settings(
			WHATSAPP_TECH_PROVIDER_APP_ID="app-id",
			WHATSAPP_TECH_PROVIDER_APP_SECRET="app-secret",
			WHATSAPP_GRAPH_API_VERSION="v25.0",
		):
			connection, active = connect_business(
				self.business,
				code="one-time-code",
				waba_id="123456",
				phone_number_id="654321",
				meta_business_id="777",
				pin="123456",
			)

		self.assertTrue(active)
		self.assertEqual(connection.status, BusinessWhatsAppConnection.Status.ACTIVE)
		self.assertTrue(connection.phone_registered)
		self.assertTrue(connection.webhook_subscribed)
		self.assertNotIn("business-token-secret", connection.access_token_encrypted)
		self.assertEqual(request.call_count, 3)
		self.assertEqual(request.call_args_list[1].kwargs["json"]["pin"], "123456")
		self.assertTrue(request.call_args_list[2].args[1].endswith("/123456/subscribed_apps"))
		self.assertEqual(request.call_args_list[2].kwargs["headers"]["Authorization"], "Bearer business-token-secret")

	@patch("whatsapp_commerce.onboarding._request_meta")
	def test_existing_waba_sync_verifies_phone_and_waba_without_registering_phone(self, meta_request):
		self.set_as_immigration_target()
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="1415282143385478",
			phone_number_id="654321",
			meta_business_id="777",
		)
		connection.set_access_token("existing-waba-token")
		connection.save(update_fields=["access_token_encrypted"])
		meta_request.side_effect = [
			{
				"id": "654321",
				"display_phone_number": "+237 693 64 99 44",
				"verified_name": "E-Shelle Canada",
				"status": "CONNECTED",
				"quality_rating": "GREEN",
				"whatsapp_business_manager_messaging_limit": "250",
			},
			{"data": [{"id": "654321"}]},
			{"success": True},
		]

		with self.settings(
			WHATSAPP_WABA_ID="281884521842754",
			WHATSAPP_PHONE_NUMBER_ID="1224105114129043",
			WHATSAPP_ACCESS_TOKEN="primary-waba-token",
		):
			connection = sync_existing_waba(self.business)

		self.assertEqual(connection.waba_id, "1415282143385478")
		self.assertEqual(connection.phone_number_id, "654321")
		self.assertEqual(connection.status, BusinessWhatsAppConnection.Status.ACTIVE)
		self.assertTrue(connection.phone_registered)
		self.assertTrue(connection.webhook_subscribed)
		self.assertEqual(connection.meta_verified_name, "E-Shelle Canada")
		self.assertEqual(connection.display_phone_number, "+237 693 64 99 44")
		self.assertEqual(connection.meta_messaging_limit, "250")
		self.assertEqual(connection.get_access_token(), "existing-waba-token")
		self.assertNotIn("existing-waba-token", connection.access_token_encrypted)
		self.assertNotIn("primary-waba-token", connection.access_token_encrypted)
		self.client.force_login(self.owner)
		self.create_verified_provider_payment(self.business)
		dashboard = self.client.get(
			reverse("whatsapp_commerce:business_dashboard", args=[self.business.pk])
		)
		self.assertContains(dashboard, "Connecté : E-Shelle Canada +237 693 64 99 44 (250/24h)")
		self.assertEqual(meta_request.call_count, 3)
		self.assertEqual(meta_request.call_args_list[0].args[:2], ("GET", "654321"))
		self.assertEqual(meta_request.call_args_list[1].args[:2], ("GET", "1415282143385478/phone_numbers"))
		self.assertEqual(meta_request.call_args_list[2].args[:2], ("POST", "1415282143385478/subscribed_apps"))

	@patch("whatsapp_commerce.onboarding._request_meta")
	def test_existing_waba_sync_does_not_move_a_connection_from_another_profile(self, meta_request):
		self.set_as_immigration_target()
		source_business = BusinessProfile.objects.create(
			owner=self.owner,
			module=BusinessProfile.Module.GENERAL,
			name="Ancienne fiche WhatsApp",
			public_slug="ancienne-fiche-whatsapp",
		)
		connection = BusinessWhatsAppConnection.objects.create(
			business=source_business,
			waba_id="1415282143385478",
			phone_number_id="654321",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
			agent_enabled=True,
			automations_enabled=True,
		)
		connection.set_access_token("old-existing-waba-token")
		connection.save(update_fields=["access_token_encrypted"])
		contact = BusinessWhatsAppContact.objects.create(
			business=source_business,
			phone="+237693649944",
			marketing_opt_in=True,
			consent_marketing=True,
		)
		scheduled = ScheduledBusinessWhatsAppMessage.objects.create(
			contact=contact,
			connection=connection,
			template_name="approved_follow_up",
			template_language="fr",
			scheduled_for=timezone.now() + timezone.timedelta(days=1),
		)
		with self.assertRaisesMessage(MetaOnboardingError, "connexion WhatsApp dédiée"):
			sync_existing_waba(self.business)

		source_business.refresh_from_db()
		connection.refresh_from_db()
		scheduled.refresh_from_db()
		self.assertTrue(BusinessProfile.objects.filter(pk=source_business.pk).exists())
		self.assertEqual(connection.business_id, source_business.pk)
		self.assertTrue(connection.agent_enabled)
		self.assertTrue(connection.automations_enabled)
		self.assertEqual(scheduled.status, ScheduledBusinessWhatsAppMessage.Status.SCHEDULED)
		self.assertEqual(contact.business_id, source_business.pk)
		meta_request.assert_not_called()

	@patch("whatsapp_commerce.onboarding._request_meta")
	def test_existing_waba_sync_does_not_move_connection_from_another_owner(self, meta_request):
		self.set_as_immigration_target()
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.other_business,
			waba_id="1415282143385478",
			phone_number_id="654321",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
		)

		with self.assertRaisesMessage(MetaOnboardingError, "connexion WhatsApp dédiée"):
			sync_existing_waba(self.business)

		connection.refresh_from_db()
		self.assertEqual(connection.business_id, self.other_business.pk)
		meta_request.assert_not_called()

	@patch("whatsapp_commerce.onboarding._request_meta")
	def test_existing_waba_sync_rejects_phone_not_owned_by_configured_waba(self, meta_request):
		self.set_as_immigration_target()
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="1415282143385478",
			phone_number_id="654321",
		)
		connection.set_access_token("existing-waba-token")
		connection.save(update_fields=["access_token_encrypted"])
		meta_request.side_effect = [
			{"id": "654321", "status": "CONNECTED"},
			{"data": [{"id": "another-phone"}]},
		]

		with self.settings(
			WHATSAPP_WABA_ID="281884521842754",
			WHATSAPP_PHONE_NUMBER_ID="1224105114129043",
			WHATSAPP_ACCESS_TOKEN="primary-waba-token",
		):
			with self.assertRaisesMessage(MetaOnboardingError, "appartient au WABA configuré"):
				sync_existing_waba(self.business)

		self.assertEqual(meta_request.call_count, 2)
		connection.refresh_from_db()
		self.assertEqual(connection.waba_id, "1415282143385478")
		self.assertEqual(connection.status, BusinessWhatsAppConnection.Status.CONNECTING)

	def test_existing_waba_sync_is_restricted_to_designated_profile(self):
		with self.settings(
			WHATSAPP_WABA_ID="123456",
			WHATSAPP_PHONE_NUMBER_ID="",
			WHATSAPP_ACCESS_TOKEN="",
			WHATSAPP_PHONE_ID="654321",
			WHATSAPP_TOKEN="existing-waba-token",
		):
			with patch("whatsapp_commerce.onboarding._request_meta") as meta_request:
				with self.assertRaisesMessage(MetaOnboardingError, "n’est pas autorisée"):
					sync_existing_waba(self.business)

		meta_request.assert_not_called()

	def test_dashboard_keeps_embedded_signup_for_other_business_profiles(self):
		self.set_as_immigration_target()
		self.business.plan = BusinessProfile.Plan.BUSINESS
		self.business.subscription_expires_at = timezone.now() + timezone.timedelta(days=5)
		self.business.save(update_fields=["plan", "subscription_expires_at", "updated_at"])
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="1415282143385478",
			phone_number_id="654321",
		)
		connection.set_access_token("dedicated-token")
		connection.save(update_fields=["access_token_encrypted"])
		self.client.force_login(self.owner)

		with self.settings(
			WHATSAPP_WABA_ID="281884521842754",
			WHATSAPP_PHONE_NUMBER_ID="1224105114129043",
			WHATSAPP_ACCESS_TOKEN="primary-waba-token",
		):
			target_response = self.client.get(
				reverse("whatsapp_commerce:business_dashboard", args=[self.business.pk])
			)
			self.assertContains(target_response, "Compte Meta prêt à vérifier")
			self.assertContains(target_response, "Synchroniser")
			self.assertNotContains(target_response, "Connecter mon compte WhatsApp")

			self.business.public_slug = "autre-fiche"
			self.business.save(update_fields=["public_slug", "updated_at"])
			connection.delete()
			self.create_verified_provider_payment(self.business)
			other_response = self.client.get(
				reverse("whatsapp_commerce:business_dashboard", args=[self.business.pk])
			)

		self.assertContains(other_response, "Connecter mon compte WhatsApp")
		self.assertNotContains(other_response, "Synchroniser")

	def test_unpaid_business_cannot_start_embedded_signup(self):
		self.client.force_login(self.owner)
		response = self.client.get(
			reverse("whatsapp_commerce:business_dashboard", args=[self.business.pk])
		)
		self.assertRedirects(response, reverse("tarifs"))
		self.assertIn(
			"La connexion WhatsApp Business officielle (WABA) est disponible à partir de "
			"l'abonnement Croissance — Business à 15 000 XAF / 30 jours.",
			[str(message) for message in response.wsgi_request._messages],
		)

		connect_response = self.client.get(
			reverse("whatsapp_commerce:business_connect", args=[self.business.pk])
		)
		self.assertRedirects(connect_response, reverse("tarifs"))

	@patch("whatsapp_commerce.onboarding._request_meta")
	def test_get_assigned_applications_uses_meta_me_endpoint(self, meta_request):
		meta_request.return_value = {"data": [{"id": "app-1", "name": "E-Shelle"}]}

		applications = get_assigned_applications("user-access-token")

		self.assertEqual(applications, [{"id": "app-1", "name": "E-Shelle"}])
		meta_request.assert_called_once_with(
			"GET",
			"me/assigned_applications",
			token="user-access-token",
			params={"fields": "id,name"},
		)

	def test_get_assigned_applications_rejects_missing_token(self):
		with self.assertRaises(MetaOnboardingError):
			get_assigned_applications("")

	@override_settings(
		WHATSAPP_COMMERCE_ENABLED=True,
		WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED=False,
		WHATSAPP_DRY_RUN=False,
		WHATSAPP_TECH_PROVIDER_APP_ID="app-id",
		WHATSAPP_API_URL="https://graph.facebook.com/v25.0/123/messages",
		WHATSAPP_PHONE_ID="123",
	)
	def test_tech_provider_status_is_staff_only_and_exposes_no_secrets(self):
		response = self.client.get(reverse("tech_provider_status"))
		self.assertEqual(response.status_code, 302)

		staff = get_user_model().objects.create_user(username="tech-provider-staff", is_staff=True)
		self.client.force_login(staff)
		response = self.client.get(reverse("tech_provider_status"))

		self.assertEqual(response.status_code, 200)
		self.assertEqual(
			response.json(),
			{
				"whatsapp_commerce_enabled": True,
				"whatsapp_business_automations_enabled": False,
				"whatsapp_dry_run": False,
				"tech_provider_app_id_configured": True,
				"whatsapp_api_url_configured": True,
			},
		)

	def test_business_campaign_delivery_status_updates_campaign_message(self):
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="campaign-status-waba",
			phone_number_id="campaign-status-phone",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
		)
		contact = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000010",
			marketing_opt_in=True,
			consent_marketing=True,
		)
		campaign = Campagne.objects.create(
			nom="Test livraison",
			business=self.business,
			message_template="Promotion",
		)
		campaign_message = MessageEnvoi.objects.create(
			campagne=campaign,
			business_contact=contact,
			numero_whatsapp=contact.phone,
			message_final="Promotion",
			whatsapp_message_id="wamid-campaign-status",
			statut=MessageEnvoi.STATUT_ENVOYE,
		)
		BusinessWhatsAppMessage.objects.create(
			contact=contact,
			wa_message_id="wamid-campaign-status",
			direction=BusinessWhatsAppMessage.Direction.OUTBOUND,
			status="sent",
		)

		process_business_whatsapp_webhook(
			{
				"entry": [
					{
						"id": connection.waba_id,
						"changes": [
							{
								"value": {
									"metadata": {"phone_number_id": connection.phone_number_id},
									"statuses": [{"id": "wamid-campaign-status", "status": "read"}],
								},
							}
						],
					}
				]
			}
		)

		campaign_message.refresh_from_db()
		campaign.refresh_from_db()
		self.assertEqual(campaign_message.statut, MessageEnvoi.STATUT_LU)
		self.assertEqual(campaign.total_lus, 1)

	def test_webhook_routes_inbound_messages_to_the_matching_business(self):
		first = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="1001",
			phone_number_id="2001",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
		)
		first.set_access_token("first-token")
		first.save(update_fields=["access_token_encrypted"])
		second = BusinessWhatsAppConnection.objects.create(
			business=self.other_business,
			waba_id="1002",
			phone_number_id="2002",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
		)
		second.set_access_token("second-token")
		second.save(update_fields=["access_token_encrypted"])
		payload = {
			"entry": [
				{
					"id": "1001",
					"changes": [{
						"value": {
							"metadata": {"phone_number_id": "2001"},
							"contacts": [{"wa_id": "237699000001", "profile": {"name": "Amina"}}],
							"messages": [{
								"id": "wamid-business-1",
								"from": "237699000001",
								"type": "text",
								"text": {"body": "Bonjour"},
								"timestamp": "1791374400",
							}],
						},
					}],
				},
				{
					"id": "1002",
					"changes": [{
						"value": {
							"metadata": {"phone_number_id": "wrong-phone"},
							"messages": [{
								"id": "wamid-wrong-phone",
								"from": "237699000002",
								"type": "text",
								"text": {"body": "Must not be assigned"},
							}],
						},
					}],
				},
			],
		}

		process_business_whatsapp_webhook(payload)
		process_business_whatsapp_webhook(payload)

		self.assertEqual(BusinessWhatsAppContact.objects.filter(business=self.business).count(), 1)
		self.assertEqual(BusinessWhatsAppContact.objects.filter(business=self.other_business).count(), 0)
		contact = BusinessWhatsAppContact.objects.get(business=self.business)
		self.assertEqual(contact.display_name, "Amina")
		self.assertFalse(contact.marketing_opt_in)
		self.assertEqual(BusinessWhatsAppMessage.objects.filter(contact=contact).count(), 1)
		self.assertFalse(first.agent_enabled)

	@override_settings(WHATSAPP_APP_SECRET="webhook-test-secret", WHATSAPP_VERIFY_TOKEN="verify-test")
	def test_existing_webhook_still_verifies_challenge(self):
		response = self.client.get("/whatsapp/webhook/", {
			"hub.mode": "subscribe",
			"hub.verify_token": "verify-test",
			"hub.challenge": "challenge-123",
		})
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.content, b"challenge-123")

	@override_settings(WHATSAPP_APP_SECRET="webhook-test-secret")
	def test_template_status_update_is_logged_for_matching_waba(self):
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="template-status-waba",
			phone_number_id="template-status-phone",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
		)
		body = json.dumps({
			"object": "whatsapp_business_account",
			"entry": [{
				"id": connection.waba_id,
				"changes": [{
					"field": "message_template_status_update",
					"value": {
						"event": "APPROVED",
						"message_template_name": "suivi_client",
						"message_template_language": "fr",
						"message_template_id": "template-id",
					},
				}],
			}],
		})
		signature = "sha256=" + hmac.new(
			b"webhook-test-secret",
			body.encode(),
			hashlib.sha256,
		).hexdigest()
		response = self.client.post(
			"/whatsapp/webhook/",
			body,
			content_type="application/json",
			HTTP_X_HUB_SIGNATURE_256=signature,
		)
		self.assertEqual(response.status_code, 200)
		audit = BusinessWhatsAppAudit.objects.get(event_type="message_template_status_update")
		self.assertEqual(audit.connection, connection)
		self.assertEqual(audit.action, "APPROVED")
		self.assertEqual(audit.details["template_name"], "suivi_client")

	@override_settings(WHATSAPP_APP_SECRET="webhook-test-secret", WHATSAPP_COMMERCE_AI_ENABLED=True)
	@patch("whatsapp_commerce.inbox._request_meta")
	@patch("whatsapp_commerce.brain.call_llm")
	def test_enabled_sales_agent_replies_only_in_matching_tenant(self, call_llm_mock, meta_request):
		self.business.plan = BusinessProfile.Plan.BUSINESS
		self.business.subscription_expires_at = timezone.now() + timezone.timedelta(days=10)
		self.business.ai_credits = 20
		self.business.save(update_fields=["plan", "subscription_expires_at", "ai_credits", "updated_at"])
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="agent-waba",
			phone_number_id="agent-phone",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
			agent_enabled=True,
		)
		connection.set_access_token("agent-token")
		connection.save(update_fields=["access_token_encrypted"])
		call_llm_mock.return_value = json.dumps({
			"intention": "qualification",
			"reponse": "Quel service recherches-tu et quel budget prévois-tu ?",
			"action_next": "qualifier",
		})
		meta_request.return_value = {"messages": [{"id": "wamid-agent-response"}]}
		body = json.dumps({
			"object": "whatsapp_business_account",
			"entry": [{
				"id": connection.waba_id,
				"changes": [{
					"value": {
						"metadata": {"phone_number_id": connection.phone_number_id},
						"messages": [{
							"id": "wamid-agent-inbound",
							"from": "237699000003",
							"type": "text",
							"text": {"body": "Bonjour"},
						}],
					},
				}],
			}],
		})
		signature = "sha256=" + hmac.new(
			b"webhook-test-secret",
			body.encode(),
			hashlib.sha256,
		).hexdigest()
		response = self.client.post(
			"/whatsapp/webhook/",
			body,
			content_type="application/json",
			HTTP_X_HUB_SIGNATURE_256=signature,
		)
		self.assertEqual(response.status_code, 200)
		call_llm_mock.assert_not_called()
		meta_request.assert_not_called()
		from .reply_jobs import process_reply_job

		job = BusinessWhatsAppMessage.objects.get(wa_message_id="wamid-agent-inbound").reply_job
		self.assertTrue(process_reply_job(job.pk))
		self.assertFalse(process_reply_job(job.pk))
		self.assertEqual(call_llm_mock.call_count, 1)
		self.assertEqual(meta_request.call_count, 1)
		self.assertEqual(
			BusinessWhatsAppMessage.objects.filter(
				contact__business=self.business,
				direction=BusinessWhatsAppMessage.Direction.OUTBOUND,
			).count(),
			1,
		)
		audit = BusinessWhatsAppAudit.objects.get(event_type="sales_decision")
		self.assertEqual(audit.connection, connection)
		self.assertEqual(audit.details["outcome"], "sent")

	@patch("whatsapp_commerce.brain.call_llm")
	def test_order_intent_records_guarded_pending_action(self, call_llm_mock):
		self.business.plan = BusinessProfile.Plan.BUSINESS
		self.business.subscription_expires_at = timezone.now() + timezone.timedelta(days=10)
		self.business.save(update_fields=["plan", "subscription_expires_at", "updated_at"])
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="order-guard-waba",
			phone_number_id="order-guard-phone",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
		)
		item = BusinessCatalogItem.objects.create(
			business=self.business,
			title="Sac artisanal",
			price_label="5000 FCFA",
		)
		contact = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000012",
			consent_service=True,
			last_inbound_at=timezone.now(),
		)
		call_llm_mock.return_value = json.dumps({
			"intention": "commande",
			"reponse": "Je prépare cela après confirmation.",
			"action_next": "proposer_commande",
		})

		decision = generate_sales_decision(connection, contact, "Je commande le sac artisanal")
		audit = BusinessWhatsAppAudit.objects.get(event_type="draft_order_created")

		self.assertEqual(decision["action_next"], "await_customer_confirmation")
		self.assertEqual(audit.details["catalog_item_id"], item.pk)
		self.assertEqual(audit.details["quantity"], 1)
		contact.last_inbound_at = timezone.now() - timezone.timedelta(hours=25)
		contact.save(update_fields=["last_inbound_at"])
		with patch("whatsapp_commerce.automations.get_approved_template_catalog", return_value=[]):
			self.assertEqual(
				can_create_order(connection, contact, item),
				(False, "message_window_expired"),
			)
		with patch(
			"whatsapp_commerce.automations.get_approved_template_catalog",
			return_value=[{"name": "approved", "status": "APPROVED"}],
		):
			self.assertEqual(can_create_order(connection, contact, item), (True, ""))
		contact.marketing_opt_in = False
		contact.last_inbound_at = timezone.now()
		contact.save(update_fields=["marketing_opt_in", "last_inbound_at"])
		self.assertEqual(
			can_create_order(connection, contact, item),
			(True, ""),
		)
		contact.consent_service = False
		contact.save(update_fields=["consent_service"])
		self.assertEqual(
			can_create_order(connection, contact, item),
			(False, "service_consent_required"),
		)

	@patch("whatsapp_commerce.brain.call_llm")
	def test_draft_creation(self, call_llm_mock):
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="draft-create-waba",
			phone_number_id="draft-create-phone",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
			agent_enabled=True,
		)
		item = BusinessCatalogItem.objects.create(
			business=self.business,
			title="Sac artisanal",
			price_label="5 000 FCFA",
		)
		connection.agent_catalog_items.add(item)
		contact = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000017",
			display_name="Amina N.",
			consent_service=True,
			last_inbound_at=timezone.now(),
		)
		call_llm_mock.return_value = json.dumps({
			"intention": "commande",
			"reponse": "Je prépare le récapitulatif.",
			"action_next": "proposer_commande",
		})

		decision = generate_sales_decision(connection, contact, "Je commande 2 x Sac artisanal")
		draft = WhatsAppDraftOrder.objects.get(contact=contact)

		self.assertEqual(draft.business, self.business)
		self.assertEqual(draft.connection, connection)
		self.assertEqual(draft.catalog_item, item)
		self.assertEqual(draft.quantity, 2)
		self.assertEqual(draft.unit_price, 5000)
		self.assertEqual(draft.total_price, 10000)
		self.assertEqual(draft.status, WhatsAppDraftOrder.Status.AWAITING_CONFIRMATION)
		self.assertEqual(decision["action_next"], "await_customer_confirmation")
		self.assertIn("Réponds OUI", decision["reponse"])

	def _make_confirmable_draft(self):
		self.business.whatsapp = "+237699000099"
		self.business.save(update_fields=["whatsapp", "updated_at"])
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="confirm-draft-waba",
			phone_number_id="confirm-draft-phone",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
		)
		item = BusinessCatalogItem.objects.create(
			business=self.business,
			title="Savon local",
			price_label="2 000 FCFA",
		)
		contact = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000018",
			consent_service=True,
			last_inbound_at=timezone.now(),
		)
		return WhatsAppDraftOrder.objects.create(
			business=self.business,
			connection=connection,
			contact=contact,
			catalog_item=item,
			quantity=3,
			unit_price=2000,
			total_price=6000,
			status=WhatsAppDraftOrder.Status.AWAITING_CONFIRMATION,
			audit={"status_history": ["draft", "awaiting_confirmation"]},
		)

	def test_confirmation_oui_creates_commande(self):
		draft = self._make_confirmable_draft()

		result = confirm_draft_order(draft.contact.phone, "OUI", business=self.business)

		self.assertEqual(result["status"], "confirmed")
		self.assertEqual(result["order"].source, "whatsapp_confirmed")
		self.assertEqual(result["order"].business_profile, self.business)
		self.assertEqual(result["order"].whatsapp_contact, draft.contact)
		self.assertEqual(result["order"].whatsapp_draft_order, draft)
		line = LigneCommande.objects.get(commande=result["order"])
		self.assertEqual(line.business_catalog_item, draft.catalog_item)
		self.assertEqual(line.quantite, 3)
		self.assertEqual(line.prix_unit, 2000)
		self.assertEqual(result["transaction"].statut, "pending_awaiting_manual_validation")
		self.assertIn("https://wa.me/", result["transaction"].payment_link)

	@override_settings(WHATSAPP_COMMERCE_AI_ENABLED=True)
	@patch("whatsapp_commerce.inbox._request_meta")
	def test_signed_webhook_oui_confirms_draft_and_sends_manual_handoff(self, meta_request):
		draft = self._make_confirmable_draft()
		draft.connection.agent_enabled = True
		draft.connection.set_access_token("draft-confirm-token")
		draft.connection.save(update_fields=["agent_enabled", "access_token_encrypted"])
		draft.business.plan = BusinessProfile.Plan.BUSINESS
		draft.business.subscription_expires_at = timezone.now() + timezone.timedelta(days=10)
		draft.business.ai_credits = 20
		draft.business.save(update_fields=["plan", "subscription_expires_at", "ai_credits", "updated_at"])
		meta_request.return_value = {"messages": [{"id": "wamid-confirmed-order-reply"}]}
		payload = {
			"entry": [{
				"id": draft.connection.waba_id,
				"changes": [{
					"value": {
						"metadata": {"phone_number_id": draft.connection.phone_number_id},
						"messages": [{
							"id": "wamid-order-yes",
							"from": draft.contact.phone.lstrip("+"),
							"type": "text",
							"text": {"body": "OUI CONFIRME"},
							"timestamp": str(int(timezone.now().timestamp())),
						}],
					},
				}],
			}],
		}

		process_business_whatsapp_webhook(payload)

		from .reply_jobs import process_reply_job

		job = BusinessWhatsAppMessage.objects.get(wa_message_id="wamid-order-yes").reply_job
		self.assertTrue(process_reply_job(job.pk))
		draft.refresh_from_db()
		order = Commande.objects.get(whatsapp_draft_order=draft)
		transaction = Transaction.objects.get(whatsapp_draft_order=draft)
		self.assertEqual(draft.status, WhatsAppDraftOrder.Status.CONFIRMED)
		self.assertEqual(transaction.statut, "pending_awaiting_manual_validation")
		self.assertIn(order.reference, meta_request.call_args.kwargs["payload"]["text"]["body"])
		self.assertTrue(BusinessWhatsAppAudit.objects.filter(
			event_type="sales_order_handoff_sent",
			details__draft_id=draft.pk,
		).exists())

	def test_idempotence_confirmation(self):
		draft = self._make_confirmable_draft()

		first = confirm_draft_order(draft.contact.phone, "OUI CONFIRME", business=self.business)
		second = confirm_draft_order(draft.contact.phone, "OUI", business=self.business)

		self.assertEqual(first["status"], "confirmed")
		self.assertEqual(second["status"], "already_confirmed")
		self.assertEqual(second["order"].pk, first["order"].pk)
		self.assertEqual(second["transaction"].pk, first["transaction"].pk)
		self.assertEqual(Commande.objects.filter(whatsapp_draft_order=draft).count(), 1)
		self.assertEqual(Transaction.objects.filter(whatsapp_draft_order=draft).count(), 1)

	def test_auto_follow_ups_schedule_only_approved_templates_with_stop(self):
		self.business.plan = BusinessProfile.Plan.BUSINESS
		self.business.subscription_expires_at = timezone.now() + timezone.timedelta(days=10)
		self.business.save(update_fields=["plan", "subscription_expires_at", "updated_at"])
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="auto-follow-up-waba",
			phone_number_id="auto-follow-up-phone",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
			automations_enabled=True,
		)
		connection.set_access_token("auto-follow-up-token")
		connection.save(update_fields=["access_token_encrypted"])
		contact = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000013",
			display_name="Amina",
			marketing_opt_in=True,
			consented_at=timezone.now(),
		)
		templates = [
			{
				"name": f"suivi_j{day}",
				"language": "fr",
				"status": "APPROVED",
				"category": "MARKETING",
				"components": [
					{"type": "BODY", "text": "Bonjour {{1}}, des questions ?"},
					{"type": "BUTTONS", "buttons": [{"type": "QUICK_REPLY", "text": "STOP"}]},
				],
			}
			for day in (1, 3, 7)
		]
		with self.settings(
			WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED=True,
			WHATSAPP_COMMERCE_FOLLOW_UP_TEMPLATES={
				f"j{day}": {"name": f"suivi_j{day}", "language": "fr"}
				for day in (1, 3, 7)
			},
		):
			with patch("whatsapp_commerce.automations.get_approved_template_catalog", return_value=templates):
				self.assertEqual(schedule_sales_follow_ups(contact), 3)

		scheduled = list(ScheduledBusinessWhatsAppMessage.objects.filter(contact=contact).order_by("scheduled_for"))
		self.assertEqual([message.body_parameters for message in scheduled], [["Amina"]] * 3)
		self.assertEqual(
			set(BusinessWhatsAppAudit.objects.filter(
				event_type="follow_up_scheduled",
			).values_list("action", flat=True)),
			{"j1", "j3", "j7"},
		)
		contact_without_stop = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000015",
			marketing_opt_in=True,
			consented_at=timezone.now(),
		)
		templates_without_stop = [
			{
				**template,
				"components": [{"type": "BODY", "text": "Bonjour {{1}}, des questions ?"}],
			}
			for template in templates
		]
		with self.settings(
			WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED=True,
			WHATSAPP_COMMERCE_FOLLOW_UP_TEMPLATES={
				f"j{day}": {"name": f"suivi_j{day}", "language": "fr"}
				for day in (1, 3, 7)
			},
		):
			with patch(
				"whatsapp_commerce.automations.get_approved_template_catalog",
				return_value=templates_without_stop,
			):
				self.assertEqual(schedule_sales_follow_ups(contact_without_stop), 0)

	def test_stop_webhook_cancels_pending_follow_up(self):
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="stop-waba",
			phone_number_id="stop-phone",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
		)
		contact = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000014",
			marketing_opt_in=True,
			consent_source="Formulaire daté 2026-10-01",
			consented_at=timezone.now(),
		)
		scheduled = ScheduledBusinessWhatsAppMessage.objects.create(
			contact=contact,
			connection=connection,
			template_name="rappel_service",
			template_language="fr",
			scheduled_for=timezone.now() + timezone.timedelta(hours=1),
		)
		process_business_whatsapp_webhook({
			"entry": [{
				"id": "stop-waba",
				"changes": [{
					"value": {
						"metadata": {"phone_number_id": "stop-phone"},
						"messages": [{
							"id": "wamid-stop-business",
							"from": "237699000014",
							"type": "text",
							"text": {"body": "STOP"},
						}],
					},
				}],
			}],
		})
		contact.refresh_from_db()
		scheduled.refresh_from_db()
		self.assertFalse(contact.marketing_opt_in)
		self.assertIsNotNone(contact.opted_out_at)
		self.assertEqual(scheduled.status, ScheduledBusinessWhatsAppMessage.Status.CANCELLED)

	def test_new_inbound_reply_cancels_scheduled_follow_ups(self):
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="reply-cancel-waba",
			phone_number_id="reply-cancel-phone",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
		)
		contact = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000016",
			marketing_opt_in=True,
			consented_at=timezone.now(),
		)
		scheduled = ScheduledBusinessWhatsAppMessage.objects.create(
			contact=contact,
			connection=connection,
			template_name="rappel_service",
			template_language="fr",
			scheduled_for=timezone.now() + timezone.timedelta(hours=1),
		)

		process_business_whatsapp_webhook({
			"entry": [{
				"id": connection.waba_id,
				"changes": [{
					"value": {
						"metadata": {"phone_number_id": connection.phone_number_id},
						"messages": [{
							"id": "wamid-follow-up-reply",
							"from": "237699000016",
							"type": "text",
							"text": {"body": "Merci, j’ai compris."},
						}],
					},
				}],
			}],
		})
		scheduled.refresh_from_db()
		self.assertEqual(scheduled.status, ScheduledBusinessWhatsAppMessage.Status.CANCELLED)

	@override_settings(WHATSAPP_APP_SECRET="webhook-test-secret")
	def test_tenant_webhook_does_not_copy_client_message_into_internal_inbox(self):
		from whatsapp_agent.models import MessageWhatsApp

		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="3001",
			phone_number_id="4001",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
		)
		connection.set_access_token("business-token")
		connection.save(update_fields=["access_token_encrypted"])
		body = json.dumps({
			"object": "whatsapp_business_account",
			"entry": [{
				"id": "3001",
				"changes": [{
					"value": {
						"metadata": {"phone_number_id": "4001"},
						"messages": [{
							"id": "wamid-tenant-private",
							"from": "237699000003",
							"type": "text",
							"text": {"body": "Message privé client"},
						}],
					},
				}],
			}],
		})
		signature = "sha256=" + hmac.new(
			b"webhook-test-secret",
			body.encode(),
			hashlib.sha256,
		).hexdigest()

		response = self.client.post(
			"/whatsapp/webhook/",
			body,
			content_type="application/json",
			HTTP_X_HUB_SIGNATURE_256=signature,
		)

		self.assertEqual(response.status_code, 200)
		self.assertEqual(BusinessWhatsAppMessage.objects.filter(wa_message_id="wamid-tenant-private").count(), 1)
		self.assertFalse(MessageWhatsApp.objects.exists())

	def test_customer_stop_prevents_business_reply_without_meta_call(self):
		contact = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000001",
			last_inbound_at=timezone.now(),
			opted_out_at=timezone.now(),
		)
		with patch("whatsapp_commerce.inbox._request_meta") as request:
			with self.assertRaisesMessage(MetaOnboardingError, "Ce contact a demandé"):
				send_business_reply(contact, "Réponse")
		request.assert_not_called()

	def test_business_dashboard_is_owner_scoped(self):
		self.client.force_login(self.other_owner)
		response = self.client.get(
			reverse("whatsapp_commerce:business_dashboard", args=[self.business.pk])
		)
		self.assertEqual(response.status_code, 404)
		self.client.force_login(self.owner)
		response = self.client.get(
			reverse("whatsapp_commerce:business_dashboard", args=[self.business.pk])
		)
		self.assertEqual(response.status_code, 302)
		self.assertEqual(response.url, "/tarifs/")

	def test_inbox_entry_lists_only_owned_businesses(self):
		self.client.force_login(self.owner)
		response = self.client.get("/whatsapp-commerce/inbox/")
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, self.business.name)
		self.assertNotContains(response, self.other_business.name)

	@override_settings(WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED=True)
	def test_dashboard_shows_template_follow_up_controls_only_for_consented_contact(self):
		self.business.plan = BusinessProfile.Plan.BUSINESS
		self.business.subscription_expires_at = timezone.now() + timezone.timedelta(days=10)
		self.business.save(update_fields=["plan", "subscription_expires_at", "updated_at"])
		BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="wa-ui-waba",
			phone_number_id="wa-ui-phone",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
			automations_enabled=True,
		)
		contact = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000016",
			marketing_opt_in=True,
			consent_source="Formulaire daté 2026-10-01",
			consented_at=timezone.now(),
		)
		self.client.force_login(self.owner)
		response = self.client.get(
			reverse("whatsapp_commerce:business_dashboard", args=[self.business.pk]),
			{"contact": contact.pk},
		)
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'id="load-wa-templates"')
		self.assertContains(response, "Planifier la relance")
		contact.marketing_opt_in = False
		contact.save(update_fields=["marketing_opt_in"])
		response = self.client.get(
			reverse("whatsapp_commerce:business_dashboard", args=[self.business.pk]),
			{"contact": contact.pk},
		)
		self.assertNotContains(response, 'id="load-wa-templates"')

	def test_signup_completion_rejects_invalid_session_state(self):
		self.create_verified_provider_payment(self.business)
		self.client.force_login(self.owner)
		response = self.client.post(
			reverse("whatsapp_commerce:business_connect_complete", args=[self.business.pk]),
			data=json.dumps({"state": "wrong"}),
			content_type="application/json",
		)
		self.assertEqual(response.status_code, 403)

	def test_whatsapp_entitlements_follow_active_plan_and_trial(self):
		self.assertFalse(whatsapp_entitlements(self.business)["can_use_crm"])
		self.business.plan = BusinessProfile.Plan.PRO
		self.business.subscription_expires_at = timezone.now() + timezone.timedelta(days=3)
		self.business.save(update_fields=["plan", "subscription_expires_at", "updated_at"])
		pro_features = whatsapp_entitlements(self.business)
		self.assertFalse(pro_features["can_connect"])
		self.assertFalse(pro_features["can_use_crm"])
		self.assertFalse(pro_features["can_sync_catalog"])

		self.business.plan = BusinessProfile.Plan.BUSINESS
		self.business.is_trial = True
		self.business.save(update_fields=["plan", "is_trial", "updated_at"])
		self.assertFalse(whatsapp_entitlements(self.business)["can_sync_catalog"])
		self.business.is_trial = False
		self.business.save(update_fields=["is_trial", "updated_at"])
		self.assertTrue(whatsapp_entitlements(self.business)["can_sync_catalog"])

		self.business.subscription_expires_at = timezone.now() - timezone.timedelta(days=1)
		self.business.save(update_fields=["subscription_expires_at", "updated_at"])
		self.assertFalse(whatsapp_entitlements(self.business)["can_use_crm"])

	def test_waba_campaign_sender_rejects_business_below_growth(self):
		with self.assertRaisesMessage(
			MetaOnboardingError,
			"réservée à Croissance — Business et Premium",
		):
			_connection_for_business(self.business)

	@override_settings(WHATSAPP_COMMERCE_AI_ENABLED=True)
	@patch("whatsapp_commerce.funnel.build_funnel_reply")
	def test_business_reply_agent_stops_when_ai_credits_are_exhausted(self, build_reply):
		self.business.plan = BusinessProfile.Plan.BUSINESS
		self.business.subscription_expires_at = timezone.now() + timezone.timedelta(days=30)
		self.business.ai_credits = 0
		self.business.save(update_fields=[
			"plan", "subscription_expires_at", "ai_credits", "updated_at",
		])
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="credits-waba",
			phone_number_id="credits-phone",
			agent_enabled=True,
		)
		contact = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000001",
		)
		inbound = BusinessWhatsAppMessage.objects.create(
			contact=contact,
			wa_message_id="wamid-no-ai-credits",
			direction=BusinessWhatsAppMessage.Direction.INBOUND,
			body="Bonjour",
		)

		_run_sales_agent(connection, contact, inbound)

		self.business.refresh_from_db()
		self.assertEqual(self.business.ai_credits, 0)
		self.assertTrue(BusinessWhatsAppAudit.objects.filter(
			connection=connection,
			contact=contact,
			event_type="sales_agent_credits_exhausted",
			action="reply_skipped",
		).exists())
		build_reply.assert_not_called()

	def test_contact_pipeline_update_is_owner_scoped(self):
		contact = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000001",
		)
		other_contact = BusinessWhatsAppContact.objects.create(
			business=self.other_business,
			phone="+237699000002",
		)
		self.business.plan = BusinessProfile.Plan.BUSINESS
		self.business.subscription_expires_at = timezone.now() + timezone.timedelta(days=3)
		self.business.save(update_fields=["plan", "subscription_expires_at", "updated_at"])
		self.client.force_login(self.owner)
		url = reverse(
			"whatsapp_commerce:business_contact_update",
			args=[self.business.pk, contact.pk],
		)
		response = self.client.post(url, {
			"pipeline_status": BusinessWhatsAppContact.PipelineStatus.QUALIFIED,
			"tags": "prioritaire, vendeur, prioritaire",
			"notes": "Rappeler après démonstration",
			"next_follow_up_at": "2030-02-03",
		})
		self.assertEqual(response.status_code, 302)
		contact.refresh_from_db()
		self.assertEqual(contact.pipeline_status, BusinessWhatsAppContact.PipelineStatus.QUALIFIED)
		self.assertEqual(contact.tags, ["prioritaire", "vendeur"])
		self.assertEqual(contact.notes, "Rappeler après démonstration")
		self.assertEqual(str(contact.next_follow_up_at), "2030-02-03")

		response = self.client.post(
			reverse(
				"whatsapp_commerce:business_contact_update",
				args=[self.business.pk, other_contact.pk],
			),
			{"pipeline_status": "won"},
		)
		self.assertEqual(response.status_code, 404)

	def test_expired_plan_hides_crm_contacts_without_deleting_them(self):
		contact = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000003",
		)
		self.business.plan = BusinessProfile.Plan.PRO
		self.business.subscription_expires_at = timezone.now() + timezone.timedelta(days=1)
		self.business.save(update_fields=["plan", "subscription_expires_at", "updated_at"])
		self.business.subscription_expires_at = timezone.now() - timezone.timedelta(seconds=1)
		self.business.save(update_fields=["subscription_expires_at", "updated_at"])
		self.client.force_login(self.owner)
		response = self.client.get(
			reverse("whatsapp_commerce:business_dashboard", args=[self.business.pk])
		)
		self.assertEqual(response.status_code, 302)
		self.assertEqual(response.url, "/tarifs/")
		self.assertTrue(BusinessWhatsAppContact.objects.filter(pk=contact.pk).exists())

	@override_settings(WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED=True)
	@patch("whatsapp_commerce.automations._request_meta")
	def test_follow_up_requires_consent_and_approved_template(self, request):
		self.business.plan = BusinessProfile.Plan.BUSINESS
		self.business.subscription_expires_at = timezone.now() + timezone.timedelta(days=10)
		self.business.save(update_fields=["plan", "subscription_expires_at", "updated_at"])
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="wa-template-waba",
			phone_number_id="wa-template-phone",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
			automations_enabled=True,
		)
		connection.set_access_token("tenant-template-token")
		connection.save(update_fields=["access_token_encrypted"])
		contact = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000010",
		)
		request.return_value = {
			"data": [{
				"name": "suivi_client",
				"status": "APPROVED",
				"language": "fr",
				"category": "UTILITY",
				"components": [{"type": "BODY", "text": "Bonjour {{1}}, votre commande est prête."}],
			}],
		}
		kwargs = {
			"template_name": "suivi_client",
			"template_language": "fr",
			"body_parameters": ["Amina"],
			"scheduled_for": timezone.now() + timezone.timedelta(hours=1),
			"created_by": self.owner,
		}
		with self.assertRaisesMessage(MetaOnboardingError, "consentement marketing explicite"):
			schedule_template_follow_up(contact, **kwargs)
		request.assert_not_called()

		contact.marketing_opt_in = True
		contact.consent_source = "Formulaire site 2026-10-01"
		contact.consented_at = timezone.now()
		contact.save(update_fields=["marketing_opt_in", "consent_source", "consented_at"])
		scheduled = schedule_template_follow_up(contact, **kwargs)
		self.assertEqual(scheduled.status, ScheduledBusinessWhatsAppMessage.Status.SCHEDULED)
		self.assertEqual(scheduled.connection, connection)
		self.assertEqual(scheduled.body_parameters, ["Amina"])
		self.assertEqual(request.call_count, 1)
		self.assertEqual(request.call_args.args[1], "wa-template-waba/message_templates")

	@override_settings(WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED=True)
	@patch("whatsapp_commerce.automations._request_meta")
	def test_due_follow_up_sends_approved_template_once_and_records_meta_id(self, request):
		self.business.plan = BusinessProfile.Plan.BUSINESS
		self.business.subscription_expires_at = timezone.now() + timezone.timedelta(days=10)
		self.business.save(update_fields=["plan", "subscription_expires_at", "updated_at"])
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="wa-send-waba",
			phone_number_id="wa-send-phone",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
			automations_enabled=True,
		)
		connection.set_access_token("tenant-send-token")
		connection.save(update_fields=["access_token_encrypted"])
		contact = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000011",
			marketing_opt_in=True,
			consent_source="Formulaire daté 2026-10-01",
			consented_at=timezone.now(),
		)
		scheduled = ScheduledBusinessWhatsAppMessage.objects.create(
			contact=contact,
			connection=connection,
			template_name="rappel_service",
			template_language="fr",
			body_parameters=["Amina"],
			scheduled_for=timezone.now() - timezone.timedelta(minutes=1),
			created_by=self.owner,
		)
		request.side_effect = [
			{"data": [{
				"name": "rappel_service",
				"status": "APPROVED",
				"language": "fr",
				"category": "UTILITY",
				"components": [{"type": "BODY", "text": "Bonjour {{1}}"}],
			}]},
			{"messages": [{"id": "wamid-scheduled-1"}]},
		]

		self.assertEqual(send_due_template_follow_ups(), 1)
		self.assertEqual(send_due_template_follow_ups(), 0)
		scheduled.refresh_from_db()
		self.assertEqual(scheduled.status, ScheduledBusinessWhatsAppMessage.Status.SENT)
		self.assertEqual(scheduled.wa_message_id, "wamid-scheduled-1")
		self.assertEqual(request.call_count, 2)
		send_payload = request.call_args.kwargs["payload"]
		self.assertEqual(send_payload["to"], "237699000011")
		self.assertEqual(send_payload["template"]["name"], "rappel_service")
		self.assertEqual(
			send_payload["template"]["components"][0]["parameters"][0]["text"],
			"Amina",
		)
		self.assertTrue(BusinessWhatsAppMessage.objects.filter(
			wa_message_id="wamid-scheduled-1",
			contact=contact,
			message_type="template",
		).exists())

	def test_revoking_consent_cancels_scheduled_messages(self):
		self.business.plan = BusinessProfile.Plan.BUSINESS
		self.business.subscription_expires_at = timezone.now() + timezone.timedelta(days=10)
		self.business.save(update_fields=["plan", "subscription_expires_at", "updated_at"])
		contact = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000012",
			marketing_opt_in=True,
			consent_source="Formulaire daté 2026-10-01",
			consented_at=timezone.now(),
		)
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="wa-cancel-waba",
			phone_number_id="wa-cancel-phone",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
		)
		scheduled = ScheduledBusinessWhatsAppMessage.objects.create(
			contact=contact,
			connection=connection,
			template_name="rappel_service",
			template_language="fr",
			scheduled_for=timezone.now() + timezone.timedelta(hours=1),
		)
		self.client.force_login(self.owner)
		response = self.client.post(reverse(
			"whatsapp_commerce:business_contact_consent",
			args=[self.business.pk, contact.pk],
		))
		self.assertEqual(response.status_code, 302)
		contact.refresh_from_db()
		scheduled.refresh_from_db()
		self.assertFalse(contact.marketing_opt_in)
		self.assertEqual(scheduled.status, ScheduledBusinessWhatsAppMessage.Status.CANCELLED)

	@override_settings(WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED=True)
	@patch("whatsapp_commerce.automations._request_meta")
	def test_opted_out_contact_is_not_sent_a_due_template(self, request):
		self.business.plan = BusinessProfile.Plan.BUSINESS
		self.business.subscription_expires_at = timezone.now() + timezone.timedelta(days=10)
		self.business.save(update_fields=["plan", "subscription_expires_at", "updated_at"])
		contact = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000013",
			marketing_opt_in=False,
			opted_out_at=timezone.now(),
		)
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="wa-optout-waba",
			phone_number_id="wa-optout-phone",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
			automations_enabled=True,
		)
		scheduled = ScheduledBusinessWhatsAppMessage.objects.create(
			contact=contact,
			connection=connection,
			template_name="rappel_service",
			template_language="fr",
			scheduled_for=timezone.now() - timezone.timedelta(minutes=1),
		)
		self.assertEqual(send_due_template_follow_ups(), 0)
		request.assert_not_called()
		scheduled.refresh_from_db()
		self.assertEqual(scheduled.status, ScheduledBusinessWhatsAppMessage.Status.FAILED)

	@override_settings(WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED=False)
	@patch("whatsapp_commerce.automations._request_meta")
	def test_disabled_automation_flag_cancels_queue_without_meta_request(self, request):
		contact = BusinessWhatsAppContact.objects.create(
			business=self.business,
			phone="+237699000015",
		)
		connection = BusinessWhatsAppConnection.objects.create(
			business=self.business,
			waba_id="wa-disabled-waba",
			phone_number_id="wa-disabled-phone",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
		)
		scheduled = ScheduledBusinessWhatsAppMessage.objects.create(
			contact=contact,
			connection=connection,
			template_name="rappel_service",
			template_language="fr",
			scheduled_for=timezone.now() - timezone.timedelta(minutes=1),
		)
		self.assertEqual(send_due_template_follow_ups(), 0)
		request.assert_not_called()
		scheduled.refresh_from_db()
		self.assertEqual(scheduled.status, ScheduledBusinessWhatsAppMessage.Status.CANCELLED)


@override_settings(WHATSAPP_COMMERCE_ENABLED=True)
class WhatsAppCommerceServiceTests(TestCase):
	def test_business_catalog_price_parser_accepts_xaf_amounts_only(self):
		from .business_catalog import _price_in_minor_units

		self.assertEqual(_price_in_minor_units("2 500 XAF"), 250000)
		self.assertEqual(_price_in_minor_units("1,250 FCFA"), 125000)
		self.assertIsNone(_price_in_minor_units("Prix à discuter"))
		self.assertIsNone(_price_in_minor_units("2 500,50 XAF"))
		self.assertIsNone(_price_in_minor_units("Promo 20% - 2 500 XAF"))

	@patch("whatsapp_commerce.business_catalog._image_url", return_value="https://e-shelle.com/media/item.jpg")
	@patch("whatsapp_commerce.business_catalog._request_meta")
	@override_settings(WHATSAPP_COMMERCE_ENABLED=False)
	def test_business_catalog_sync_uses_own_waba_catalog_and_xaf_price(self, request, image_url):
		owner = get_user_model().objects.create_user(username="catalog-owner", password="test-password")
		business = BusinessProfile.objects.create(
			owner=owner,
			module=BusinessProfile.Module.GENERAL,
			name="Business catalogue",
			plan=BusinessProfile.Plan.BUSINESS,
			subscription_expires_at=timezone.now() + timezone.timedelta(days=10),
		)
		connection = BusinessWhatsAppConnection.objects.create(
			business=business,
			waba_id="801",
			phone_number_id="802",
			catalog_id="",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
		)
		connection.set_access_token("tenant-token")
		connection.save(update_fields=["access_token_encrypted"])
		item = BusinessCatalogItem.objects.create(
			business=business,
			title="Panier de fruits",
			description="Fruits locaux",
			price_label="2 500 XAF",
		)
		request.side_effect = [
			{"data": [{"id": "881", "name": "Catalogue"}]},
			{"id": "meta-item-801"},
		]

		from .business_catalog import sync_business_catalog_item

		self.assertTrue(sync_business_catalog_item(item))
		sync = BusinessCatalogWhatsAppSync.objects.get(business_catalog_item=item)
		self.assertEqual(sync.connection, connection)
		self.assertEqual(sync.whatsapp_product_id, "meta-item-801")
		self.assertEqual(sync.sync_status, BusinessCatalogWhatsAppSync.Status.SYNCED)
		self.assertEqual(request.call_args_list[0].args[:2], ("GET", "801/product_catalogs"))
		self.assertEqual(request.call_args_list[1].args[:2], ("POST", "881/products"))
		self.assertEqual(request.call_args_list[1].kwargs["token"], "tenant-token")
		product_data = request.call_args_list[1].kwargs["form_data"]
		self.assertEqual(product_data["price"], 250000)
		self.assertEqual(product_data["currency"], "XAF")
		self.assertIn(f"?produit={item.pk}", product_data["url"])

	@patch("whatsapp_commerce.business_catalog._request_meta")
	def test_business_catalog_sync_rejects_plan_without_catalog_entitlement(self, request):
		owner = get_user_model().objects.create_user(username="pro-owner", password="test-password")
		business = BusinessProfile.objects.create(
			owner=owner,
			module=BusinessProfile.Module.GENERAL,
			name="Business Pro",
			plan=BusinessProfile.Plan.PRO,
			subscription_expires_at=timezone.now() + timezone.timedelta(days=10),
		)
		connection = BusinessWhatsAppConnection.objects.create(
			business=business,
			waba_id="901",
			phone_number_id="902",
			status=BusinessWhatsAppConnection.Status.ACTIVE,
		)
		connection.set_access_token("pro-token")
		connection.save(update_fields=["access_token_encrypted"])
		item = BusinessCatalogItem.objects.create(business=business, title="Item", price_label="1000")

		from .business_catalog import sync_business_catalog_item

		self.assertFalse(sync_business_catalog_item(item))
		request.assert_not_called()

	@patch.dict(os.environ, {
		"WABA_ID": "waba-test",
		"WHATSAPP_PHONE_NUMBER_ID": "phone-test",
		"WHATSAPP_ACCESS_TOKEN": "test-token",
		"WHATSAPP_CATALOG_ID": "catalog-test",
	})
	@patch("whatsapp_commerce.services.requests.request")
	def test_product_sync_uses_catalog_id_and_records_meta_id(self, request):
		response = Mock(status_code=200)
		response.json.return_value = {"id": "meta-product-1"}
		request.return_value = response
		product = {
			"id": 17,
			"boutique_id": 3,
			"titre": "Formation test",
			"description": "Description produit",
			"prix": "2500",
			"is_published": True,
			"url": "https://e-shelle.com/boutique/formation-test/",
			"image_url": "https://e-shelle.com/media/product.jpg",
		}

		self.assertTrue(sync_product_to_whatsapp_catalog(product))

		sync = ProductWhatsAppSync.objects.get(boutique_product_id=17, waba_id="waba-test")
		self.assertEqual(sync.whatsapp_product_id, "meta-product-1")
		self.assertEqual(sync.sync_status, "synced")
		self.assertTrue(request.call_args.args[1].endswith("/catalog-test/products"))
		self.assertEqual(request.call_args.kwargs["data"]["retailer_id"], "17")

	@patch.dict(os.environ, {
		"WABA_ID": "waba-test",
		"WHATSAPP_PHONE_NUMBER_ID": "phone-test",
		"WHATSAPP_ACCESS_TOKEN": "test-token",
		"WHATSAPP_CATALOG_ID": "catalog-test",
	})
	@patch("whatsapp_commerce.services.requests.request", side_effect=requests.RequestException("offline"))
	def test_meta_failure_is_swallowed_and_recorded(self, request):
		product = {
			"id": 18,
			"boutique_id": 3,
			"titre": "Produit test",
			"description": "Description",
			"prix": "1000",
			"is_published": True,
			"url": "https://e-shelle.com/boutique/produit-test/",
			"image_url": "https://e-shelle.com/media/product.jpg",
		}

		self.assertFalse(sync_product_to_whatsapp_catalog(product))
		self.assertEqual(ProductWhatsAppSync.objects.get(boutique_product_id=18).sync_status, "failed")

	@patch("whatsapp_commerce.services.requests.request")
	def test_abandoned_message_requires_phone_consent(self, request):
		view = ProductView.objects.create(
			boutique_product_id=7,
			visitor_phone="+237699000001",
			whatsapp_opt_in=False,
		)

		self.assertFalse(send_abandoned_cart_whatsapp(view))
		request.assert_not_called()

	def test_schema_extension_is_additive(self):
		extension = get_whatsapp_schema_extension({
			"id": 4,
			"slug": "produit-test",
			"titre": "Produit test",
			"url": "https://e-shelle.com/boutique/produit-test/",
		})

		self.assertEqual(extension["additionalProperty"][0]["value"], "WhatsApp officiel")
