from django.contrib import admin

from .models import CreatorCommissionAdjustment, CreatorMembership


@admin.register(CreatorMembership)
class CreatorMembershipAdmin(admin.ModelAdmin):
    list_display = ("user", "status", "monthly_quota", "partner_kit_enabled")
    list_filter = ("status", "partner_kit_enabled")
    search_fields = ("user__username",)
    autocomplete_fields = ("user",)
    readonly_fields = ("partner_kit_enabled",)


@admin.register(CreatorCommissionAdjustment)
class CreatorCommissionAdjustmentAdmin(admin.ModelAdmin):
    list_display = ("commission_id", "kind", "reversed_base", "commission_delta", "recorded_by", "created_at")
    list_filter = ("kind",)
    fields = readonly_fields = (
        "commission_id", "reference", "kind", "reversed_base", "commission_delta", "recorded_by", "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
