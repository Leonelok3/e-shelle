import urllib.parse

from django import forms
from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.core.validators import URLValidator
from django.db.models import Count, Q
from django.http import Http404
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html

from whatsapp_commerce.services import normalize_phone

from .models import (
    AICreditLedger,
    AppCommission,
    AppPromotionSlide,
    BoostCampaign,
    BusinessKeyAccount,
    BusinessKeyPaymentRequest,
    BusinessActivationCode,
    BusinessCatalogItem,
    BusinessCatalogItemImage,
    BusinessLeadEvent,
    BusinessProfile,
    BusinessReview,
    ClientAIKit,
    HomeAdSlide,
    PageDemoInteraction,
    PartnerCRMLead,
    PartnerLevel,
    PaymentRequest,
    PremiumSectorCampaign,
    PresentationSlide,
    ProviderPlan,
    UnmetSearchRequest,
    UnmetSearchResponse,
    PartnerLogo,
    FacebookShareLog,
)


class BusinessCatalogItemInline(admin.TabularInline):
    model = BusinessCatalogItem
    extra = 1
    fields = ("title", "title_en", "item_type", "description", "description_en", "price_label", "price_label_en", "order", "is_active")


@admin.register(BusinessProfile)
class BusinessProfileAdmin(admin.ModelAdmin):
    change_form_template = "admin/business/businessprofile/change_form.html"
    autocomplete_fields = ("owner",)
    inlines = (BusinessCatalogItemInline,)
    list_display = (
        "name", "module", "public_slug", "plan", "subscription_expires_at",
        "subscription_status", "days_left", "publication_status",
        "boost_status", "ai_credits", "views_count", "whatsapp_clicks", "phone_clicks",
        "leads_count", "is_active", "is_verified", "whatsapp_contact", "paid_activation",
    )
    list_filter = ("module", "plan", "is_active", "is_verified")
    search_fields = ("name", "slug", "public_slug", "country", "city", "district", "phone", "whatsapp", "promo_headline")
    fieldsets = (
        (None, {
            "fields": (
                "owner", "module", "name", "name_en", "slug", "public_slug", "country", "city", "district",
                "phone", "whatsapp", "description", "description_en", "logo", "is_active", "is_verified",
            )
        }),
        ("Publicite page d'accueil", {
            "fields": ("promo_headline", "promo_headline_en", "promo_offer", "promo_offer_en", "promo_image", "promo_url"),
            "description": "Ces champs alimentent le hero et les blocs Premium/Business de la page d'accueil.",
        }),
        ("Abonnement et performance", {
            "fields": (
                "plan", "activation_status", "subscription_started_at",
                "subscription_expires_at", "free_visibility_expires_at",
                "is_trial", "boost_expires_at", "ai_credits",
                "views_count", "whatsapp_clicks", "phone_clicks", "detail_clicks",
                "leads_count", "economic_score", "facebook_shared_at", "last_facebook_post_id",
            )
        }),
        ("Lien technique", {
            "fields": ("content_type", "object_id", "created_at", "updated_at"),
            "classes": ("collapse",),
        }),
    )
    readonly_fields = (
        "views_count", "whatsapp_clicks", "phone_clicks", "detail_clicks",
        "leads_count", "economic_score", "facebook_shared_at", "last_facebook_post_id", "created_at", "updated_at",
    )
    actions = ("activate_pro_30_days", "activate_business_30_days", "activate_premium_30_days", "boost_7_days")

    def get_urls(self):
        return [
            path(
                "<int:object_id>/importer-carte/", self.admin_site.admin_view(self.import_menu),
                name="business_businessprofile_import_menu",
            ),
            path(
                "<int:object_id>/apercu-commande/", self.admin_site.admin_view(self.preview_menu_order),
                name="business_businessprofile_preview_order",
            ),
        ] + super().get_urls()

    def preview_menu_order(self, request, object_id):
        from .public_directory import render_restaurant_order

        business = self.get_object(request, str(object_id))
        if business is None or business.module != BusinessProfile.Module.RESTO:
            raise Http404
        if not self.has_change_permission(request, business) or not request.user.has_perm("business.change_businesscatalogitem"):
            raise PermissionDenied
        return render_restaurant_order(
            request, business, back_url=reverse("admin:business_businessprofile_change", args=[business.pk]),
        )

    def import_menu(self, request, object_id):
        from .restaurant_menu_views import menu_import

        business = self.get_object(request, str(object_id))
        if business is None or business.module != BusinessProfile.Module.RESTO:
            raise Http404
        if not self.has_change_permission(request, business) or not request.user.has_perms(
            ("business.add_businesscatalogitem", "business.change_businesscatalogitem")
        ):
            raise PermissionDenied
        return menu_import(
            request, business, reverse("admin:business_businessprofile_change", args=[business.pk]),
            admin_context=self.admin_site.each_context(request),
        )

    @admin.display(description="Abonnement")
    def subscription_status(self, obj):
        return "Actif" if obj.subscription_active else "Expire/Gratuit"

    @admin.display(description="Visibilité")
    def publication_status(self, obj):
        return "Publiée" if obj.is_published else "Non publiée"

    @admin.display(description="Boost")
    def boost_status(self, obj):
        return "Actif" if obj.boost_active else "-"

    @admin.display(description="Jours restants")
    def days_left(self, obj):
        if not obj.subscription_expires_at:
            return "-"
        delta = obj.subscription_expires_at - timezone.now()
        if delta.days < 0:
            return "Expire"
        label = "Essai" if obj.is_trial else "Abo"
        return f"{delta.days}j ({label})"

    @admin.display(description="WhatsApp")
    def whatsapp_contact(self, obj):
        number = obj.clean_whatsapp_number
        if not number:
            return "-"
        text = f"Bonjour, ici E-Shelle au sujet de votre fiche {obj.name}."
        return format_html(
            '<a href="https://wa.me/{}?text={}" target="_blank">Contacter</a>',
            number, urllib.parse.quote(text),
        )

    @admin.display(description="Abonnement payé")
    def paid_activation(self, obj):
        if not obj.owner_id:
            return "Propriétaire requis"
        query = urllib.parse.urlencode({"business": obj.pk, "requested_by": obj.owner_id})
        return format_html('<a href="{}?{}">Enregistrer un paiement</a>', reverse("admin:business_paymentrequest_add"), query)

    @admin.action(description="Accorder Pro 30 jours hors encaissement")
    def activate_pro_30_days(self, request, queryset):
        for profile in queryset:
            profile.activate_plan(BusinessProfile.Plan.PRO, 30)

    @admin.action(description="Accorder Business 30 jours hors encaissement")
    def activate_business_30_days(self, request, queryset):
        for profile in queryset:
            profile.activate_plan(BusinessProfile.Plan.BUSINESS, 30)

    @admin.action(description="Accorder Premium 30 jours hors encaissement")
    def activate_premium_30_days(self, request, queryset):
        for profile in queryset:
            profile.activate_plan(BusinessProfile.Plan.PREMIUM, 30)

    @admin.action(description="Booster 7 jours")
    def boost_7_days(self, request, queryset):
        for profile in queryset:
            profile.activate_boost(7)


class BusinessCatalogItemImageInline(admin.TabularInline):
    model = BusinessCatalogItemImage
    extra = 1


@admin.register(BusinessCatalogItem)
class BusinessCatalogItemAdmin(admin.ModelAdmin):
    inlines = (BusinessCatalogItemImageInline,)
    list_display = (
        "title", "business", "item_type", "price_label",
        "views_count", "is_active", "order", "updated_at",
    )
    list_filter = ("item_type", "is_active", "business__module")
    search_fields = ("title", "description", "business__name", "price_label")
    list_editable = ("is_active", "order")
    autocomplete_fields = ("business",)


@admin.register(BusinessReview)
class BusinessReviewAdmin(admin.ModelAdmin):
    list_display = ("business", "author_name", "rating", "is_approved", "created_at")
    list_filter = ("rating", "is_approved", "business__module")
    search_fields = ("author_name", "comment", "business__name")
    list_editable = ("is_approved",)
    autocomplete_fields = ("business",)


from . import chariow_admin


class ProviderPlanForm(forms.ModelForm):
    class Meta:
        model = ProviderPlan
        fields = "__all__"

    def clean_chariow_product_id(self):
        import re
        from django.conf import settings
        value = self.cleaned_data["chariow_product_id"]
        if value and not settings.CHARIOW_API_KEY:
            raise forms.ValidationError("Configure la clé API Chariow sur le serveur avant ce réglage. Laisse ce champ vide pour la validation manuelle.")
        if value and not re.fullmatch(r"prd_[A-Za-z0-9_-]{1,96}", value):
            raise forms.ValidationError("Utilise l’identifiant produit Chariow commençant par prd_.")
        if value and ProviderPlan.objects.exclude(pk=self.instance.pk).filter(chariow_product_id=value).exists():
            raise forms.ValidationError("Produit déjà affecté à une autre formule.")
        return value


@admin.register(ProviderPlan)
class ProviderPlanAdmin(admin.ModelAdmin):
    form = ProviderPlanForm
    list_display = ("name", "code", "chariow_url", "chariow_product_id", "plan_level", "monthly_price_xaf", "duration_days", "included_boost_days", "included_ai_credits", "is_active")
    list_filter = ("plan_level", "is_active")
    search_fields = ("name", "code")
    list_editable = ("is_active",)


class HomeAdSlideForm(forms.ModelForm):
    class Meta:
        model = HomeAdSlide
        fields = "__all__"

    def clean_demo_button_url(self):
        url = self.cleaned_data["demo_button_url"]
        if url:
            URLValidator(schemes=["https"])(url)
        return url

    def clean(self):
        values = super().clean()
        if "media_type" not in self.fields:
            return values
        image, video, video_url = values.get("image"), values.get("video"), values.get("video_url")
        in_header = values.get("show_in_home_header")
        in_restaurant_demos = values.get("show_in_restaurant_demos")
        in_video_ads = values.get("show_in_video_ads")
        featured_page = values.get("featured_page")
        media_placement = in_header or in_restaurant_demos or in_video_ads or featured_page
        media_type = values.get("media_type")
        if in_restaurant_demos and media_type != HomeAdSlide.MediaType.VIDEO:
            self.add_error("media_type", "Sélectionne Vidéo pour publier une démonstration restaurant.")
        if in_video_ads and media_type != HomeAdSlide.MediaType.VIDEO:
            self.add_error("media_type", "Sélectionne Vidéo pour publier dans le portfolio.")
        if featured_page and media_type != HomeAdSlide.MediaType.VIDEO:
            self.add_error("featured_page", "Sélectionne le type Vidéo pour utiliser cet emplacement.")
        if not image and (media_type == HomeAdSlide.MediaType.IMAGE or not media_placement):
            self.add_error("image", "Ajoute une image. Pour une vidéo d’en-tête, de démonstration ou de portfolio, l’affiche est facultative.")
        if not media_placement:
            return values
        if image and "image" in self.files:
            if not image.name.lower().endswith((".webp", ".jpg", ".jpeg", ".png")):
                self.add_error("image", "Utilise une image WebP, JPEG ou PNG.")
            if image.size > 5 * 1024 * 1024:
                self.add_error("image", "L’image doit peser au maximum 5 Mo.")
        if media_type == HomeAdSlide.MediaType.VIDEO:
            if not video and not video_url:
                self.add_error("video", "Ajoute une vidéo ou son lien HTTPS direct.")
            if video and not video.name.lower().endswith((".mp4", ".webm")):
                self.add_error("video", "Utilise un fichier MP4 ou WebM.")
            if video and "video" in self.files and video.size > 40 * 1024 * 1024:
                self.add_error("video", "La vidéo doit peser au maximum 40 Mo.")
            if video_url:
                url = urllib.parse.urlsplit(video_url)
                if url.scheme != "https" or not url.path.lower().endswith((".mp4", ".webm")):
                    self.add_error("video_url", "Utilise un lien HTTPS direct vers un fichier MP4 ou WebM.")
        if values.get("starts_at") and values.get("ends_at") and values["starts_at"] >= values["ends_at"]:
            self.add_error("ends_at", "La fin doit être postérieure au début.")
        return values


@admin.register(HomeAdSlide)
class HomeAdSlideAdmin(admin.ModelAdmin):
    form = HomeAdSlideForm
    list_display = (
        "preview",
        "title",
        "business",
        "media_type",
        "badge",
        "city",
        "order",
        "is_active",
        "show_in_home_header",
        "show_in_restaurant_demos",
        "show_in_video_ads",
        "featured_page",
        "demo_results",
        "impressions_count",
        "clicks_count",
        "ctr_display",
        "starts_at",
        "ends_at",
        "updated_at",
    )
    list_filter = ("is_active", "featured_page", "show_in_home_header", "show_in_restaurant_demos", "show_in_video_ads", "media_type", "badge", "business__module", "business__plan")
    search_fields = ("title", "subtitle", "business__name", "city")
    list_editable = ("order", "is_active")
    autocomplete_fields = ("business",)
    readonly_fields = ("preview", "impressions_count", "clicks_count", "ctr_display", "created_at", "updated_at", "demo_results")
    fieldsets = (
        ("Contenu du slide", {
            "fields": ("business", "title", "title_en", "subtitle", "subtitle_en", "media_type", "image", "video", "video_url", "badge", "badge_en", "city"),
            "description": "Pour l’en-tête, privilégie une image WebP, JPEG ou PNG de 1 200 × 1 500 px (4:5), dans la limite de 5 Mo. Pour les vidéos, utilise un MP4 (H.264 + AAC) ou un WebM de 40 Mo maximum. Le format 1 920 × 1 080 px (16:9) est recommandé pour les démonstrations restaurant. Les formats verticaux et carrés restent visibles en entier. Le champ Image sert d’affiche facultative.",
        }),
        ("Action client", {
            "fields": ("cta_label", "cta_label_en", "cta_url"),
            "description": "Dans l’en-tête, renseigne un lien pour afficher un bouton. Les autres emplacements peuvent utiliser le WhatsApp du business ou E-Shelle IA par défaut.",
        }),
        ("Publication", {
            "fields": ("is_active", "show_in_home_header", "show_in_restaurant_demos", "show_in_video_ads", "order", "starts_at", "ends_at", "impressions_count", "clicks_count", "ctr_display", "created_at", "updated_at"),
            "description": "Pour le portfolio Vidéo publicitaire, privilégie les exports Higgsfield MP4 en 1 080 × 1 920 px. L’ordre le plus bas s’affiche en tête de page.",
        }),
        ("Vidéo principale d’une page", {
            "fields": ("featured_page", "demo_button_label", "demo_button_label_en", "demo_button_url", "demo_results"),
            "description": "Choisis la page et active la publication. Privilégie un MP4 horizontal de 1 920 × 1 080 px (16:9). Pour remplacer la vidéo d’une page, modifie la fiche déjà associée.",
        }),
    )

    def get_queryset(self, request):
        interactions = "demo_interactions"
        kind = PageDemoInteraction.Kind
        action = PageDemoInteraction.Action
        completed = Q(demo_interactions__completed_at__isnull=False)
        return super().get_queryset(request).annotate(
            demo_plays=Count(interactions, filter=Q(demo_interactions__kind=kind.PLAY)),
            demo_clicks=Count(interactions, filter=Q(demo_interactions__kind=kind.CLICK)),
            demo_profiles=Count(interactions, filter=completed & Q(demo_interactions__action=action.ONBOARDING)),
            demo_briefs=Count(interactions, filter=completed & Q(demo_interactions__action=action.VIDEO_BRIEF)),
            demo_messages=Count(interactions, filter=Q(demo_interactions__received_at__isnull=False)),
        )

    @admin.display(description="Résultats de la démo", ordering="demo_clicks")
    def demo_results(self, obj):
        if obj is None or not obj.pk:
            return "—"
        return format_html(
            "<strong>{} lectures · {} clics</strong><br>{} fiches créées · {} briefs préparés · {} messages reçus",
            obj.demo_plays, obj.demo_clicks, obj.demo_profiles, obj.demo_briefs, obj.demo_messages,
        )

    @admin.display(description="Aperçu")
    def preview(self, obj):
        if obj.media_type == HomeAdSlide.MediaType.VIDEO and obj.header_video_url:
            return format_html('<span style="font-weight:700;color:#16a34a">Video</span>')
        if not obj.image:
            return "-"
        return format_html('<img src="{}" style="width:74px;height:48px;object-fit:cover;border-radius:8px" />', obj.image.url)

    @admin.display(description="CTR")
    def ctr_display(self, obj):
        if not obj.impressions_count:
            return "0%"
        return f"{(obj.clicks_count / obj.impressions_count) * 100:.1f}%"


@admin.register(BoostCampaign)
class BoostCampaignAdmin(admin.ModelAdmin):
    list_display = ("business", "starts_at", "ends_at", "amount_xaf", "source", "is_paid")
    list_filter = ("is_paid", "source")
    search_fields = ("business__name",)


@admin.register(PremiumSectorCampaign)
class PremiumSectorCampaignAdmin(admin.ModelAdmin):
    list_display = ("name", "module", "city", "status", "target_businesses", "budget_xaf", "starts_at", "ends_at", "is_live")
    list_filter = ("status", "module", "city")
    search_fields = ("name", "goal", "pitch", "city")
    list_editable = ("status",)
    readonly_fields = ("created_at", "updated_at", "is_live")
    fieldsets = (
        ("Campagne", {"fields": ("name", "module", "city", "status", "goal", "pitch")}),
        ("Objectifs", {"fields": ("target_businesses", "budget_xaf")}),
        ("Calendrier", {"fields": ("starts_at", "ends_at", "is_live", "created_at", "updated_at")}),
    )


@admin.register(AICreditLedger)
class AICreditLedgerAdmin(admin.ModelAdmin):
    list_display = ("business", "movement", "quantity", "reason", "created_at")
    list_filter = ("movement",)
    search_fields = ("business__name", "reason")


@admin.register(BusinessLeadEvent)
class BusinessLeadEventAdmin(admin.ModelAdmin):
    list_display = ("business", "event_type", "source", "created_at", "target_url")
    list_filter = ("event_type", "source", "created_at")
    search_fields = ("business__name", "target_url")
    readonly_fields = ("public_id", "created_at")


class PaymentRequestAdminForm(forms.ModelForm):
    class Meta:
        model = PaymentRequest
        fields = "__all__"

    def clean(self):
        values = super().clean()
        if self.instance.pk:
            return values
        business = values.get("business")
        owner = values.get("requested_by")
        if business and owner and business.owner_id != owner.pk:
            self.add_error("requested_by", "Sélectionne le propriétaire de cette fiche.")
        if values.get("amount_xaf") == 0:
            self.add_error("amount_xaf", "Renseigne le montant effectivement encaissé.")
        return values


@admin.register(PaymentRequest)
class PaymentRequestAdmin(admin.ModelAdmin):
    form = PaymentRequestAdminForm
    list_display = ("business", "plan", "requested_by", "method", "amount_xaf", "status", "phone", "whatsapp_contact", "created_at", "confirmed_at")
    list_filter = ("status", "method", "plan")
    search_fields = ("business__name", "requested_by__username", "requested_by__email", "phone", "note", "payment_reference")
    autocomplete_fields = ("business", "plan", "requested_by")
    readonly_fields = ("status", "created_at", "confirmed_at")
    actions = ("confirm_requests", "cancel_requests")

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        if obj is not None:
            fields.extend(("business", "plan", "requested_by", "amount_xaf"))
            if obj.status != PaymentRequest.Status.PENDING:
                fields.extend(("method", "payment_reference"))
        return tuple(fields)

    @admin.display(description="WhatsApp")
    def whatsapp_contact(self, obj):
        number = normalize_phone(obj.phone or obj.business.whatsapp or obj.business.phone).lstrip("+")
        if not number:
            return "-"
        if obj.status == PaymentRequest.Status.CONFIRMED:
            text = (
                f"Bonjour, votre paiement E-Shelle #{obj.pk} est confirmé. "
                f"La formule {obj.plan.name} de {obj.business.name} est activée pour "
                f"{obj.plan.duration_days} jours. Connectez-vous à votre compte E-Shelle "
                "pour accéder à votre espace Business. Aucun code à saisir."
            )
        elif obj.status == PaymentRequest.Status.CANCELED:
            text = f"Bonjour, la demande E-Shelle #{obj.pk} pour {obj.business.name} a été annulée. Contactez-nous si besoin."
        else:
            text = (
                f"Bonjour, votre demande E-Shelle #{obj.pk} pour {obj.business.name} "
                f"({obj.plan.name}, {obj.amount_xaf} FCFA) est enregistrée. "
                "Après réception du paiement, nous confirmerons directement votre abonnement."
            )
        return format_html('<a href="https://wa.me/{}?text={}" target="_blank">Contacter</a>', number, urllib.parse.quote(text))

    @admin.action(description="Confirmer le paiement vérifié et activer l'abonnement")
    def confirm_requests(self, request, queryset):
        count = 0
        errors = 0
        pending = queryset.filter(status=PaymentRequest.Status.PENDING).select_related(
            "business", "plan", "requested_by"
        )
        for payment_request in pending:
            try:
                if payment_request.confirm() is not None:
                    count += 1
            except ValueError as exc:
                errors += 1
                self.message_user(request, f"Demande #{payment_request.pk} · {exc}", level="ERROR")
        if errors:
            self.message_user(request, f"{count} abonnement(s) activé(s) ; {errors} demande(s) invalide(s) ignorée(s).", level="ERROR")
        else:
            self.message_user(request, f"{count} demande(s) confirmée(s) et activée(s).")

    @admin.action(description="Annuler les demandes")
    def cancel_requests(self, request, queryset):
        count = queryset.exclude(status=PaymentRequest.Status.CONFIRMED).update(status=PaymentRequest.Status.CANCELED)
        self.message_user(request, f"{count} demande(s) annulee(s).")


@admin.register(BusinessActivationCode)
class BusinessActivationCodeAdmin(admin.ModelAdmin):
    """
    Cree un code apres avoir reçu le paiement d'un client par WhatsApp : choisis
    sa fiche (business), le plan paye, et le montant/moyen de paiement. Le code
    est genere automatiquement — transmets-le ensuite au client sur WhatsApp.
    Pour une offre WhatsApp officiel, coche le champ de validation dédié après
    avoir confirmé le paiement afin que le code débloque aussi Meta Embedded Signup.
    """
    list_display = (
        "code", "business", "plan", "amount_paid_xaf", "payment_method",
        "unlocks_whatsapp_onboarding", "is_used", "used_at", "expires_at",
        "whatsapp_send", "created_at",
    )
    list_filter = ("unlocks_whatsapp_onboarding", "is_used", "payment_method", "plan")
    search_fields = ("code", "business__name")
    autocomplete_fields = ("business", "plan")
    readonly_fields = ("code", "is_used", "used_at", "used_by", "created_by", "created_at")
    fields = (
        "business", "plan", "amount_paid_xaf", "payment_method",
        "unlocks_whatsapp_onboarding", "payment_reference", "notes",
        "expires_at", "code", "is_used", "used_at", "used_by", "created_by", "created_at",
    )

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if obj and obj.is_used:
            return (*fields, "business", "plan", "amount_paid_xaf", "payment_method", "unlocks_whatsapp_onboarding", "payment_reference", "expires_at")
        return fields

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)

    @admin.display(description="Envoyer sur WhatsApp")
    def whatsapp_send(self, obj):
        number = normalize_phone(obj.business.whatsapp or obj.business.phone).lstrip("+")
        if not number or obj.is_used or obj.is_expired:
            return "-"
        text = (
            f"Bonjour {obj.business.name}, votre paiement E-Shelle a bien ete recu. "
            f"Voici votre code d'activation du plan {obj.plan.name} : {obj.code}. "
            "Entrez-le dans votre tableau de bord E-Shelle (section \"Activer avec un code\") pour activer votre fiche."
        )
        return format_html('<a href="https://wa.me/{}?text={}" target="_blank">Envoyer</a>', number, urllib.parse.quote(text))


@admin.register(BusinessKeyAccount)
class BusinessKeyAccountAdmin(admin.ModelAdmin):
    list_display = ("user", "tier", "activated_at", "expires_at", "created_at")
    list_filter = ("tier",)
    search_fields = ("user__username", "user__email")
    readonly_fields = ("created_at", "updated_at")


@admin.register(BusinessKeyPaymentRequest)
class BusinessKeyPaymentRequestAdmin(admin.ModelAdmin):
    list_display = ("user", "tier", "amount_xaf", "momo_number", "status", "created_at", "confirmed_at")
    list_filter = ("tier", "status", "created_at")
    search_fields = ("user__username", "user__email", "momo_number", "note")
    readonly_fields = ("created_at", "confirmed_at")
    actions = ("confirm_business_key", "cancel_business_key")

    @admin.action(description="Confirmer et activer la Business Key")
    def confirm_business_key(self, request, queryset):
        count = 0
        for payment_request in queryset.select_related("user"):
            if payment_request.status != BusinessKeyPaymentRequest.Status.CONFIRMED:
                payment_request.confirm()
                count += 1
        self.message_user(request, f"{count} Business Key activee(s).")

    @admin.action(description="Annuler les demandes Business Key")
    def cancel_business_key(self, request, queryset):
        count = queryset.exclude(status=BusinessKeyPaymentRequest.Status.CONFIRMED).update(status=BusinessKeyPaymentRequest.Status.CANCELED)
        self.message_user(request, f"{count} demande(s) annulee(s).")


@admin.register(PartnerCRMLead)
class PartnerCRMLeadAdmin(admin.ModelAdmin):
    list_display = ("business_name", "partner", "sector", "status", "city", "preferred_phone", "potential_xaf", "next_follow_up_at", "updated_at")
    list_filter = ("status", "sector", "city", "created_at")
    search_fields = ("business_name", "contact_name", "phone", "whatsapp", "partner__username", "city", "district")
    list_editable = ("status",)
    readonly_fields = ("created_at", "updated_at")


@admin.register(ClientAIKit)
class ClientAIKitAdmin(admin.ModelAdmin):
    list_display = ("business", "status", "generated_at", "updated_at", "created_by")
    list_filter = ("status", "business__module", "business__plan", "generated_at")
    search_fields = ("business__name", "business__city", "chatbot_prompt", "notes")
    autocomplete_fields = ("business", "created_by")
    readonly_fields = ("generated_at", "created_at", "updated_at")
    fieldsets = (
        ("Client", {"fields": ("business", "status", "created_by", "notes")}),
        ("Brief et agents", {"fields": ("client_brief", "recommended_agents")}),
        ("Livrables", {
            "fields": (
                "chatbot_prompt",
                "website_plan",
                "content_pack",
                "whatsapp_scripts",
                "seo_plan",
                "video_plan",
                "automation_plan",
                "qa_checklist",
                "content_en",
            )
        }),
        ("Dates", {"fields": ("generated_at", "created_at", "updated_at"), "classes": ("collapse",)}),
    )


@admin.register(AppCommission)
class AppCommissionAdmin(admin.ModelAdmin):
    list_display = ("label", "app_name", "commission_rate", "commission_fixe", "is_recurring", "is_active", "priority")
    list_editable = ("commission_rate", "commission_fixe", "is_active", "priority")
    search_fields = ("label", "app_name", "description", "script_vente")
    list_filter = ("is_active", "is_recurring")
    ordering = ("priority", "app_name")


@admin.register(PartnerLevel)
class PartnerLevelAdmin(admin.ModelAdmin):
    list_display = ("label", "level", "prix_fcfa", "is_active")
    list_filter = ("is_active", "level")
    search_fields = ("label", "description", "bonus_description")
    filter_horizontal = ("apps_accessibles",)


class UnmetSearchResponseInline(admin.TabularInline):
    model = UnmetSearchResponse
    extra = 0
    fields = ("business", "responded_by", "status", "note", "created_at")
    readonly_fields = ("created_at",)
    autocomplete_fields = ("business", "responded_by")


@admin.register(UnmetSearchRequest)
class UnmetSearchRequestAdmin(admin.ModelAdmin):
    inlines = (UnmetSearchResponseInline,)
    list_display = ("query", "module", "city", "district", "preferred_contact", "status", "ai_priority", "lead_score", "assigned_partner", "notified_count", "created_at")
    list_filter = ("status", "module", "ai_priority", "assigned_partner", "city", "consent_share_contact", "consent_promotions", "created_at")
    search_fields = ("query", "customer_name", "whatsapp", "email", "city", "district", "notes", "assigned_partner__username")
    list_editable = ("status",)
    readonly_fields = ("created_at", "updated_at")
    autocomplete_fields = ("assigned_partner",)


@admin.register(UnmetSearchResponse)
class UnmetSearchResponseAdmin(admin.ModelAdmin):
    list_display = ("request", "business", "responded_by", "status", "created_at")
    list_filter = ("status", "created_at", "business__module")
    search_fields = ("request__query", "business__name", "responded_by__username", "note")
    autocomplete_fields = ("request", "business", "responded_by")


@admin.register(PresentationSlide)
class PresentationSlideAdmin(admin.ModelAdmin):
    list_display = ("preview", "title", "badge", "mockup_type", "order", "is_active", "created_at")
    list_filter = ("is_active", "mockup_type", "badge")
    search_fields = ("title", "subtitle", "badge", "tech_stack")
    list_editable = ("order", "is_active")
    readonly_fields = ("preview", "created_at", "updated_at")

    @admin.display(description="Aperçu")
    def preview(self, obj):
        if not obj.image:
            return "-"
        try:
            return format_html('<img src="{}" style="width:74px;height:48px;object-fit:cover;border-radius:8px" />', obj.image.url)
        except Exception:
            return "-"


@admin.register(AppPromotionSlide)
class AppPromotionSlideAdmin(admin.ModelAdmin):
    list_display = ("preview", "title", "cta_label", "cta_url", "order", "is_active", "created_at")
    list_filter = ("is_active", "created_at")
    search_fields = ("title", "cta_label", "cta_url")
    list_editable = ("order", "is_active")
    readonly_fields = ("preview", "created_at")

    @admin.display(description="Aperçu")
    def preview(self, obj):
        if not obj.image:
            return "-"
        try:
            return format_html('<img src="{}" style="width:100px;height:33px;object-fit:cover;border-radius:4px" />', obj.image.url)
        except Exception:
            return "-"


@admin.register(PartnerLogo)
class PartnerLogoAdmin(admin.ModelAdmin):
    list_display = ("preview", "name", "website_url", "order", "is_active", "created_at")
    list_filter = ("is_active", "created_at")
    search_fields = ("name", "website_url")
    list_editable = ("order", "is_active")
    readonly_fields = ("preview", "created_at")

    @admin.display(description="Aperçu")
    def preview(self, obj):
        if not obj.logo:
            return "-"
        try:
            return format_html('<img src="{}" style="height:32px;width:auto;object-fit:contain;border-radius:4px" />', obj.logo.url)
        except Exception:
            return "-"


@admin.register(FacebookShareLog)
class FacebookShareLogAdmin(admin.ModelAdmin):
    list_display = ("id", "business", "status", "post_id", "shared_at")
    list_filter = ("status", "shared_at")
    search_fields = ("business__name", "post_id", "message")
    readonly_fields = ("business", "post_id", "shared_at", "status", "message")
