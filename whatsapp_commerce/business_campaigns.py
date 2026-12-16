import csv
import io
import json
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Exists, F, OuterRef, Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import get_language
from django.views.decorators.http import require_GET, require_POST

from business.models import BusinessProfile
from business.locations import country_code
from business.services import get_audience_for_campaign
from whatsapp_agent.forms import TemplateSelectionForm
from whatsapp_agent.models import Campagne, MessageEnvoi
from whatsapp_agent.tasks import lancer_campagne_direct, lancer_campagne_task, recalculer_stats_campagne
from immobilier_cameroun.agency import is_estate_agency, public_agency_properties
from immobilier_cameroun.models import StatutVisite
from salonhub.bookings.models import Appointment

from .campaigns import business_campaign_template_catalog, validate_business_campaign_template
from .campaign_market import (
    COUNTRY_CODES, LANGUAGES, LANGUAGE_CODES, audience_for_market, country_choices, template_matches_language,
)
from .entitlements import whatsapp_entitlements
from .models import BusinessWhatsAppBooking, BusinessWhatsAppConnection, BusinessWhatsAppContact, WhatsAppOfferClick
from .onboarding import MetaOnboardingError
from .offer_tracking import campaign_offer_token, catalogue_offer_path
from .order_operations import orders_for_business, paid_orders
from .services import normalize_phone

MAX_CAMPAIGN_RECIPIENTS = 250
CAMPAIGNS_PER_PAGE = 12
MAX_IMPORT_BYTES = 2 * 1024 * 1024
MAX_IMPORT_ROWS = 5000


def _owned_business(request, business_id):
    return get_object_or_404(BusinessProfile, pk=business_id, owner=request.user)


def _active_connection(business):
    return BusinessWhatsAppConnection.objects.filter(
        business=business,
        status=BusinessWhatsAppConnection.Status.ACTIVE,
        phone_registered=True,
        webhook_subscribed=True,
    ).first()


def _editable_drafts(business):
    return Campagne.objects.filter(
        business=business, statut=Campagne.STATUT_BROUILLON, lance_le__isnull=True,
    )


def _get_campaign_draft(business, identifier):
    if not identifier.isascii() or not identifier.isdecimal() or len(identifier) > 19:
        raise Http404
    pk = int(identifier)
    if pk <= 0 or pk > 2**63 - 1:
        raise Http404
    return get_object_or_404(_editable_drafts(business), pk=pk)


def _campaign_editor_url(business, draft=None):
    url = reverse("whatsapp_commerce:business_campaigns", args=[business.pk])
    if draft:
        url += "?" + urlencode({"brouillon": draft.pk})
    return url + "#prepare-campaign"


def prepare_campaign(
    *, business, user, name, description, selection, eligible,
    recipient_limit=MAX_CAMPAIGN_RECIPIENTS, expected_count=None, draft=None,
):
    selected = selection["selected"]
    params = selection.get("meta_params") or []
    recipients = list(eligible.order_by("pk")[:recipient_limit])
    if not recipients or (expected_count is not None and len(recipients) != expected_count):
        return None

    campaign_values = {
        "nom": name,
        "description": description,
        "message_template": selected["body"],
        "consent_type": Campagne.CONSENT_MARKETING,
        "template_meta_name": selected["name"],
        "template_meta_language": selected["language"],
        "template_meta_params": params,
        "template_meta_preview": selected.get("preview") or selected["body"],
        "statut": Campagne.STATUT_VALIDEE,
    }
    with transaction.atomic():
        if draft is None:
            campaign = Campagne.objects.create(business=business, cree_par=user, **campaign_values)
        else:
            pending_draft = _editable_drafts(business).filter(pk=draft.pk).exclude(
                Exists(MessageEnvoi.objects.filter(campagne_id=OuterRef("pk"))),
            )
            if not pending_draft.update(**campaign_values):
                return None
            campaign = draft
        batch = []
        for contact in recipients:
            first_name = (contact.display_name.strip() or "Client").split()[0]
            preview = selected["body"]
            for index, value in enumerate(params, start=1):
                preview = preview.replace(
                    "{{" + str(index) + "}}",
                    value.replace("{{prenom}}", first_name),
                )
            batch.append(MessageEnvoi(
                campagne=campaign,
                business_contact=contact,
                destinataire_nom=contact.display_name or contact.phone,
                numero_whatsapp=contact.phone,
                message_final=preview,
            ))
        MessageEnvoi.objects.bulk_create(batch, batch_size=MAX_CAMPAIGN_RECIPIENTS)
        recalculer_stats_campagne(campaign)
    return campaign


def _campaign_context(business, connection, *, refresh=False):
    context = {
        "business": business,
        "connection": connection,
        "entitlements": whatsapp_entitlements(business),
        "whatsapp_enabled": bool(getattr(settings, "WHATSAPP_COMMERCE_ENABLED", False)),
        "templates": [],
        "template_error": "",
    }
    if connection and context["entitlements"]["can_use_crm"] and context["whatsapp_enabled"]:
        try:
            catalog = business_campaign_template_catalog(business, refresh=refresh)
            context["templates"] = [item for item in catalog if item["supported"]]
            context["unsupported"] = [item for item in catalog if not item["supported"] and item.get("category") == "MARKETING"]
        except MetaOnboardingError as exc:
            context["template_error"] = str(exc)
    return context


@login_required
@require_GET
def campaigns_home(request):
    businesses = BusinessProfile.objects.filter(owner=request.user).order_by("name")
    rows = []
    for business in businesses:
        rows.append(
            {
                "business": business,
                "entitlements": whatsapp_entitlements(business),
                "connection": _active_connection(business),
                "campaign_count": Campagne.objects.filter(business=business).count(),
                "eligible_contacts": get_audience_for_campaign(business).count(),
            }
        )
    return render(request, "whatsapp_commerce/business_campaigns.html", {"business_rows": rows})


@login_required
@require_GET
def business_campaigns(request, business_id):
    business = _owned_business(request, business_id)
    if request.GET.get("refresh_templates") == "1":
        context = _campaign_context(business, _active_connection(business), refresh=True)
        response = render(request, "whatsapp_commerce/campaign_templates.html", context)
        response["Cache-Control"] = "private, no-store"
        return response
    campaigns = Campagne.objects.filter(business=business).order_by("-cree_le", "-pk")
    stats = campaigns.aggregate(
        count=Count("pk"),
        sent=Sum("total_envoyes", default=0),
        delivered=Sum("total_livres", default=0),
    )
    search = request.GET.get("q", "").strip()[:200]
    status = request.GET.get("statut", "")
    if status in dict(Campagne.STATUTS):
        campaigns = campaigns.filter(statut=status)
    else:
        status = ""
    if search:
        campaigns = campaigns.filter(nom__icontains=search)

    draft_id = request.GET.get("brouillon")
    draft = _get_campaign_draft(business, draft_id) if draft_id else None
    contacts = BusinessWhatsAppContact.objects.filter(business=business)
    audience = get_audience_for_campaign(business)
    language = "en" if (get_language() or "").startswith("en") else "fr"
    return render(request, "whatsapp_commerce/business_campaigns.html", {
        **_campaign_context(business, _active_connection(business)),
        "campaign_page": Paginator(campaigns, CAMPAIGNS_PER_PAGE).get_page(request.GET.get("page")),
        "campaign_status": status,
        "campaign_status_choices": Campagne.STATUTS,
        "campaign_search": search,
        "campaign_stats": stats,
        "delivery_rate": round(100 * stats["delivered"] / stats["sent"], 1) if stats["sent"] else None,
        "draft": draft,
        "eligible_contacts": audience.count(),
        "total_contacts": contacts.count(),
        "campaign_contacts": (
            contacts.annotate(campaign_eligible=Exists(audience.filter(pk=OuterRef("pk"))))
            .filter(Q(last_inbound_at__isnull=False) | Q(campaign_eligible=True))
            .only("phone", "display_name", "last_inbound_at", "opted_out_at")
            .order_by(F("last_inbound_at").desc(nulls_last=True), "-pk")
        ),
        "campaign_limit": MAX_CAMPAIGN_RECIPIENTS,
        "campaign_countries": country_choices(language),
        "campaign_languages": LANGUAGES,
        "market_country": request.GET.get("market_country", ""),
        "market_language": request.GET.get("market_language", ""),
    })


def _import_contacts(business, user, uploaded_file, consent_source):
    if uploaded_file.size > MAX_IMPORT_BYTES:
        raise ValueError(_("Le fichier CSV ne peut pas dépasser 2 Mo."))
    try:
        content = uploaded_file.read().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(_("Le CSV doit être encodé en UTF-8.")) from exc

    reader = csv.DictReader(io.StringIO(content))
    headers = {
        (header or "").strip().casefold(): header
        for header in (reader.fieldnames or [])
    }
    phone_column = next(
        (headers[name] for name in ("phone", "numero", "numéro", "whatsapp", "telephone", "téléphone") if name in headers),
        None,
    )
    name_column = next(
        (headers[name] for name in ("name", "nom", "display_name") if name in headers),
        None,
    )
    country_column = headers.get("country") or headers.get("pays")
    language_column = headers.get("language") or headers.get("langue")
    if not phone_column:
        raise ValueError(_("Le CSV doit contenir une colonne phone (ou numéro/whatsapp)."))

    imported = skipped_invalid = skipped_opted_out = 0
    seen = set()
    now = timezone.now()
    with transaction.atomic():
        for row_number, row in enumerate(reader, start=2):
            if row_number > MAX_IMPORT_ROWS + 1:
                raise ValueError(f"Le fichier ne peut pas dépasser {MAX_IMPORT_ROWS} lignes.")
            raw_phone = (row.get(phone_column) or "").strip()
            market = country_code((row.get(country_column) or "").strip())
            language = (row.get(language_column) or "").strip().lower()
            if market and market not in COUNTRY_CODES:
                skipped_invalid += 1
                continue
            if market and market != "CM" and not raw_phone.startswith(("+", "00")):
                skipped_invalid += 1
                continue
            phone = normalize_phone(raw_phone)
            if not phone or phone in seen:
                skipped_invalid += 1
                continue
            seen.add(phone)
            contact = BusinessWhatsAppContact.objects.get_or_create(
                business=business,
                phone=phone,
            )[0]
            if contact.opted_out_at:
                skipped_opted_out += 1
                continue
            contact.display_name = (
                (row.get(name_column) or "").strip()[:180] if name_column else contact.display_name
            )
            contact.marketing_opt_in = True
            contact.consent_marketing = True
            contact.consent_source = consent_source
            contact.consented_at = now
            contact.consent_recorded_by = user
            custom_fields = dict(contact.custom_fields) if isinstance(contact.custom_fields, dict) else {}
            if market in COUNTRY_CODES:
                custom_fields["campaign_country"] = market
            if language in LANGUAGE_CODES:
                custom_fields["campaign_language"] = language
            contact.custom_fields = custom_fields
            contact.save(
                update_fields=[
                    "display_name",
                    "marketing_opt_in",
                    "consent_marketing",
                    "consent_source",
                    "consented_at",
                    "consent_recorded_by",
                    "custom_fields",
                ]
            )
            imported += 1
    return imported, skipped_invalid, skipped_opted_out


@login_required
@require_POST
def import_business_campaign_contacts(request, business_id):
    business = _owned_business(request, business_id)
    if not whatsapp_entitlements(business)["can_use_crm"]:
        messages.error(request, _("L’import de contacts nécessite un abonnement Pro, Business ou Premium actif."))
        return redirect("whatsapp_commerce:business_campaigns", business_id=business.pk)
    uploaded_file = request.FILES.get("contacts_file")
    consent_source = request.POST.get("consent_source", "").strip()
    if not uploaded_file or request.POST.get("consent_attestation") != "on" or not consent_source:
        messages.error(request, _("Ajoutez un CSV, indiquez la source du consentement et confirmez votre attestation."))
        return redirect("whatsapp_commerce:business_campaigns", business_id=business.pk)
    if len(consent_source) > 120:
        messages.error(request, _("La source du consentement est limitée à 120 caractères."))
        return redirect("whatsapp_commerce:business_campaigns", business_id=business.pk)
    try:
        imported, skipped_invalid, skipped_opted_out = _import_contacts(
            business, request.user, uploaded_file, consent_source
        )
    except (ValueError, csv.Error) as exc:
        messages.error(request, str(exc))
        return redirect("whatsapp_commerce:business_campaigns", business_id=business.pk)
    messages.success(
        request,
        f"{imported} contact(s) importé(s) avec consentement enregistré ; "
        f"{skipped_invalid} ligne(s) invalide(s)/dupliquée(s), "
        f"{skipped_opted_out} désinscrit(s) ignoré(s).",
    )
    return redirect("whatsapp_commerce:business_campaigns", business_id=business.pk)


@login_required
@require_POST
def create_business_campaign(request, business_id):
    business = _owned_business(request, business_id)
    if not whatsapp_entitlements(business)["can_use_crm"]:
        messages.error(request, _("Les campagnes nécessitent un abonnement Business ou Premium actif."))
        return redirect("whatsapp_commerce:business_campaigns", business_id=business.pk)

    draft_id = request.POST.get("draft_id")
    draft = _get_campaign_draft(business, draft_id) if draft_id else None
    editor_url = _campaign_editor_url(business, draft)
    name = request.POST.get("nom", "").strip()
    description = request.POST.get("description", "").strip()[:2000]
    if not name or len(name) > 200:
        messages.error(request, _("Le nom de la campagne est obligatoire (200 caractères maximum)."))
        return redirect(editor_url)
    if request.POST.get("intent") == "save_draft":
        if draft is None:
            Campagne.objects.create(business=business, cree_par=request.user, nom=name, description=description)
            messages.success(request, _("Brouillon enregistré. Retrouvez-le dans Mes campagnes."))
        elif _editable_drafts(business).filter(pk=draft.pk).update(nom=name, description=description):
            messages.success(request, _("Brouillon mis à jour."))
        else:
            messages.error(request, _("Ce brouillon a déjà été préparé."))
        return redirect("whatsapp_commerce:business_campaigns", business_id=business.pk)
    if not getattr(settings, "WHATSAPP_COMMERCE_ENABLED", False) or not _active_connection(business):
        messages.error(request, _("Reliez d’abord un compte WhatsApp Business actif pour préparer l’envoi."))
        return redirect(editor_url)

    if request.POST.get("consent_attestation") != "on":
        messages.error(request, _("Confirmez que les destinataires ont accepté de recevoir vos offres sur WhatsApp."))
        return redirect(editor_url)
    raw_ids = request.POST.getlist("contact_ids")
    if not raw_ids or len(raw_ids) > MAX_CAMPAIGN_RECIPIENTS:
        messages.error(request, _("Sélectionnez entre 1 et %(limit)s destinataires en bas de la page.") % {
            "limit": MAX_CAMPAIGN_RECIPIENTS,
        })
        return redirect(editor_url)
    if any(not value.isascii() or not value.isdecimal() or len(value) > 19 for value in raw_ids):
        messages.error(request, _("La sélection contient un identifiant de contact invalide."))
        return redirect(editor_url)
    recipient_ids = {int(value) for value in raw_ids}
    if any(pk <= 0 or pk > 2**63 - 1 for pk in recipient_ids):
        messages.error(request, _("La sélection contient un identifiant de contact invalide."))
        return redirect(editor_url)
    selection_data = request.POST.copy()
    if "template_value" in request.POST:
        selection_data["meta_params"] = json.dumps([value.strip() for value in request.POST.getlist("template_value")])
    selection = TemplateSelectionForm(selection_data, business=business)
    if not selection.is_valid() or not selection.cleaned_data.get("selected"):
        errors = " ".join(
            str(error)
            for field_errors in selection.errors.values()
            for error in field_errors
        )
        messages.error(request, errors or _("Sélectionnez un modèle MARKETING approuvé par Meta."))
        return redirect(editor_url)

    market = request.POST.get("market_country", "")
    language = request.POST.get("market_language", "")
    if market or language:
        if market not in COUNTRY_CODES or language not in LANGUAGE_CODES:
            messages.error(request, _("Sélectionnez un pays et une langue valides pour cibler un marché."))
            return redirect(editor_url)
        eligible = audience_for_market(business, market, language)
    else:
        eligible = get_audience_for_campaign(business)

    selected = selection.cleaned_data["selected"]
    if language and not template_matches_language(selected, language):
        messages.error(request, _("Choisissez un modèle Meta approuvé dans la langue du marché."))
        return redirect(editor_url)
    campaign = prepare_campaign(
        name=name,
        description=description,
        business=business,
        user=request.user,
        selection=selection.cleaned_data,
        eligible=eligible.filter(pk__in=recipient_ids),
        expected_count=len(recipient_ids),
        draft=draft,
    )
    if campaign is None:
        if draft is not None and not _editable_drafts(business).filter(pk=draft.pk).exists():
            messages.error(request, _("Ce brouillon a déjà été préparé."))
            return redirect("whatsapp_commerce:business_campaign_detail", business_id=business.pk, campaign_id=draft.pk)
        messages.error(request, _("Au moins un destinataire sélectionné est indisponible. Vérifiez son consentement et, si un marché est choisi, son pays et sa langue."))
        return redirect(editor_url)
    messages.success(request, _("Campagne prête. Vérifiez le modèle et les destinataires avant le lancement."))
    return redirect("whatsapp_commerce:business_campaign_detail", business_id=business.pk, campaign_id=campaign.pk)


@login_required
@require_GET
def business_campaign_detail(request, business_id, campaign_id):
    business = _owned_business(request, business_id)
    campaign = get_object_or_404(Campagne, pk=campaign_id, business=business)
    recalculer_stats_campagne(campaign)
    page_obj = Paginator(
        campaign.messages.select_related("business_contact").order_by("pk"), 50
    ).get_page(request.GET.get("page"))
    active_items = business.catalog_items.filter(is_active=True).order_by("title")
    active_biens = public_agency_properties(business).order_by("titre") if is_estate_agency(business) else None
    offers = [(f"article-{item.pk}", item.display_title) for item in active_items[:60]]
    if active_biens is not None:
        offers.extend((f"bien-{bien.pk}", bien.titre) for bien in active_biens[:60])
    campaign_link = ""
    campaign_copy = ""
    campaign_image = ""
    kind, separator, identifier = request.GET.get("offre", "").partition("-")
    if business.is_published and separator and identifier.isascii() and identifier.isdecimal() and len(identifier) <= 18:
        draft_offer = (active_items.filter(pk=identifier).first() if kind == "article" else
                       active_biens.filter(pk=identifier).first() if kind == "bien" and active_biens is not None else None)
        if draft_offer:
            path = catalogue_offer_path(business, draft_offer.pk) if kind == "article" else draft_offer.get_absolute_url()
            campaign_link = request.build_absolute_uri(path + "?" + urlencode({"campagne": campaign_offer_token(campaign, kind, draft_offer.pk)}))
            if kind == "article":
                subject, price, campaign_image = draft_offer.display_title, draft_offer.display_price_label, draft_offer.image_url
            else:
                subject, price = draft_offer.titre, draft_offer.prix_formate
                photo = draft_offer.photo_principale
                campaign_image = photo.image.url if photo and photo.image else ""
            headline = _("Découvrez %(offer)s chez %(business)s.") % {"offer": subject, "business": business.display_name}
            campaign_copy = "\n".join(part for part in (headline, price, campaign_link) if part)
    clicks = WhatsAppOfferClick.objects.filter(campaign=campaign, connection__business=business)
    paid = paid_orders(orders_for_business(business).filter(source_click__in=clicks)).exclude(boutique_order__statut__in=["annulee", "remboursee"])
    bookings = BusinessWhatsAppBooking.objects.filter(
        contact__business=business, source_click__in=clicks,
        appointment__status__in=[Appointment.Status.CONFIRMED, Appointment.Status.DONE],
    ).exclude(property_visit__statut=StatutVisite.ANNULE)
    connection = _active_connection(business)
    context = _campaign_context(business, connection)
    template_unavailable = (
        connection and context["entitlements"]["can_use_crm"] and context["whatsapp_enabled"]
        and not context["template_error"]
        and not any(
            template["name"] == campaign.template_meta_name and template["language"] == campaign.template_meta_language
            for template in context["templates"]
        )
    )
    return render(
        request,
        "whatsapp_commerce/business_campaigns.html",
        {
            **context,
            "campaign_detail": campaign,
            "page_obj": page_obj,
            "campaign_can_launch": (
                campaign.statut == Campagne.STATUT_VALIDEE
                and campaign.messages.filter(statut=MessageEnvoi.STATUT_EN_ATTENTE).exists()
                and connection and context["entitlements"]["can_use_crm"] and context["whatsapp_enabled"]
                and not context["template_error"] and not template_unavailable
            ),
            "tracked_offers": offers,
            "campaign_offer_link": campaign_link,
            "campaign_copy": campaign_copy,
            "campaign_image": campaign_image,
            "campaign_template_unavailable": template_unavailable,
            "attributed": {"clicks": clicks.count(), "conversations": clicks.filter(entry_message__isnull=False).values("entry_message__contact_id").distinct().count(),
                           "paid": paid.count(), "bookings": bookings.count()},
        },
    )


@login_required
@require_POST
def launch_business_campaign(request, business_id, campaign_id):
    business = _owned_business(request, business_id)
    campaign = get_object_or_404(Campagne, pk=campaign_id, business=business)
    if not whatsapp_entitlements(business)["can_use_crm"]:
        messages.error(request, _("L’abonnement de cette entreprise ne permet plus de lancer des campagnes."))
        return redirect("whatsapp_commerce:business_campaign_detail", business_id=business.pk, campaign_id=campaign.pk)
    if not getattr(settings, "WHATSAPP_COMMERCE_ENABLED", False) or not _active_connection(business):
        messages.error(request, _("La connexion WABA ou le service WhatsApp n’est plus actif."))
        return redirect("whatsapp_commerce:business_campaign_detail", business_id=business.pk, campaign_id=campaign.pk)
    if campaign.statut != Campagne.STATUT_VALIDEE or request.POST.get("confirm_launch") != "on":
        messages.error(request, _("Confirmez le lancement d’une campagne prête."))
        return redirect("whatsapp_commerce:business_campaign_detail", business_id=business.pk, campaign_id=campaign.pk)
    try:
        _connection, current_template = validate_business_campaign_template(
            business,
            campaign.template_meta_name,
            campaign.template_meta_language,
            campaign.template_meta_params,
            refresh=True,
        )
        if campaign.template_meta_preview not in {current_template["body"], current_template.get("preview")}:
            raise MetaOnboardingError("Le modèle a changé sur Meta. Préparez une nouvelle campagne pour vérifier le message.")
    except MetaOnboardingError as exc:
        messages.error(request, str(exc))
        return redirect("whatsapp_commerce:business_campaign_detail", business_id=business.pk, campaign_id=campaign.pk)

    eligible_ids = get_audience_for_campaign(business).values_list("pk", flat=True)
    campaign.messages.filter(
        business_contact__isnull=False,
        statut=MessageEnvoi.STATUT_EN_ATTENTE,
    ).exclude(business_contact_id__in=eligible_ids).update(
        statut=MessageEnvoi.STATUT_ECHEC,
        erreur="Consentement marketing absent ou retiré avant l'envoi.",
    )
    if not campaign.messages.filter(statut=MessageEnvoi.STATUT_EN_ATTENTE).exists():
        messages.error(request, _("Aucun destinataire consentant ne reste à envoyer."))
        return redirect("whatsapp_commerce:business_campaign_detail", business_id=business.pk, campaign_id=campaign.pk)

    claimed = Campagne.objects.filter(
        pk=campaign.pk,
        business=business,
        statut=Campagne.STATUT_VALIDEE,
        template_meta_name=campaign.template_meta_name,
        template_meta_language=campaign.template_meta_language,
        template_meta_params=campaign.template_meta_params,
    ).update(statut=Campagne.STATUT_EN_COURS)
    if not claimed:
        messages.error(request, _("Cette campagne a déjà été modifiée ou lancée. Actualisez la page."))
        return redirect("whatsapp_commerce:business_campaign_detail", business_id=business.pk, campaign_id=campaign.pk)
    if settings.WHATSAPP_DRY_RUN:
        lancer_campagne_direct(campaign.pk)
        messages.success(request, "Simulation terminée : aucun message n’a été envoyé à Meta.")
    else:
        try:
            lancer_campagne_task.delay(campaign.pk)
            messages.success(request, "Campagne programmée. Les statuts apparaîtront ici au fur et à mesure.")
        except Exception as exc:
            Campagne.objects.filter(
                pk=campaign.pk,
                statut=Campagne.STATUT_EN_COURS,
                lance_le__isnull=True,
            ).update(statut=Campagne.STATUT_VALIDEE)
            messages.error(request, f"Impossible de programmer la campagne : {exc}")
    return redirect("whatsapp_commerce:business_campaign_detail", business_id=business.pk, campaign_id=campaign.pk)
