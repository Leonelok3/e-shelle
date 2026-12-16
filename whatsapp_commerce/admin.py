from django.conf import settings
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_http_methods

from whatsapp_agent.forms import TemplateSelectionForm
from whatsapp_agent.models import Campagne

from .business_campaigns import MAX_CAMPAIGN_RECIPIENTS, _active_connection, prepare_campaign
from .campaign_market import audience_for_market, template_matches_language
from .campaigns import business_campaign_template_catalog
from .entitlements import whatsapp_entitlements
from .models import (
	BusinessWhatsAppAudit, BusinessWhatsAppConnection, BusinessWhatsAppVoiceCall,
	BusinessWhatsAppVoiceProfile, ManagedCampaignRequest, WhatsAppProviderReferral,
)
from .voice_pilot import publish_snapshot
from .onboarding import MetaOnboardingError


@admin.register(ManagedCampaignRequest)
class ManagedCampaignRequestAdmin(admin.ModelAdmin):
    change_form_template = "admin/whatsapp_commerce/managedcampaignrequest/change_form.html"
    list_display = ("offer_name", "business", "country", "language", "daily_target", "status", "created_at")
    list_filter = ("status", "country", "language")
    list_select_related = ("business",)
    search_fields = ("offer_name", "business__name")
    fields = (
        "business", "submitted_by", "offer_name", "catalogue_item", "offer_url", "country",
        "language", "objective", "daily_target", "brief", "created_at", "status", "response", "campaign",
    )
    readonly_fields = fields[:-3]

    def has_add_permission(self, request):
        return False

    def get_urls(self):
        prepare = self.admin_site.admin_view(require_http_methods(["GET", "POST"])(self.prepare_view))
        return [
            path("<int:object_id>/prepare/", prepare, name="whatsapp_commerce_managedcampaignrequest_prepare"),
            *super().get_urls(),
        ]

    def prepare_view(self, request, object_id):
        brief = get_object_or_404(self.get_queryset(request), pk=object_id)
        if not self.has_change_permission(request, brief):
            raise PermissionDenied
        change_url = "admin:whatsapp_commerce_managedcampaignrequest_change"
        if brief.campaign_id or brief.status == ManagedCampaignRequest.Status.CLOSED:
            return redirect(change_url, object_id=object_id)

        business = brief.business
        audience = audience_for_market(business, brief.country, brief.language)
        templates = []
        error = ""
        if settings.WHATSAPP_COMMERCE_ENABLED and whatsapp_entitlements(business)["can_use_crm"] and _active_connection(business):
            try:
                templates = [
                    template for template in business_campaign_template_catalog(business)
                    if template["supported"] and template_matches_language(template, brief.language)
                ]
            except MetaOnboardingError as exc:
                error = str(exc)
        form = TemplateSelectionForm(request.POST or None, business=business)
        limit = min(brief.daily_target, MAX_CAMPAIGN_RECIPIENTS)
        if request.method == "POST" and templates and form.is_valid():
            selected = form.cleaned_data.get("selected")
            if not selected or not template_matches_language(selected, brief.language):
                form.add_error("meta_template", gettext("Choisissez un modèle Meta approuvé dans la langue du marché."))
            else:
                with transaction.atomic():
                    locked = ManagedCampaignRequest.objects.select_for_update().get(pk=brief.pk)
                    if locked.campaign_id or locked.status == ManagedCampaignRequest.Status.CLOSED:
                        return redirect(change_url, object_id=object_id)
                    campaign = prepare_campaign(
                        business=business, user=request.user, name=brief.offer_name, description=brief.brief,
                        selection=form.cleaned_data, eligible=audience, recipient_limit=limit,
                    )
                    if campaign:
                        locked.campaign = campaign
                        locked.status = ManagedCampaignRequest.Status.REVIEW
                        locked.save(update_fields=["campaign", "status"])
                        self.message_user(request, gettext("Le lot est préparé et le bilan est accessible au vendeur."), messages.SUCCESS)
                        return redirect(change_url, object_id=object_id)
                form.add_error(None, gettext("Aucun contact de cette entreprise n’a un consentement marketing actif."))

        return render(request, "admin/whatsapp_commerce/managedcampaignrequest/prepare.html", {
            **self.admin_site.each_context(request),
            "title": gettext("Préparer la campagne accompagnée"),
            "brief": brief, "templates": templates, "error": error, "form": form,
            "audience_count": audience.count(), "limit": limit,
        })

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "campaign":
            object_id = request.resolver_match.kwargs.get("object_id") if request.resolver_match else None
            brief = self.get_object(request, object_id) if object_id else None
            kwargs["queryset"] = Campagne.objects.filter(business_id=brief.business_id) if brief else Campagne.objects.none()
            kwargs["help_text"] = _("Reliez une campagne de cette entreprise pour donner accès à son bilan.")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


class BusinessWhatsAppVoiceProfileInline(admin.StackedInline):
	model = BusinessWhatsAppVoiceProfile
	extra = 0
	max_num = 1
	exclude = ("public_results",)
	readonly_fields = ("publication_consent_at",)


@admin.register(BusinessWhatsAppVoiceCall)
class BusinessWhatsAppVoiceCallAdmin(admin.ModelAdmin):
	list_display = ("id", "connection", "status", "error_code", "created_at", "answered_at")
	list_filter = ("status", "created_at")
	list_select_related = ("connection",)
	fields = readonly_fields = (
		"connection", "status", "error_code", "created_at", "answered_at", "pilot_language", "follow_up_closed_at", "updated_at",
	)

	def has_add_permission(self, request):
		return False

	def has_change_permission(self, request, obj=None):
		return False

	def has_delete_permission(self, request, obj=None):
		return False


@admin.register(BusinessWhatsAppAudit)
class BusinessWhatsAppAuditAdmin(admin.ModelAdmin):
	list_display = ("created_at", "connection", "contact", "event_type", "intent", "action")
	list_filter = ("event_type", "intent", "action", "created_at")
	search_fields = ("connection__business__name", "contact__phone", "contact__display_name")
	readonly_fields = (
		"connection", "contact", "event_type", "intent", "action", "details", "created_at",
	)


@admin.register(BusinessWhatsAppConnection)
class BusinessWhatsAppConnectionAdmin(admin.ModelAdmin):
	inlines = (BusinessWhatsAppVoiceProfileInline,)
	actions = ("publish_voice_results",)
	list_display = (
		"business", "display_phone_number", "status", "meta_phone_status",
		"meta_verified_name", "meta_quality_rating", "webhook_subscribed", "last_meta_sync_at",
	)
	list_filter = ("status", "meta_phone_status", "meta_quality_rating", "webhook_subscribed")
	search_fields = ("business__name", "waba_id", "phone_number_id", "display_phone_number")
	readonly_fields = (
		"business", "waba_id", "phone_number_id", "meta_business_id", "catalog_id",
		"display_phone_number", "phone_registered",
		"webhook_subscribed", "status", "last_error", "meta_phone_status",
		"meta_verified_name", "meta_quality_rating", "meta_messaging_limit", "last_meta_sync_at",
		"connected_at", "created_at", "updated_at",
	)
	exclude = ("access_token_encrypted",)

	@admin.action(description="Publier le bilan des appels après accord du prestataire")
	def publish_voice_results(self, request, queryset):
		published = 0
		for connection in queryset.select_related("call_assistant", "business"):
			profile = getattr(connection, "call_assistant", None)
			if profile and publish_snapshot(profile):
				published += 1
		self.message_user(request, f"{published} bilan(s) publié(s). Vérifiez l’accord et la validation d’au moins un appel test.")


@admin.register(WhatsAppProviderReferral)
class WhatsAppProviderReferralAdmin(admin.ModelAdmin):
	list_display = ("clicked_at", "source", "status", "business", "connection")
	list_filter = ("source", "status", "clicked_at")
	search_fields = ("business__name", "connection__display_phone_number")
	readonly_fields = (
		"source", "status", "business", "connection",
		"clicked_at", "signup_started_at", "connected_at",
	)


from django import forms
from .models import AgentMonthlyCost, CreditRequest
from .agent_finance import balance, credit_verified_request


class VerifiedRecharge(forms.ModelForm):
    verified = forms.BooleanField(label="Je confirme avoir vérifié le paiement et la quantité de crédits")
    amount_xaf = forms.IntegerField(min_value=1, max_value=2147483647, label="Montant encaissé en XAF")
    reference = forms.CharField(max_length=120, label="Référence de paiement unique")

    class Meta:
        model = CreditRequest
        fields = ["reference", "amount_xaf"]

    def clean_reference(self):
        from business.models import ManualProviderPaymentReference
        ref = self.cleaned_data["reference"].strip().lower()
        if (CreditRequest.objects.filter(reference=ref).exists() or
                ManualProviderPaymentReference.objects.filter(business=self.instance.business, reference=ref).exists()):
            raise forms.ValidationError("Référence déjà utilisée.")
        return ref


@admin.register(CreditRequest)
class RechargeAdmin(admin.ModelAdmin):
    list_display = ("business", "quantity", "requested_at", "amount_xaf", "credited_at", "credited_by")
    readonly_fields = ("business", "quantity", "requested_at", "credited_at", "credited_by")
    form = VerifiedRecharge

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return (not obj or not obj.credited_at) and super().has_change_permission(request, obj)

    def save_model(self, request, obj, form, change):
        credit_verified_request(obj.pk, obj.reference, obj.amount_xaf, request.user)
        obj.refresh_from_db()


@admin.register(AgentMonthlyCost)
class MonthlyCostAdmin(admin.ModelAdmin):
    list_display = ("business", "month", "text_xaf", "transcription_xaf", "synthesis_xaf", "other_xaf", "summary")
    list_select_related = ("business",)
    ordering = ("-month",)

    @admin.display(description="Recettes / commissions / marge estimée (XAF)")
    def summary(self, obj):
        return " / ".join(str(value) for value in balance(obj))
