from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .catalog_import import CatalogImportError
from .models import BusinessProfile
from .restaurant_menu import (
    LOGPOM_MENU_URL, MAX_MENU_ROWS, MAX_PHOTO_BYTES, MAX_PRICE,
    preview_menu_photo, preview_menu_url, save_menu_rows,
)


PREVIEW_SALT = "business.restaurant_menu_preview"


class MenuSourceForm(forms.Form):
    url = forms.CharField(
        label="Lien du menu", max_length=500, required=False,
        widget=forms.URLInput(attrs={"placeholder": LOGPOM_MENU_URL}),
    )
    photo = forms.FileField(
        label="Photo de la carte", required=False,
        widget=forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
    )

    def clean(self):
        data = super().clean()
        if bool(data.get("url")) == bool(data.get("photo")):
            raise forms.ValidationError("Choisis une seule source, un lien ou une photo.")
        photo = data.get("photo")
        if photo and (photo.size > MAX_PHOTO_BYTES or photo.content_type not in {"image/jpeg", "image/png", "image/webp"}):
            self.add_error("photo", "Choisis une image JPG, PNG ou WebP de 10 Mo maximum.")
        return data


class MenuRowForm(forms.Form):
    include = forms.BooleanField(label="Importer cette offre", required=False)
    title = forms.CharField(label="Plat et portion", max_length=140, required=False)
    category = forms.CharField(label="Catégorie", max_length=120, required=False)
    description = forms.CharField(label="Description", max_length=1200, required=False)
    price = forms.IntegerField(label="Prix en FCFA", min_value=1, max_value=MAX_PRICE, required=False)
    on_request = forms.BooleanField(label="Prix sur demande", required=False)

    def clean(self):
        data = super().clean()
        if data.get("include"):
            for field in ("title", "category"):
                if not data.get(field) and field not in self.errors:
                    self.add_error(field, "Renseigne ce champ ou décoche cette offre.")
            if data.get("on_request") and data.get("price"):
                self.add_error("on_request", "Choisis un prix en FCFA ou un prix sur demande.")
            elif not data.get("on_request") and not data.get("price") and "price" not in self.errors:
                self.add_error("price", "Renseigne un prix ou coche « Prix sur demande ».")
        return data


MenuRows = forms.formset_factory(MenuRowForm, extra=0, max_num=MAX_MENU_ROWS, absolute_max=MAX_MENU_ROWS)


@login_required
def owner_menu_import(request, business_id):
    business = get_object_or_404(BusinessProfile, pk=business_id, owner=request.user, module=BusinessProfile.Module.RESTO)
    return menu_import(
        request, business, reverse("business:catalog_manage", args=[business.pk]),
        owner_id=request.user.pk,
    )


@never_cache
@require_http_methods(["GET", "POST"])
def menu_import(request, business, back_url, *, owner_id=None, admin_context=None):
    action = request.POST.get("action") if request.method == "POST" else None
    source = MenuSourceForm(request.POST, request.FILES) if action == "preview" else MenuSourceForm()
    preview_token = ""
    review = None
    error = ""
    visible = request.POST.get("visible") == "on"
    scope = [business.pk, request.user.pk]

    if action == "preview" and source.is_valid():
        try:
            url = source.cleaned_data.get("url")
            rows = preview_menu_url(url) if url else preview_menu_photo(source.cleaned_data["photo"])
        except CatalogImportError as exc:
            source.add_error(None, str(exc))
        else:
            review = MenuRows(initial=rows)
            preview_token = signing.dumps(
                {"scope": scope, "skus": [row["sku"] for row in rows]}, salt=PREVIEW_SALT, compress=True,
            )

    if action == "confirm":
        preview_token = request.POST.get("preview", "")
        try:
            preview = signing.loads(preview_token, salt=PREVIEW_SALT, max_age=1800)
            if preview["scope"] != scope:
                raise signing.BadSignature
        except signing.BadSignature:
            error = "L’aperçu n’est plus valide. Relance la lecture de la carte."
        else:
            skus = preview["skus"]
            review = MenuRows(request.POST, initial=[{}] * len(skus))
            if review.total_form_count() != len(skus) or review.initial_form_count() != len(skus):
                review = None
                error = "La liste a changé. Relance la lecture de la carte."
            elif review.is_valid():
                rows = [
                    {**row, "sku": sku} for sku, row in zip(skus, review.cleaned_data)
                    if row.get("include")
                ]
                if not rows:
                    error = "Sélectionne au moins une offre."
                else:
                    try:
                        created, updated = save_menu_rows(business, rows, owner_id=owner_id, visible=visible)
                    except CatalogImportError as exc:
                        error = str(exc)
                    except BusinessProfile.DoesNotExist as exc:
                        raise Http404 from exc
                    else:
                        messages.success(request, f"Import terminé. {created} offre(s) ajoutée(s), {updated} mise(s) à jour.")
                        return redirect(back_url)

    template = "admin/business/businessprofile/menu_import.html" if admin_context is not None else "business/menu_import.html"
    return render(request, template, {
        **(admin_context or {}),
        "business": business,
        "back_url": back_url,
        "source": source,
        "review": review,
        "preview_token": preview_token,
        "visible": visible,
        "error": error,
        "title": "Importer une carte",
    })
