"""Offer drafts prepared by an explicitly authorised partner and reviewed by the owner."""

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Exists, F, OuterRef
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import get_language, gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from billing.models import Referral

from .models import BusinessCatalogItem, BusinessProfile, PartnerCatalogueDelegation, PartnerOfferDraft


OFFER_FIELDS = ("item_type", "title", "title_en", "description", "description_en", "price_label", "price_label_en")


def _message(fr, en):
    return en if get_language() == "en" else fr


def _active_referrals():
    return Referral.objects.filter(affiliate__is_enabled=True, affiliate__user__is_active=True)


def partner_delegations(user):
    referrals = _active_referrals().filter(referred_user_id=OuterRef("owner_id"), affiliate__user=user)
    return PartnerCatalogueDelegation.objects.filter(
        partner=user, owner_id=F("business__owner_id"), revoked_at__isnull=True,
    ).filter(Exists(referrals))


class PartnerOfferForm(forms.ModelForm):
    class Meta:
        model = PartnerOfferDraft
        fields = OFFER_FIELDS
        labels = {
            "item_type": _("Type d’offre"), "title": _("Nom"), "title_en": _("Nom en anglais"),
            "description": _("Description"), "description_en": _("Description en anglais"),
            "price_label": _("Prix affiché"), "price_label_en": _("Prix affiché en anglais"),
        }
        widgets = {"description": forms.Textarea(attrs={"rows": 3}), "description_en": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if get_language() == "en":
            self.fields["item_type"].choices = (
                ("product", "Product"), ("service", "Service"), ("menu", "Menu item"),
                ("delivery", "Delivery"), ("offer", "Offer"),
            )
            for field, label in zip(OFFER_FIELDS, (
                "Offer type", "Name", "English name", "Description", "English description", "Displayed price", "English price",
            )):
                self.fields[field].label = label


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def owner_catalogue(request, business_id):
    business = get_object_or_404(BusinessProfile, pk=business_id, owner=request.user)
    if request.method == "POST":
        action = request.POST.get("action")
        if action not in {"grant", "revoke"}:
            return HttpResponseBadRequest()
        with transaction.atomic():
            business = get_object_or_404(BusinessProfile.objects.select_for_update(), pk=business_id, owner=request.user)
            grants = business.catalogue_delegations.filter(revoked_at__isnull=True)
            if action == "revoke":
                grants.update(revoked_at=timezone.now())
                messages.success(request, _message("Accès au catalogue retiré.", "Catalogue access revoked."))
            else:
                referral = _active_referrals().filter(referred_user=request.user).select_related("affiliate").first()
                if not referral:
                    messages.error(request, _message("Aucun partenaire actif associé à ton compte.", "Your account has no active partner."))
                else:
                    partner_id = referral.affiliate.user_id
                    grants.exclude(owner=request.user, partner_id=partner_id).update(revoked_at=timezone.now())
                    grants.get_or_create(business=business, owner=request.user, partner_id=partner_id)
                    messages.success(request, _message("Ton partenaire peut préparer des offres pour cette fiche.", "Your partner can draft offers for this listing."))
        return redirect("business:partner_catalogue_owner", business_id=business_id)

    referral = _active_referrals().filter(referred_user=request.user).select_related("affiliate__user").first()
    active_grant = business.catalogue_delegations.filter(owner=request.user, revoked_at__isnull=True).select_related("partner").first()
    drafts = PartnerOfferDraft.objects.filter(delegation__business=business, delegation__owner=request.user)
    return render(request, "business/partner_catalogue.html", {
        "business": business, "owner_mode": True, "referral": referral, "active_grant": active_grant,
        "page": Paginator(drafts, 20).get_page(request.GET.get("page")),
    })


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def partner_catalogue(request, business_id, draft_id=None):
    if request.method == "POST":
        with transaction.atomic():
            get_object_or_404(BusinessProfile.objects.select_for_update(), pk=business_id)
            grant = get_object_or_404(partner_delegations(request.user), business_id=business_id)
            draft = _pending_draft(grant, draft_id)
            form = PartnerOfferForm(request.POST, instance=draft)
            if form.is_valid():
                form.instance.delegation = grant
                form.save()
                messages.success(request, _message("Brouillon enregistré pour validation.", "Draft saved for approval."))
                return redirect("business:partner_catalogue_drafts", business_id=business_id)
    else:
        grant = get_object_or_404(partner_delegations(request.user), business_id=business_id)
        draft = _pending_draft(grant, draft_id)
        default_type = {
            BusinessProfile.Module.RESTO: BusinessCatalogItem.ItemType.MENU,
            BusinessProfile.Module.SERVICES: BusinessCatalogItem.ItemType.SERVICE,
            BusinessProfile.Module.EDU: BusinessCatalogItem.ItemType.SERVICE,
        }.get(grant.business.module, BusinessCatalogItem.ItemType.PRODUCT)
        form = PartnerOfferForm(instance=draft, initial={"item_type": default_type} if draft is None else None)
    return render(request, "business/partner_catalogue.html", {
        "business": grant.business, "form": form, "editing": draft_id is not None,
        "page": Paginator(grant.drafts.all(), 20).get_page(request.GET.get("page")),
    })


def _pending_draft(grant, draft_id):
    if draft_id is None:
        return None
    return get_object_or_404(grant.drafts, pk=draft_id, status=PartnerOfferDraft.Status.PENDING)


@login_required
@require_POST
@transaction.atomic
def review_draft(request, business_id, draft_id):
    business = get_object_or_404(BusinessProfile.objects.select_for_update(), pk=business_id, owner=request.user)
    draft = get_object_or_404(PartnerOfferDraft, pk=draft_id, delegation__business=business, delegation__owner=request.user)
    action = request.POST.get("action")
    if action not in {"publish", "reject"}:
        return HttpResponseBadRequest()
    if draft.status == PartnerOfferDraft.Status.PENDING:
        if request.POST.get("version") != draft.updated_at.isoformat():
            messages.error(request, _message("Le brouillon a changé. Relis-le avant de le valider.", "The draft has changed. Review it again before approving."))
        elif action == "reject":
            draft.status = PartnerOfferDraft.Status.REJECTED
            draft.save(update_fields=["status", "updated_at"])
            messages.success(request, _message("Brouillon écarté.", "Draft rejected."))
        else:
            business.check_expiry()
            limit = business.catalog_item_limit
            if limit is not None and business.catalog_items.count() >= limit:
                messages.error(request, _message("La limite du catalogue est atteinte.", "The catalogue limit has been reached."))
            else:
                draft.published_item = business.catalog_items.create(**{
                    field: getattr(draft, field) for field in OFFER_FIELDS
                })
                draft.status = PartnerOfferDraft.Status.PUBLISHED
                draft.save(update_fields=["published_item", "status", "updated_at"])
                messages.success(request, _message("Offre publiée dans ton catalogue.", "Offer published in your catalogue."))
    return redirect("business:partner_catalogue_owner", business_id=business_id)
