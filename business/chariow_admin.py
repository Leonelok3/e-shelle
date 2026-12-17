from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError
from django.db.models import Count, Q, Sum
from django.utils import timezone
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils.html import format_html

from .chariow import issue, reconcile
from .models import ChariowLicense, ProviderPlan


class BatchForm(forms.Form):
    plan = forms.ModelChoiceField(queryset=ProviderPlan.for_sale().filter(duration_days__gt=0), label="Formule")
    quantity = forms.IntegerField(min_value=1, max_value=500, initial=10, label="Nombre de clés")
    confirm = forms.BooleanField(label="Je conserverai le fichier en lieu sûr. Chaque clé donne accès à une fiche.")


class SaleForm(forms.Form):
    reference = forms.CharField(max_length=100, label="Référence unique de la vente Chariow")
    amount = forms.IntegerField(min_value=1, label="Prix brut vérifié en FCFA")
    confirm = forms.BooleanField(label="J’ai vérifié le paiement, la clé et le montant dans Chariow. Enregistrer la vente et les commissions applicables.")


@admin.register(ChariowLicense)
class LicenseAdmin(admin.ModelAdmin):
    change_list_template = "admin/business/chariow_list.html"
    list_display = ("suffix", "plan", "days", "price", "batch", "business", "redeemed_at", "valid_until", "status")
    list_filter = ("plan", "revoked", "redeemed_at", "checked_at")
    search_fields = ("suffix", "batch", "sale_reference", "business__name")
    list_select_related = ("plan", "business")
    actions = ["revoke"]

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields if f.name != "fingerprint"]

    exclude = ("fingerprint",)

    @admin.display(description="Suivi")
    def status(self, row):
        if row.revoked:
            return "Désactivée"
        if row.checked_at:
            return "Vente vérifiée" if row.checked_by_id else "Vente vérifiée par API"
        if row.redeemed_at:
            return format_html('<a href="{}">Vérifier la vente</a>', reverse("admin:chariow_check", args=[row.pk]))
        return "Non activée"

    @admin.action(description="Désactiver les clés sélectionnées encore inutilisées")
    def revoke(self, request, queryset):
        if not request.user.is_superuser:
            raise PermissionDenied
        count = queryset.filter(redeemed_at=None, revoked=False).update(revoked=True)
        self.message_user(request, f"{count} clé(s) désactivée(s). Retire-les aussi du stock Chariow.")

    def changelist_view(self, request, extra_context=None):
        if not request.user.is_superuser:
            raise PermissionDenied
        totals = ChariowLicense.objects.aggregate(
            unused=Count("pk", filter=Q(redeemed_at=None, revoked=False)),
            pending=Count("pk", filter=Q(redeemed_at__isnull=False, checked_at=None)),
            checked=Sum("price", filter=Q(checked_at__date__gte=timezone.localdate().replace(day=1))),
        )
        return super().changelist_view(request, {**(extra_context or {}), "license_totals": totals})

    def get_urls(self):
        return [
            path("generer/", self.admin_site.admin_view(self.manage), name="chariow_generate"),
            path("<int:pk>/vente/", self.admin_site.admin_view(self.manage), name="chariow_check"),
        ] + super().get_urls()

    def manage(self, request, pk=None):
        if not request.user.is_superuser:
            raise PermissionDenied
        row = get_object_or_404(ChariowLicense, pk=pk) if pk is not None else None
        form = (SaleForm if row else BatchForm)(request.POST if request.method == "POST" else None)
        if request.method == "POST" and form.is_valid():
            data = form.cleaned_data
            if row:
                try:
                    reconcile(request.user, pk, data["reference"], data["amount"])
                except (ValueError, IntegrityError):
                    form.add_error(None, "Référence déjà utilisée, montant incorrect ou activation indisponible.")
                else:
                    messages.success(request, "Vente enregistrée sans prolonger une seconde fois l’abonnement.")
                    return redirect("admin:business_chariowlicense_changelist")
            else:
                plan = data["plan"]
                batch, keys = issue(request.user, plan.pk, data["quantity"])
                response = HttpResponse("\n".join(keys) + "\n", content_type="text/plain; charset=utf-8")
                response["Content-Disposition"] = f'attachment; filename="eshelle-{plan.pk}-{plan.duration_days}j-{batch}.txt"'
                response["Cache-Control"] = "private, no-store"
                return response
        return render(request, "admin/business/chariow_form.html", {
            **self.admin_site.each_context(request), "form": form, "row": row,
            "title": "Vérifier la vente Chariow" if row else "Générer un stock de clés Chariow",
        })
