import logging
import json
import secrets
import time
import urllib.parse
from datetime import timedelta

from django.apps import apps
from django.contrib.admin.views.decorators import staff_member_required
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import get_template
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.views.decorators.http import require_GET, require_POST
from django.views.decorators.cache import never_cache
from django.db.models import Q

from business.models import BusinessProfile
from immobilier_cameroun.agency import is_estate_agency, public_agency_properties
from salonhub.bookings.models import Appointment
from .bookings import owner_services
from .checkout import payment_status
from .voice import voice_available
from .activation import (
	DELIVERED, SEND_CONFIRMED, activation_context, configuration_blockers, connection_blockers,
)
from .automations import (
	cancel_scheduled_contact_messages,
	get_approved_template_catalog,
	schedule_template_follow_up,
)
from .business_catalog import sync_business_catalog as sync_business_catalog_items
from .entitlements import whatsapp_entitlements
from .inbox_display import contact_page, conversation_context
from .inbox import send_business_reply
from .reply_jobs import set_agent_paused
from .models import (
	BusinessWhatsAppActivation,
	BusinessWhatsAppAudit,
	BusinessWhatsAppBooking,
	BusinessCatalogWhatsAppSync,
	BusinessWhatsAppConnection,
	BusinessWhatsAppContact,
	BusinessWhatsAppMessage,
	ProductView,
	ScheduledBusinessWhatsAppMessage,
	WhatsAppProviderReferral,
	WhatsAppDraftOrder,
)
from .onboarding import (
	COEXISTENCE_FINISH_EVENT,
	EXISTING_WABA_ID,
	EXISTING_WABA_TARGET_BUSINESS_ID,
	EXISTING_WABA_TARGET_PUBLIC_SLUG,
	MetaOnboardingError,
	connect_business,
	deregister_connection_phone,
	refresh_connection_metadata,
	resubscribe_connection_webhook,
	retry_connection_setup,
	sync_existing_waba,
)
from .services import get_whatsapp_order_url, normalize_phone

logger = logging.getLogger(__name__)


@require_GET
def provider_referral_click(request):
	referral = WhatsAppProviderReferral.objects.create(
		source="whatsapp_business_sales_page",
	)
	request.session["whatsapp_provider_referral_id"] = referral.pk
	message = (
		"Bonjour E-Shelle, je souhaite vérifier mon éligibilité et commander "
		"la mise en service WhatsApp Business API à 25 000 FCFA."
	)
	return redirect(f"https://wa.me/237687156257?text={urllib.parse.quote(message)}")


def _record_provider_audit(connection, event_type, details=None, actor=None):
	audit_details = dict(details or {})
	if actor is not None:
		audit_details["staff_user_id"] = actor.pk
		audit_details["staff_username"] = actor.get_username()
	BusinessWhatsAppAudit.objects.create(
		connection=connection,
		event_type=event_type,
		action=event_type,
		details=audit_details,
	)


def _provider_connection_or_404(connection_id):
	return get_object_or_404(
		BusinessWhatsAppConnection.objects.select_related("business", "business__owner"),
		pk=connection_id,
	)


@staff_member_required
@require_GET
def tech_provider_dashboard(request):
	query = request.GET.get("q", "").strip()[:100]
	status_filter = request.GET.get("status", "").strip()
	connections = BusinessWhatsAppConnection.objects.select_related(
		"business", "business__owner"
	).order_by("-connected_at", "-updated_at")
	if status_filter in dict(BusinessWhatsAppConnection.Status.choices):
		connections = connections.filter(status=status_filter)
	else:
		status_filter = ""
	if query:
		connections = connections.filter(
			Q(business__name__icontains=query)
			| Q(business__owner__username__icontains=query)
			| Q(business__owner__email__icontains=query)
			| Q(display_phone_number__icontains=query)
			| Q(waba_id__icontains=query)
			| Q(phone_number_id__icontains=query)
		)
	referrals = WhatsAppProviderReferral.objects.select_related(
		"business", "connection"
	).order_by("-clicked_at")[:100]
	return render(
		request,
		"whatsapp_commerce/tech_provider_dashboard.html",
		{
			"connections": connections[:200],
			"referrals": referrals,
			"query": query,
			"status_filter": status_filter,
			"status_choices": BusinessWhatsAppConnection.Status.choices,
			"whatsapp_enabled": bool(getattr(settings, "WHATSAPP_COMMERCE_ENABLED", False)),
			"counts": {
				"total": BusinessWhatsAppConnection.objects.exclude(
					status=BusinessWhatsAppConnection.Status.DISCONNECTED
				).count(),
				"active": BusinessWhatsAppConnection.objects.filter(
					status=BusinessWhatsAppConnection.Status.ACTIVE
				).count(),
				"action_required": BusinessWhatsAppConnection.objects.filter(
					status=BusinessWhatsAppConnection.Status.ACTION_REQUIRED
				).count(),
				"referrals": WhatsAppProviderReferral.objects.count(),
			},
		},
	)


@staff_member_required
@require_POST
def tech_provider_refresh(request, connection_id):
	connection = _provider_connection_or_404(connection_id)
	if not getattr(settings, "WHATSAPP_COMMERCE_ENABLED", False):
		messages.error(request, "Les opérations WhatsApp Meta sont désactivées côté serveur.")
		return redirect("whatsapp_commerce:tech_provider_dashboard")
	try:
		data = refresh_connection_metadata(connection)
	except MetaOnboardingError as exc:
		_record_provider_audit(
			connection, "provider_metadata_refresh_failed", {"error": str(exc)}, actor=request.user
		)
		logger.warning("Tech Provider metadata refresh failed for connection %s: %s", connection.pk, exc)
		messages.error(request, f"Actualisation Meta impossible pour {connection.business.name} : {exc}")
	else:
		connection.display_phone_number = str(data.get("display_phone_number", ""))[:32]
		connection.meta_phone_status = str(data.get("status", ""))[:32]
		connection.meta_verified_name = str(data.get("verified_name", ""))[:180]
		connection.meta_quality_rating = str(data.get("quality_rating", ""))[:32]
		connection.meta_messaging_limit = str(
			data.get("whatsapp_business_manager_messaging_limit", "")
		)[:64]
		connection.last_meta_sync_at = timezone.now()
		connection.save(update_fields=[
			"display_phone_number",
			"meta_phone_status",
			"meta_verified_name",
			"meta_quality_rating",
			"meta_messaging_limit",
			"last_meta_sync_at",
			"updated_at",
		])
		_record_provider_audit(
			connection,
			"provider_metadata_refreshed",
			{"meta_phone_status": connection.meta_phone_status},
			actor=request.user,
		)
		messages.success(request, f"Informations Meta actualisées pour {connection.business.name}.")
	return redirect("whatsapp_commerce:tech_provider_dashboard")


@staff_member_required
@require_POST
def tech_provider_resubscribe(request, connection_id):
	connection = _provider_connection_or_404(connection_id)
	if not getattr(settings, "WHATSAPP_COMMERCE_ENABLED", False):
		messages.error(request, "Les opérations WhatsApp Meta sont désactivées côté serveur.")
		return redirect("whatsapp_commerce:tech_provider_dashboard")
	if request.POST.get("confirm") != "RESUBSCRIBE":
		messages.error(request, "Confirmez explicitement la réactivation du webhook.")
		return redirect("whatsapp_commerce:tech_provider_dashboard")
	try:
		resubscribe_connection_webhook(connection)
	except MetaOnboardingError as exc:
		_record_provider_audit(
			connection, "provider_webhook_resubscribe_failed", {"error": str(exc)}, actor=request.user
		)
		logger.warning("Tech Provider webhook resubscribe failed for connection %s: %s", connection.pk, exc)
		messages.error(request, f"Réactivation du webhook impossible : {exc}")
	else:
		connection.webhook_subscribed = True
		connection.save(update_fields=["webhook_subscribed", "updated_at"])
		_record_provider_audit(connection, "provider_webhook_resubscribed", actor=request.user)
		messages.success(request, f"Webhook réactivé pour {connection.business.name}.")
	return redirect("whatsapp_commerce:tech_provider_dashboard")


@staff_member_required
@require_POST
def tech_provider_deregister(request, connection_id):
	connection = _provider_connection_or_404(connection_id)
	if not getattr(settings, "WHATSAPP_COMMERCE_ENABLED", False):
		messages.error(request, "Les opérations WhatsApp Meta sont désactivées côté serveur.")
		return redirect("whatsapp_commerce:tech_provider_dashboard")
	if (
		request.POST.get("confirm") != "DEREGISTER"
		or request.POST.get("business_name", "").strip() != connection.business.name
	):
		messages.error(request, "Confirmez l’action et le nom exact de l’entreprise avant le désenregistrement.")
		return redirect("whatsapp_commerce:tech_provider_dashboard")
	if not connection.phone_registered:
		messages.error(request, "Ce numéro n’est pas enregistré sur Cloud API selon E-Shelle.")
		return redirect("whatsapp_commerce:tech_provider_dashboard")
	try:
		deregister_connection_phone(connection)
	except MetaOnboardingError as exc:
		_record_provider_audit(
			connection, "provider_phone_deregister_failed", {"error": str(exc)}, actor=request.user
		)
		logger.warning("Tech Provider phone deregistration failed for connection %s: %s", connection.pk, exc)
		messages.error(request, f"Meta n’a pas désenregistré le numéro : {exc}")
	else:
		connection.phone_registered = False
		connection.status = BusinessWhatsAppConnection.Status.ACTION_REQUIRED
		connection.meta_phone_status = "DEREGISTERED"
		connection.last_meta_sync_at = timezone.now()
		connection.last_error = (
			"Numéro désenregistré par l’équipe E-Shelle. Une nouvelle inscription Cloud API "
			"et le PIN de vérification sont nécessaires avant la reprise."
		)
		connection.save(update_fields=[
			"phone_registered", "status", "meta_phone_status", "last_meta_sync_at",
			"last_error", "updated_at",
		])
		_record_provider_audit(connection, "provider_phone_deregistered", actor=request.user)
		messages.success(request, f"Le numéro de {connection.business.name} a été désenregistré de Cloud API.")
	return redirect("whatsapp_commerce:tech_provider_dashboard")


@staff_member_required
@require_GET
def tech_provider_status(request):
	return JsonResponse(
		{
			"whatsapp_commerce_enabled": bool(getattr(settings, "WHATSAPP_COMMERCE_ENABLED", False)),
			"whatsapp_business_automations_enabled": bool(
				getattr(settings, "WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED", False)
			),
			"whatsapp_dry_run": bool(getattr(settings, "WHATSAPP_DRY_RUN", True)),
			"tech_provider_app_id_configured": bool(
				getattr(settings, "WHATSAPP_TECH_PROVIDER_APP_ID", "")
			),
			"whatsapp_api_url_configured": bool(
				getattr(settings, "WHATSAPP_PHONE_ID", "")
				and getattr(settings, "WHATSAPP_API_URL", "")
			),
		}
	)


def _owned_business(request, business_id):
	return get_object_or_404(BusinessProfile, pk=business_id, owner=request.user)


def _verified_provider_payment(business):
	from business.services import verified_provider_whatsapp_payment

	return verified_provider_whatsapp_payment(business)


def _provider_special_offer_url(business):
	return f"{reverse('provider_special_offer')}?business={business.pk}"


@login_required
@require_GET
@never_cache
def business_whatsapp_dashboard(request, business_id):
	business = _owned_business(request, business_id)
	entitlements = whatsapp_entitlements(business)
	if not entitlements["can_connect"]:
		from .campaign_trials import trial_for

		if trial_for(business):
			return redirect("whatsapp_commerce:campaign_trial", business_id=business.pk)
		messages.error(
			request,
			"La connexion WhatsApp Business officielle (WABA) est disponible à partir de l'abonnement Croissance — Business à 15 000 XAF / 30 jours.",
		)
		return redirect("tarifs")
	connection = BusinessWhatsAppConnection.objects.filter(business=business).first()
	contacts = BusinessWhatsAppContact.objects.filter(business=business)
	is_estate = is_estate_agency(business)
	now = timezone.localtime()
	today = now.date()
	bookings = BusinessWhatsAppBooking.objects.filter(
		contact__business=business, appointment__status=Appointment.Status.CONFIRMED,
	).filter(
		Q(appointment__date__gt=today) | Q(appointment__date=today, appointment__time__gte=now.time())
	)
	draft_orders = list(WhatsAppDraftOrder.objects.filter(
		business=business, status__in=[
			WhatsAppDraftOrder.Status.DRAFT, WhatsAppDraftOrder.Status.AWAITING_CONFIRMATION,
			WhatsAppDraftOrder.Status.CONFIRMED,
		],
	).select_related("contact", "catalog_item", "boutique_order", "payment_transaction")[:50])
	for draft in draft_orders:
		draft.payment_display = payment_status(getattr(draft, "payment_transaction", None))
	agent_metrics = {
		"conversations": contacts.exclude(pipeline_status__in=[
			BusinessWhatsAppContact.PipelineStatus.WON,
			BusinessWhatsAppContact.PipelineStatus.LOST,
		]).count(),
		"sales_today": contacts.filter(
			pipeline_status=BusinessWhatsAppContact.PipelineStatus.WON,
			last_activity_at__date=today,
		).count(),
		"appointments_upcoming": bookings.count(),
		"follow_ups_pending": ScheduledBusinessWhatsAppMessage.objects.filter(
			connection__business=business,
			status=ScheduledBusinessWhatsAppMessage.Status.SCHEDULED,
		).count(),
		"conversion_percent": 0,
	}
	contact_count = contacts.count()
	if contact_count:
		agent_metrics["conversion_percent"] = round(
			contacts.filter(pipeline_status=BusinessWhatsAppContact.PipelineStatus.WON).count()
			* 100 / contact_count
		)
	status_filter = request.GET.get("status", "")
	query = request.GET.get("q", "").strip()[:100]
	if not entitlements["can_use_crm"]:
		contacts = contacts.none()
	if status_filter in dict(BusinessWhatsAppContact.PipelineStatus.choices):
		contacts = contacts.filter(pipeline_status=status_filter)
	else:
		status_filter = ""
	if query:
		contacts = contacts.filter(
			Q(display_name__icontains=query) | Q(phone__icontains=query)
		)
	contact = None
	contact_id = request.GET.get("contact")
	if contact_id and len(contact_id) <= 18 and contact_id.isascii() and contact_id.isdecimal() and entitlements["can_use_crm"]:
		contact = contacts.filter(pk=contact_id).first()
	needs_reply = request.GET.get("attention") == "1"
	if needs_reply:
		contacts = contacts.filter(agent_paused=True, opted_out_at__isnull=True)
	inbox = conversation_context(connection, contact, request.GET, now)
	selected_estate_property = (
		public_agency_properties(business).filter(pk=contact.selected_property_id).first()
		if is_estate and contact and contact.selected_property_id and not inbox.get("inbox_topic") else None
	)
	catalog_syncs = BusinessCatalogWhatsAppSync.objects.filter(
		connection=connection,
		business_catalog_item__business=business,
	).select_related("business_catalog_item")[:50] if connection else []
	meta_messaging_limit_display = ""
	if connection and connection.meta_messaging_limit:
		meta_messaging_limit = connection.meta_messaging_limit
		meta_messaging_limit_display = (
			f"{meta_messaging_limit}/24h"
			if meta_messaging_limit.isdecimal()
			else f"Limite Meta : {meta_messaging_limit}"
		)
	return render(
		request,
		"whatsapp_commerce/business_dashboard.html",
		{
			"business": business,
			"connection": connection,
			"activation": activation_context(connection),
			"meta_messaging_limit_display": meta_messaging_limit_display,
			"agent_enabled": bool(connection and connection.agent_enabled),
			"business_automations_enabled": bool(connection and connection.automations_enabled),
			"agent_tone": connection.agent_tone if connection else "friendly",
			"agent_catalog_items": business.catalog_items.filter(is_active=True).order_by("order", "-created_at"),
			"selected_agent_catalog_items": (
				list(connection.agent_catalog_items.values_list("pk", flat=True)) if connection else []
			),
			"agent_metrics": agent_metrics,
			"agent_globally_enabled": getattr(settings, "WHATSAPP_COMMERCE_AI_ENABLED", False),
			"contacts": contact_page(contacts, request.GET.get("page")),
			"needs_reply": needs_reply,
			"today": today,
			"selected_contact": contact,
			"selected_estate_property": selected_estate_property,
			**inbox,
			"entitlements": entitlements,
			"status_choices": BusinessWhatsAppContact.PipelineStatus.choices,
			"status_filter": status_filter,
			"search_query": query,
			"catalog_syncs": catalog_syncs,
			"catalog_item_count": business.catalog_items.count(),
			"automations_enabled": getattr(settings, "WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED", False),
			"scheduled_messages": (
				contact.scheduled_messages.all()[:10] if contact else []
			),
			"draft_orders": draft_orders,
			"booking_services": owner_services(business.owner_id).select_related("salon"),
			"is_estate": is_estate,
			"estate_available_count": public_agency_properties(business).count() if is_estate else 0,
			"upcoming_bookings": bookings.select_related("appointment__service", "property_visit__bien", "contact").order_by(
				"appointment__date", "appointment__time",
			)[:10],
			"voice_available": voice_available(),
			"signup_configured": bool(
				getattr(settings, "WHATSAPP_TECH_PROVIDER_APP_ID", "")
				and getattr(settings, "WHATSAPP_TECH_PROVIDER_APP_SECRET", "")
				and getattr(settings, "WHATSAPP_EMBEDDED_SIGNUP_CONFIG_ID", "")
			),
			"whatsapp_payment_verified": entitlements["can_connect"],
			"whatsapp_connection_needs_signup": bool(
				not connection
				or connection.status == BusinessWhatsAppConnection.Status.DISCONNECTED
			),
			"existing_waba_ids_configured": bool(
				business.pk == EXISTING_WABA_TARGET_BUSINESS_ID
				and business.public_slug == EXISTING_WABA_TARGET_PUBLIC_SLUG
				and connection
				and connection.waba_id == EXISTING_WABA_ID
				and bool(connection.access_token_encrypted)
			),
			"existing_waba_sync_available": bool(
				business.pk == EXISTING_WABA_TARGET_BUSINESS_ID
				and business.public_slug == EXISTING_WABA_TARGET_PUBLIC_SLUG
				and connection
				and connection.waba_id == EXISTING_WABA_ID
				and bool(connection.access_token_encrypted)
			),
		},
	)


@login_required
@require_POST
def sync_existing_waba_for_business(request, business_id):
	if business_id != EXISTING_WABA_TARGET_BUSINESS_ID:
		return HttpResponse(status=404)
	business = get_object_or_404(
		BusinessProfile,
		pk=EXISTING_WABA_TARGET_BUSINESS_ID,
		owner=request.user,
		public_slug=EXISTING_WABA_TARGET_PUBLIC_SLUG,
	)
	if not whatsapp_entitlements(business)["can_connect"]:
		messages.error(
			request,
			"La connexion WhatsApp Business officielle (WABA) est disponible à partir de l'abonnement Croissance — Business à 15 000 XAF / 30 jours.",
		)
		return redirect("tarifs")
	connection = BusinessWhatsAppConnection.objects.filter(business=business).first()
	if not connection or connection.waba_id != EXISTING_WABA_ID:
		messages.error(request, "La connexion WhatsApp dédiée à cette fiche est absente ou incorrecte.")
		return redirect("whatsapp_commerce:business_dashboard", business_id=business.pk)
	try:
		connection = sync_existing_waba(business)
	except MetaOnboardingError as exc:
		messages.error(request, str(exc))
	except IntegrityError:
		messages.error(request, "Ce compte ou numéro WhatsApp vient d’être relié à une autre fiche E-Shelle.")
	else:
		_record_provider_audit(
			connection,
			"provider_existing_waba_synced",
			{"meta_phone_status": connection.meta_phone_status},
		)
		messages.success(request, "Le compte WhatsApp existant a été vérifié et synchronisé.")
	return redirect("whatsapp_commerce:business_dashboard", business_id=business.pk)


@login_required
@require_POST
@transaction.atomic
def configure_sales_agent(request, business_id):
	business = _owned_business(request, business_id)
	connection = get_object_or_404(
		BusinessWhatsAppConnection.objects.select_for_update(no_key=True), business=business,
	)
	action = request.POST.get("action", "settings")
	url = reverse("whatsapp_commerce:business_dashboard", args=[business.pk]) + "#activation-agent"
	if action == "disable":
		connection.agent_enabled = False
		connection.save(update_fields=["agent_enabled", "updated_at"])
		messages.success(request, "Les réponses aux clients sont en pause.")
		return redirect(url)
	if not whatsapp_entitlements(business)["can_use_crm"]:
		messages.error(request, "Une formule Business ou Premium active est nécessaire.")
		return redirect(url)
	activation = BusinessWhatsAppActivation.objects.select_for_update().filter(connection=connection).first()
	if action == "settings":
		error = _save_agent_settings(request, connection, activation)
		if error:
			messages.error(request, error)
		else:
			messages.success(request, "Réglages enregistrés. Tu peux préparer un test sur ton téléphone.")
		return redirect(url)
	if not getattr(settings, "WHATSAPP_COMMERCE_AI_ENABLED", False):
		messages.error(request, "Les réponses automatiques doivent être activées côté E-Shelle.")
		return redirect(url)
	blockers = connection_blockers(connection) + configuration_blockers(activation)
	if blockers:
		messages.error(request, blockers[0])
		return redirect(url)
	if action == "start_test":
		error = _start_agent_test(request, connection, activation)
		if error:
			messages.error(request, error)
		else:
			messages.success(request, "Test prêt. Envoie le message indiqué depuis ton téléphone.")
	elif action == "enable":
		status = activation.test_reply.status if activation.test_reply_id else ""
		confirmed = request.POST.get("received_on_phone") == "on" and status in SEND_CONFIRMED
		if activation.test_phone_number_id != connection.phone_number_id or not (status in DELIVERED or confirmed):
			messages.error(request, "Vérifie la réception de la réponse de test sur ton téléphone avant d’activer l’agent.")
		else:
			if not connection.agent_enabled:
				activation.activated_at = timezone.now()
				activation.save(update_fields=["activated_at"])
			connection.agent_enabled = True
			connection.save(update_fields=["agent_enabled", "updated_at"])
			BusinessWhatsAppAudit.objects.create(
				connection=connection,
				event_type="sales_agent_activated",
				action="enabled",
				details={"owner_id": request.user.pk, "confirmed_on_phone": confirmed},
			)
			messages.success(request, "L’agent répond maintenant aux clients selon tes réglages.")
	return redirect(url)


def _test_in_progress(activation):
	if not activation or not activation.test_message_id:
		return False
	job = activation.test_message.reply_job
	return job.status in {job.Status.PENDING, job.Status.PROCESSING} and (
		job.status == job.Status.PROCESSING or activation.test_expires_at > timezone.now()
	)


def _save_agent_settings(request, connection, activation):
	if _test_in_progress(activation):
		return "Attends la fin du test avant de modifier les réglages."
	automations_enabled = request.POST.get("automations_enabled") == "on"
	if automations_enabled and connection.status != BusinessWhatsAppConnection.Status.ACTIVE:
		return "Les relances exigent une connexion WhatsApp active."
	tone = request.POST.get("agent_tone", "friendly")
	if tone not in {"professional", "friendly", "pidgin"}:
		return "Choisis un ton valide."
	hours = request.POST.get("opening_hours", "").strip()
	answer_hours = request.POST.get("answer_hours") == "on"
	answer_catalog = request.POST.get("answer_catalog") == "on"
	assist_sales = request.POST.get("assist_sales") == "on"
	is_estate = is_estate_agency(connection.business)
	if len(hours) > 500 or (answer_hours and not hours):
		return "Renseigne les horaires en 500 caractères maximum."
	try:
		item_ids = {int(value) for value in request.POST.getlist("agent_catalog_items")}
	except ValueError:
		return "Choisis des articles valides."
	items = list(connection.business.catalog_items.filter(pk__in=item_ids, is_active=True).values_list("pk", flat=True))
	if set(items) != item_ids or (answer_catalog and not items):
		return "Choisis au moins un article actif de cette entreprise pour répondre sur le catalogue."
	if not (answer_hours or answer_catalog or is_estate):
		return "Choisis au moins un sujet à tester, les horaires ou le catalogue."
	if is_estate:
		assist_sales = False
	booking_service_id = request.POST.get("booking_service", "").strip()
	booking_service = None
	if booking_service_id:
		if not booking_service_id.isascii() or not booking_service_id.isdecimal() or len(booking_service_id) > 18:
			return "Choisis une prestation valide."
		booking_service = owner_services(connection.business.owner_id).filter(pk=booking_service_id).first()
		if not booking_service:
			return "Cette prestation ne fait pas partie des agendas que tu peux gérer."
	activation = activation or BusinessWhatsAppActivation(connection=connection)
	changed = (
		(activation.opening_hours, activation.answer_hours, activation.answer_catalog, activation.assist_sales)
		!= (hours, answer_hours, answer_catalog, assist_sales)
		or connection.agent_tone != tone
		or set(connection.agent_catalog_items.values_list("pk", flat=True)) != item_ids
	)
	if changed:
		activation.test_code = activation.test_sender = activation.test_phone_number_id = ""
		activation.test_expires_at = activation.test_message = activation.test_reply = None
	activation.opening_hours = hours
	activation.answer_hours = answer_hours
	activation.answer_catalog = answer_catalog
	activation.assist_sales = assist_sales
	activation.booking_service = booking_service
	if voice_available():
		activation.voice_enabled = request.POST.get("voice_enabled") == "on"
	activation.save()
	connection.automations_enabled = automations_enabled
	connection.agent_tone = tone
	connection.save(update_fields=["automations_enabled", "agent_tone", "updated_at"])
	connection.agent_catalog_items.set(items)
	BusinessWhatsAppAudit.objects.create(
		connection=connection,
		event_type="sales_agent_configured",
		action="settings",
		details={"tone": tone, "catalog_item_ids": items, "automations_enabled": automations_enabled},
	)
	return ""


def _start_agent_test(request, connection, activation):
	if _test_in_progress(activation):
		return "Un message de test est déjà en cours de traitement."
	sender = normalize_phone(request.POST.get("test_sender", ""))
	if not sender or sender == normalize_phone(connection.display_phone_number):
		return "Indique un numéro WhatsApp de test avec son indicatif, différent du numéro connecté."
	activation.test_sender = sender
	activation.test_phone_number_id = connection.phone_number_id
	activation.test_code = secrets.token_hex(8)
	activation.test_expires_at = timezone.now() + timedelta(minutes=30)
	activation.test_message = activation.test_reply = None
	activation.save(update_fields=[
		"test_sender", "test_phone_number_id", "test_code", "test_expires_at", "test_message", "test_reply",
	])
	return ""


@login_required
@require_GET
def business_whatsapp_inbox(request):
	owned_businesses = BusinessProfile.objects.filter(owner=request.user).order_by("name", "pk")
	business_id = request.GET.get("business_id")
	if business_id:
		business = get_object_or_404(owned_businesses, pk=business_id)
		return redirect("whatsapp_commerce:business_dashboard", business_id=business.pk)

	connected_businesses = owned_businesses.filter(
		whatsapp_connection__status=BusinessWhatsAppConnection.Status.ACTIVE,
	)
	if connected_businesses.count() == 1:
		business = connected_businesses.first()
		return redirect("whatsapp_commerce:business_dashboard", business_id=business.pk)
	if connected_businesses.exists():
		businesses = connected_businesses
	else:
		businesses = owned_businesses
	return HttpResponse(
		get_template("whatsapp_commerce/inbox_entry.html").render({"businesses": businesses})
	)


@login_required
@require_GET
def start_business_connection(request, business_id):
	from .campaign_trials import can_connect_for_trial, connection_return_url

	business = _owned_business(request, business_id)
	paid = whatsapp_entitlements(business)["can_connect"]
	if not paid and not can_connect_for_trial(business):
		messages.error(
			request,
			"La connexion WhatsApp Business officielle (WABA) est disponible à partir de l'abonnement Croissance — Business à 15 000 XAF / 30 jours.",
		)
		return redirect("tarifs")
	connection = BusinessWhatsAppConnection.objects.filter(business=business).first()
	if connection and connection.status != BusinessWhatsAppConnection.Status.DISCONNECTED:
		messages.info(request, "Un compte WhatsApp est déjà associé à cette fiche.")
		return redirect(connection_return_url(business))
	state = secrets.token_urlsafe(32)
	referral_id = request.session.get("whatsapp_provider_referral_id")
	if referral_id:
		referral = WhatsAppProviderReferral.objects.filter(
			pk=referral_id,
			status__in=[
				WhatsAppProviderReferral.Status.CLICKED,
				WhatsAppProviderReferral.Status.FAILED,
			],
			clicked_at__gte=timezone.now() - timedelta(days=30),
		).first()
		if referral:
			referral.business = business
			referral.status = WhatsAppProviderReferral.Status.ONBOARDING
			referral.signup_started_at = timezone.now()
			referral.save(update_fields=["business", "status", "signup_started_at"])
	request.session["wa_embedded_signup"] = {
		"state": state,
		"business_id": business.pk,
		"issued_at": int(time.time()),
		"provider_referral_id": referral.pk if referral_id and referral else None,
	}
	response = render(
		request,
		"whatsapp_commerce/business_connect.html",
		{
			"business": business,
			"return_url": connection_return_url(business),
			"state": state,
			"signup_configured": bool(
				getattr(settings, "WHATSAPP_TECH_PROVIDER_APP_ID", "")
				and getattr(settings, "WHATSAPP_TECH_PROVIDER_APP_SECRET", "")
				and getattr(settings, "WHATSAPP_EMBEDDED_SIGNUP_CONFIG_ID", "")
			),
			"app_id": getattr(settings, "WHATSAPP_TECH_PROVIDER_APP_ID", ""),
			"config_id": getattr(settings, "WHATSAPP_EMBEDDED_SIGNUP_CONFIG_ID", ""),
			"graph_api_version": getattr(settings, "WHATSAPP_GRAPH_API_VERSION", "v25.0"),
		},
	)
	# Meta Embedded Signup posts the result back to the window that opened it.
	response["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"
	return response


@login_required
@require_POST
def complete_business_connection(request, business_id):
	from .campaign_trials import can_connect_for_trial, connection_return_url, trial_for

	business = _owned_business(request, business_id)
	paid = whatsapp_entitlements(business)["can_connect"]
	if not paid and not can_connect_for_trial(business):
		messages.error(
			request,
			"La connexion WhatsApp Business officielle (WABA) est disponible à partir de l'abonnement Croissance — Business à 15 000 XAF / 30 jours.",
		)
		return redirect("tarifs")
	if request.content_type != "application/json":
		return JsonResponse({"error": "Content-Type application/json requis."}, status=415)
	try:
		data = json.loads(request.body.decode("utf-8"))
	except (UnicodeDecodeError, json.JSONDecodeError):
		return JsonResponse({"error": "Données de connexion invalides."}, status=400)
	if not isinstance(data, dict):
		return JsonResponse({"error": "Données de connexion invalides."}, status=400)

	session = request.session.get("wa_embedded_signup", {})
	state = data.get("state", "")
	event = data.get("event")
	coexistence = event == COEXISTENCE_FINISH_EVENT
	try:
		issued_at = int(session.get("issued_at", 0)) if isinstance(session, dict) else 0
	except (TypeError, ValueError):
		issued_at = 0
	if (
		not isinstance(session, dict)
		or session.get("business_id") != business.pk
		or not secrets.compare_digest(str(session.get("state", "")), str(state))
		or int(time.time()) - issued_at > 900
		or event not in ("FINISH", COEXISTENCE_FINISH_EVENT)
	):
		return JsonResponse({"error": "Cette session Meta a expiré. Relancez la connexion."}, status=403)

	try:
		trial = trial_for(business) if not paid else None
		if trial is not None and not coexistence:
			phone_id = data.get("phone_number_id", "")
			if phone_id == settings.WHATSAPP_PHONE_ID or (trial.phone_number_id and trial.phone_number_id != phone_id):
				raise MetaOnboardingError("Ce numéro ne peut pas être associé à cet essai.")
		connection, ready = connect_business(
			business,
			code=data.get("code", ""),
			waba_id=data.get("waba_id", ""),
			phone_number_id=data.get("phone_number_id", ""),
			meta_business_id=data.get("business_id", ""),
			pin=data.get("pin", ""),
			**({"coexistence": True, "trial": trial} if coexistence else {}),
		)
	except MetaOnboardingError as exc:
		referral_id = session.get("provider_referral_id")
		if referral_id:
			WhatsAppProviderReferral.objects.filter(
				pk=referral_id,
				business=business,
				status=WhatsAppProviderReferral.Status.ONBOARDING,
			).update(status=WhatsAppProviderReferral.Status.FAILED)
		return JsonResponse({"error": str(exc)}, status=400)
	except IntegrityError:
		referral_id = session.get("provider_referral_id")
		if referral_id:
			WhatsAppProviderReferral.objects.filter(
				pk=referral_id,
				business=business,
				status=WhatsAppProviderReferral.Status.ONBOARDING,
			).update(status=WhatsAppProviderReferral.Status.FAILED)
		return JsonResponse(
			{"error": "Ce compte ou numéro WhatsApp vient d’être relié à une autre fiche E-Shelle."},
			status=409,
		)
	del request.session["wa_embedded_signup"]
	request.session.modified = True

	if ready:
		referral_id = session.get("provider_referral_id")
		if referral_id:
			WhatsAppProviderReferral.objects.filter(
				pk=referral_id,
				business=business,
				status=WhatsAppProviderReferral.Status.ONBOARDING,
			).update(
				status=WhatsAppProviderReferral.Status.CONNECTED,
				connection=connection,
				connected_at=timezone.now(),
			)
		_record_provider_audit(connection, "provider_embedded_signup_completed")
		return JsonResponse({"ok": True, "redirect": connection_return_url(business)})
	referral_id = session.get("provider_referral_id")
	if referral_id:
		WhatsAppProviderReferral.objects.filter(
			pk=referral_id,
			business=business,
			status=WhatsAppProviderReferral.Status.ONBOARDING,
		).update(status=WhatsAppProviderReferral.Status.FAILED)
	_record_provider_audit(
		connection,
		"provider_embedded_signup_action_required",
		{"error": connection.last_error},
	)
	return JsonResponse(
		{
			"ok": False,
			"pending": True,
			"error": connection.last_error,
			"redirect": connection_return_url(business),
		},
		status=202,
	)


@login_required
@require_POST
def retry_business_connection(request, business_id):
	from .campaign_trials import can_connect_for_trial, connection_return_url

	business = _owned_business(request, business_id)
	if not whatsapp_entitlements(business)["can_connect"] and not can_connect_for_trial(business):
		messages.error(
			request,
			"La connexion WhatsApp Business officielle (WABA) est disponible à partir de l'abonnement Croissance — Business à 15 000 XAF / 30 jours.",
		)
		return redirect("tarifs")
	connection = get_object_or_404(
		BusinessWhatsAppConnection,
		business=business,
		status=BusinessWhatsAppConnection.Status.ACTION_REQUIRED,
	)
	try:
		ready = retry_connection_setup(connection, request.POST.get("pin", ""))
	except MetaOnboardingError as exc:
		messages.error(request, str(exc))
	else:
		if ready:
			messages.success(request, "Le compte WhatsApp Business est connecté.")
		else:
			messages.error(request, connection.last_error)
	return redirect(connection_return_url(business))


@login_required
@require_POST
def reply_to_business_contact(request, business_id, contact_id):
	business = _owned_business(request, business_id)
	if not whatsapp_entitlements(business)["can_use_crm"]:
		messages.error(
			request,
			"La connexion WhatsApp Business officielle (WABA) est disponible à partir de l'abonnement Croissance — Business à 15 000 XAF / 30 jours.",
		)
		return redirect("tarifs")
	contact = get_object_or_404(BusinessWhatsAppContact, pk=contact_id, business=business)
	return_url = f"{reverse('whatsapp_commerce:business_dashboard', args=[business.pk])}?contact={contact.pk}#conversation"
	mode = request.POST.get("agent_mode")
	if mode in {"pause", "resume"}:
		paused = mode == "pause"
		set_agent_paused(contact.pk, paused)
		messages.success(request, "Conversation reprise par ton équipe." if paused else "Agent réactivé pour les prochains messages.")
		return redirect(return_url)
	try:
		upload = request.FILES.get("attachment")
		if upload is None:
			send_business_reply(contact, request.POST.get("body", "").strip())
		else:
			send_business_reply(contact, request.POST.get("body", "").strip(), upload=upload)
	except MetaOnboardingError as exc:
		if request.headers.get("X-Inbox-Reply") == "1":
			return JsonResponse({"error": str(exc)}, status=400)
		messages.error(request, str(exc))
	else:
		messages.success(request, "Réponse envoyée à Meta.")
		if request.headers.get("X-Inbox-Reply") == "1":
			return JsonResponse({"accepted": True})
	return redirect(return_url)


@login_required
@require_POST
def update_business_contact(request, business_id, contact_id):
	business = _owned_business(request, business_id)
	if not whatsapp_entitlements(business)["can_use_crm"]:
		messages.error(request, "Le CRM WhatsApp nécessite une formule Pro active.")
		return redirect("whatsapp_commerce:business_dashboard", business_id=business.pk)
	contact = get_object_or_404(BusinessWhatsAppContact, pk=contact_id, business=business)
	status = request.POST.get("pipeline_status", "")
	if status not in dict(BusinessWhatsAppContact.PipelineStatus.choices):
		messages.error(request, "Choisissez un statut de suivi valide.")
		return redirect(f"{reverse('whatsapp_commerce:business_dashboard', args=[business.pk])}?contact={contact.pk}")

	follow_up_value = request.POST.get("next_follow_up_at", "").strip()
	follow_up = parse_date(follow_up_value) if follow_up_value else None
	if follow_up_value and follow_up is None:
		messages.error(request, "La date de relance est invalide.")
		return redirect(f"{reverse('whatsapp_commerce:business_dashboard', args=[business.pk])}?contact={contact.pk}")

	tags = []
	for raw_tag in request.POST.get("tags", "").split(","):
		tag = raw_tag.strip()[:30]
		if tag and tag.casefold() not in {existing.casefold() for existing in tags}:
			tags.append(tag)
		if len(tags) == 10:
			break

	contact.pipeline_status = status
	contact.notes = request.POST.get("notes", "").strip()[:5000]
	contact.tags = tags
	contact.next_follow_up_at = follow_up
	contact.save(update_fields=["pipeline_status", "notes", "tags", "next_follow_up_at", "last_activity_at"])
	messages.success(request, "Le suivi de ce contact a été mis à jour.")
	return redirect(f"{reverse('whatsapp_commerce:business_dashboard', args=[business.pk])}?contact={contact.pk}")


@login_required
@require_POST
def update_business_contact_consent(request, business_id, contact_id):
	business = _owned_business(request, business_id)
	if not whatsapp_entitlements(business)["can_use_crm"]:
		messages.error(request, "Le CRM WhatsApp nécessite une formule Pro active.")
		return redirect("whatsapp_commerce:business_dashboard", business_id=business.pk)
	contact = get_object_or_404(BusinessWhatsAppContact, pk=contact_id, business=business)
	if request.POST.get("marketing_opt_in") == "on":
		if request.POST.get("consent_confirmed") != "on":
			messages.error(request, "Confirmez que le client a donné son accord explicite.")
			return redirect(f"{reverse('whatsapp_commerce:business_dashboard', args=[business.pk])}?contact={contact.pk}")
		source = request.POST.get("consent_source", "").strip()[:120]
		if len(source) < 5:
			messages.error(request, "Indiquez où et quand le consentement a été recueilli.")
			return redirect(f"{reverse('whatsapp_commerce:business_dashboard', args=[business.pk])}?contact={contact.pk}")
		contact.marketing_opt_in = True
		contact.consent_marketing = True
		contact.consent_source = source
		contact.consented_at = timezone.now()
		contact.consent_recorded_by = request.user
		contact.opted_out_at = None
		contact.save(update_fields=[
			"marketing_opt_in", "consent_marketing", "consent_source", "consented_at",
			"consent_recorded_by", "opted_out_at", "last_activity_at",
		])
		messages.success(request, "Le consentement explicite a été enregistré.")
	else:
		contact.marketing_opt_in = False
		contact.consent_marketing = False
		contact.consented_at = None
		contact.consent_source = ""
		contact.consent_recorded_by = None
		contact.save(update_fields=[
			"marketing_opt_in", "consent_marketing", "consented_at", "consent_source",
			"consent_recorded_by", "last_activity_at",
		])
		cancel_scheduled_contact_messages(contact, "Le consentement marketing a été retiré.")
		messages.success(request, "Le consentement a été retiré et les relances en attente annulées.")
	return redirect(f"{reverse('whatsapp_commerce:business_dashboard', args=[business.pk])}?contact={contact.pk}")


@login_required
@require_POST
def update_whatsapp_draft_order(request, business_id, draft_id):
	business = _owned_business(request, business_id)
	draft = get_object_or_404(
		WhatsAppDraftOrder.objects.select_related("contact", "catalog_item"),
		pk=draft_id,
		business=business,
	)
	action = request.POST.get("action")
	if action == "cancel":
		if draft.status not in {
			WhatsAppDraftOrder.Status.DRAFT,
			WhatsAppDraftOrder.Status.AWAITING_CONFIRMATION,
		}:
			messages.error(request, "Seule une demande non confirmée peut être annulée.")
		else:
			draft.status = WhatsAppDraftOrder.Status.CANCELLED
			draft.audit = {**draft.audit, "status_history": [*draft.audit.get("status_history", []), "cancelled"]}
			draft.save(update_fields=["status", "audit"])
			BusinessWhatsAppAudit.objects.create(
				connection=draft.connection,
				contact=draft.contact,
				event_type="draft_order_cancelled",
				action="business_owner_cancelled",
				details={"draft_id": draft.pk, "actor_id": request.user.pk},
			)
			messages.success(request, "La demande de commande a été annulée.")
	elif action == "confirm":
		latest_inbound = draft.contact.messages.filter(
			direction=BusinessWhatsAppMessage.Direction.INBOUND,
			created_at__gte=draft.created_at,
		).order_by("-created_at").first()
		from .orchestrator import is_explicit_draft_confirmation

		if not latest_inbound or not is_explicit_draft_confirmation(
			draft.contact,
			latest_inbound.body,
		):
			messages.error(request, "Attendez la confirmation explicite « OUI » du client avant de confirmer.")
		else:
			from .orchestrator import confirm_draft_order

			result = confirm_draft_order(
				draft.contact.phone,
				latest_inbound.body,
				business=business,
			)
			if result["status"] in {"confirmed", "already_confirmed"}:
				messages.success(request, f"Commande {result['order'].reference} confirmée.")
			else:
				messages.error(request, "La commande n’a pas pu être confirmée; vérifiez son état et le consentement.")
	else:
		messages.error(request, "Action de commande inconnue.")
	return redirect("whatsapp_commerce:business_dashboard", business_id=business.pk)
	return redirect(f"{reverse('whatsapp_commerce:business_dashboard', args=[business.pk])}?contact={contact.pk}")


@login_required
@require_GET
def business_approved_templates(request, business_id):
	business = _owned_business(request, business_id)
	if not getattr(settings, "WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED", False):
		return JsonResponse({"error": "Les relances WhatsApp sont désactivées par la configuration de sécurité."}, status=503)
	if not whatsapp_entitlements(business)["can_automate"]:
		return JsonResponse({"error": "Les relances automatiques nécessitent une formule Business active."}, status=403)
	try:
		templates = get_approved_template_catalog(business)
	except MetaOnboardingError as exc:
		return JsonResponse({"error": str(exc)}, status=400)
	return JsonResponse({
		"templates": [
			{
				"name": template.get("name", ""),
				"language": template.get("language", ""),
				"category": template.get("category", ""),
				"body_variables": _template_body_variable_count(template),
			}
			for template in templates
			if _template_body_supported(template)
		],
	})


def _template_body_supported(template):
	from .automations import _body_variable_count

	try:
		_body_variable_count(template)
		return True
	except MetaOnboardingError:
		return False


def _template_body_variable_count(template):
	from .automations import _body_variable_count

	try:
		return _body_variable_count(template)
	except MetaOnboardingError:
		return 0


@login_required
@require_POST
def schedule_business_template_follow_up(request, business_id, contact_id):
	business = _owned_business(request, business_id)
	if not getattr(settings, "WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED", False):
		messages.error(request, "Les relances WhatsApp sont désactivées par la configuration de sécurité.")
		return redirect("whatsapp_commerce:business_dashboard", business_id=business.pk)
	if not whatsapp_entitlements(business)["can_automate"]:
		messages.error(request, "Les relances automatiques nécessitent une formule Business active.")
		return redirect("whatsapp_commerce:business_dashboard", business_id=business.pk)
	contact = get_object_or_404(BusinessWhatsAppContact, pk=contact_id, business=business)
	if request.POST.get("confirm_send") != "on":
		messages.error(request, "Confirmez la relance planifiée avant de l’enregistrer.")
		return redirect(f"{reverse('whatsapp_commerce:business_dashboard', args=[business.pk])}?contact={contact.pk}")

	scheduled_for = parse_datetime(request.POST.get("scheduled_for", ""))
	if scheduled_for is not None and timezone.is_naive(scheduled_for):
		scheduled_for = timezone.make_aware(scheduled_for)
	try:
		raw_parameters = json.loads(request.POST.get("body_parameters", "[]"))
	except (TypeError, json.JSONDecodeError):
		raw_parameters = None
	if scheduled_for is None or not isinstance(raw_parameters, list):
		messages.error(request, "La date ou la liste de paramètres du modèle est invalide.")
		return redirect(f"{reverse('whatsapp_commerce:business_dashboard', args=[business.pk])}?contact={contact.pk}")
	try:
		schedule_template_follow_up(
			contact,
			template_name=request.POST.get("template_name", ""),
			template_language=request.POST.get("template_language", ""),
			body_parameters=raw_parameters,
			scheduled_for=scheduled_for,
			created_by=request.user,
		)
	except MetaOnboardingError as exc:
		messages.error(request, str(exc))
	else:
		messages.success(request, "La relance avec modèle approuvé est planifiée.")
	return redirect(f"{reverse('whatsapp_commerce:business_dashboard', args=[business.pk])}?contact={contact.pk}")


@login_required
@require_POST
def cancel_business_template_follow_up(request, business_id, contact_id, scheduled_id):
	business = _owned_business(request, business_id)
	contact = get_object_or_404(BusinessWhatsAppContact, pk=contact_id, business=business)
	scheduled = get_object_or_404(
		ScheduledBusinessWhatsAppMessage,
		pk=scheduled_id,
		contact=contact,
		status=ScheduledBusinessWhatsAppMessage.Status.SCHEDULED,
	)
	scheduled.status = ScheduledBusinessWhatsAppMessage.Status.CANCELLED
	scheduled.last_error = "Annulé par le propriétaire de la fiche."
	scheduled.save(update_fields=["status", "last_error", "updated_at"])
	messages.success(request, "La relance planifiée a été annulée.")
	return redirect(f"{reverse('whatsapp_commerce:business_dashboard', args=[business.pk])}?contact={contact.pk}")


@login_required
@require_POST
def sync_business_catalog(request, business_id):
	business = _owned_business(request, business_id)
	if not whatsapp_entitlements(business)["can_sync_catalog"]:
		messages.error(request, "La synchronisation du catalogue WhatsApp nécessite une formule Business active.")
		return redirect("whatsapp_commerce:business_dashboard", business_id=business.pk)
	connection = BusinessWhatsAppConnection.objects.filter(
		business=business,
		status=BusinessWhatsAppConnection.Status.ACTIVE,
	).first()
	if not connection:
		messages.error(request, "Connectez d’abord le compte WhatsApp Business de cette fiche.")
	elif not getattr(settings, "WHATSAPP_COMMERCE_ENABLED", False):
		messages.error(request, "La synchronisation Meta est désactivée par la configuration de sécurité.")
	else:
		result = sync_business_catalog_items(business)
		if result["total"] == 0:
			messages.info(request, "Aucun produit actif à synchroniser.")
		else:
			messages.success(
				request,
				f"Synchronisation terminée : {result['synced']} produit(s) sur {result['total']}.",
			)
	return redirect("whatsapp_commerce:business_dashboard", business_id=business.pk)


def _product_or_404(product_id):
	product_model = apps.get_model("boutique", "Produit")
	return get_object_or_404(product_model, pk=product_id, is_published=True)


def _session_key(request):
	if not request.session.session_key:
		request.session.create()
	return request.session.session_key or ""


def _visitor_ip(request):
	candidate = request.META.get("REMOTE_ADDR", "")
	try:
		import ipaddress

		return str(ipaddress.ip_address(candidate)) if candidate else None
	except ValueError:
		return None


@require_POST
def product_view_ping(request, product_id):
	if not getattr(settings, "WHATSAPP_COMMERCE_ENABLED", True):
		return HttpResponse(status=204)
	try:
		product = _product_or_404(product_id)
		ProductView.objects.create(
			boutique_product_id=product.pk,
			visitor_session_key=_session_key(request),
			visitor_ip=_visitor_ip(request),
		)
		return JsonResponse({"ok": True})
	except Exception:
		logger.warning("WhatsApp Commerce: vue produit non enregistrée (product_id=%s).", product_id, exc_info=True)
		return JsonResponse({"ok": False}, status=200)


@require_POST
def whatsapp_order_click(request, product_id):
	try:
		product = _product_or_404(product_id)
		if not getattr(settings, "WHATSAPP_COMMERCE_ENABLED", True):
			return redirect(reverse("boutique:detail", kwargs={"slug": product.slug}))

		session_key = _session_key(request)
		opted_in = request.POST.get("whatsapp_opt_in") == "on"
		phone = normalize_phone(request.POST.get("visitor_phone", "")) if opted_in else ""
		view = ProductView.objects.filter(
			boutique_product_id=product.pk,
			visitor_session_key=session_key,
			converted=False,
		).order_by("-viewed_at").first()
		if view is None:
			view = ProductView(
				boutique_product_id=product.pk,
				visitor_session_key=session_key,
				visitor_ip=_visitor_ip(request),
			)
		view.visitor_phone = phone or None
		view.whatsapp_opt_in = bool(phone and opted_in)
		view.save()

		order_url = get_whatsapp_order_url(product)
		if not order_url:
			logger.warning("WhatsApp Commerce: numéro officiel ou URL produit absent (product_id=%s).", product.pk)
			return redirect(reverse("boutique:detail", kwargs={"slug": product.slug}))
		return redirect(order_url)
	except Exception:
		logger.warning("WhatsApp Commerce: redirection de commande indisponible (product_id=%s).", product_id, exc_info=True)
		try:
			product = _product_or_404(product_id)
			return redirect(reverse("boutique:detail", kwargs={"slug": product.slug}))
		except Exception:
			return redirect("/boutique/")
