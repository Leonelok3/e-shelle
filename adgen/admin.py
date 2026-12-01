"""
AdGen — Administration Django
"""
from django.contrib import admin
from .models import AdCampaign, AdContent, AdModule, AdUsageStat, SoraCreditWallet
from .models import FilmAccess, FilmAvatar, StudioUsage
from audio_studio.models import VoiceOverJob


@admin.register(FilmAccess)
class FilmAccessAdmin(admin.ModelAdmin):
    list_display = ("user", "enabled", "video_seconds", "voice_characters", "script_requests")
    search_fields = ("user__username", "user__email")
    autocomplete_fields = ("user",)


@admin.register(FilmAvatar)
class FilmAvatarAdmin(admin.ModelAdmin):
    list_display = ("name", "published", "consent_confirmed", "voice")
    list_filter = ("published",)
    search_fields = ("name",)
    def formfield_for_dbfield(self, db_field, request, **kwargs):
        if db_field.name == "voice":
            from django.forms import ChoiceField
            return ChoiceField(choices=VoiceOverJob.OpenAIVoice.choices, label="Voix standard")
        return super().formfield_for_dbfield(db_field, request, **kwargs)


@admin.register(StudioUsage)
class StudioUsageAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "resource", "amount", "status", "created_at")
    list_filter = ("resource", "status", "created_at")
    search_fields = ("user__username", "request_key")
    readonly_fields = ("user", "campaign", "resource", "amount", "request_key", "payload", "created_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class AdContentInline(admin.StackedInline):
    model  = AdContent
    extra  = 0
    fields = ("titles", "description_generated", "benefits",
              "facebook_post", "instagram_post", "whatsapp_message",
              "tiktok_script", "chatbot_reply", "tokens_used", "generated_at")
    readonly_fields = ("generated_at", "tokens_used")


@admin.register(AdCampaign)
class AdCampaignAdmin(admin.ModelAdmin):
    list_display   = ("nom_produit", "user", "pays", "ville", "has_photo", "status", "modules_selected", "created_at")
    list_filter    = ("status", "pays", "ville", "created_at")
    search_fields  = ("nom_produit", "ville", "user__username", "user__email")
    readonly_fields = ("created_at", "updated_at")
    inlines        = [AdContentInline]

    fieldsets = (
        ("Produit", {
            "fields": (
                "user",
                "nom_produit",
                "description",
                "photo_produit",
                "photo_produit_2",
                "photo_produit_3",
                "prix",
                "ancien_prix",
                "cible",
                "pays",
                "ville",
            )
        }),
        ("Configuration", {"fields": ("modules_selected", "status")}),
        ("Méta", {"fields": ("created_at", "updated_at"), "classes": ("collapse",)}),
    )

    @admin.display(description="Photo", boolean=True)
    def has_photo(self, obj):
        return bool(obj.photo_produit)


@admin.register(AdModule)
class AdModuleAdmin(admin.ModelAdmin):
    list_display       = ("order", "icon", "name", "slug", "is_active", "is_premium")
    list_display_links = ("name",)
    list_editable      = ("is_active", "is_premium", "order")
    list_filter   = ("is_active", "is_premium")
    prepopulated_fields = {"slug": ("name",)}
    ordering = ["order"]


@admin.register(AdContent)
class AdContentAdmin(admin.ModelAdmin):
    list_display  = ("campaign", "tokens_used", "generated_at")
    readonly_fields = ("generated_at", "tokens_used", "raw_json")
    search_fields = ("campaign__nom_produit",)


@admin.register(AdUsageStat)
class AdUsageStatAdmin(admin.ModelAdmin):
    list_display  = ("user", "campaigns_count", "tokens_total", "last_generation")
    readonly_fields = ("last_generation",)
    search_fields = ("user__username", "user__email")


@admin.register(SoraCreditWallet)
class SoraCreditWalletAdmin(admin.ModelAdmin):
    list_display = ("user", "credits_4s", "credits_8s", "credits_12s", "used_4s", "used_8s", "used_12s", "updated_at")
    search_fields = ("user__username", "user__email")
    readonly_fields = ("updated_at",)
