import uuid
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.whatsapp import whatsapp_url
from payments.models import Transaction

from .hospitality import (
    activity_summary, checkout_enabled, import_calendar_dates, is_available, latest_payment, stays_holding,
    verified_deposit,
)
from .hospitality_forms import (
    CalendarBlockForm, CalendarImportForm, HospitalityDemoForm, HospitalityProfileForm, StayDecisionForm,
    StayRequestForm, StayUnitForm,
)
from .hospitality_models import HospitalityProfile, StayCalendarBlock, StayDeposit, StayRequest, StayUnit
from .models import BusinessProfile


SUBMISSION_SALT = "business.hospitality.stay-request"
PAYMENT_FINAL = {"echec", "expire", "rembourse"}


def _owned_business(request, business_id):
    return get_object_or_404(BusinessProfile, pk=business_id, owner=request.user)


def _private(response):
    response["Referrer-Policy"] = "no-referrer"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@require_GET
def sales(request):
    pilot_url = whatsapp_url("Bonjour E-Shelle, je souhaite une démonstration du pilote Hébergement pour mon établissement.")
    today = timezone.localdate()
    demo_form = HospitalityDemoForm(request.GET if "demo" in request.GET else None, initial={
        "arrival": today + timedelta(days=7), "departure": today + timedelta(days=9),
    })
    demo_stay = None
    if demo_form.is_bound and demo_form.is_valid():
        demo_stay = demo_form.cleaned_data
        demo_stay["nights"] = (demo_stay["departure"] - demo_stay["arrival"]).days
    return render(request, "business/hospitality_sales.html", {"pilot_url": pilot_url, "demo_form": demo_form, "demo_stay": demo_stay})


@never_cache
@require_http_methods(["GET", "POST"])
def request_stay(request, public_slug):
    profile = get_object_or_404(
        HospitalityProfile.objects.select_related("business"),
        enabled=True, business__public_slug=public_slug,
    )
    business = profile.business
    business.check_expiry()
    if not business.is_published:
        raise Http404

    units = profile.units.filter(active=True)
    initial = {"submission": signing.dumps((profile.pk, str(uuid.uuid4())), salt=SUBMISSION_SALT)}
    unit_id = request.GET.get("unit", "")
    if unit_id.isascii() and unit_id.isdecimal() and len(unit_id) <= 18:
        initial["unit"] = int(unit_id)
    form = StayRequestForm(request.POST if request.method == "POST" else None, initial=initial, profile=profile)
    if request.method == "POST" and form.is_valid():
        try:
            profile_id, reference = signing.loads(form.cleaned_data["submission"], salt=SUBMISSION_SALT, max_age=3600)
            if profile_id != profile.pk:
                raise signing.BadSignature
        except signing.BadSignature:
            form.add_error(None, "Ce formulaire a expiré. Actualise la page et réessaie.")
        else:
            with transaction.atomic():
                unit = get_object_or_404(StayUnit.objects.select_for_update(), pk=form.cleaned_data["unit"].pk, profile=profile, active=True)
                existing = profile.requests.filter(reference=reference).first()
                if existing:
                    return _private(redirect("business:stay_receipt", reference=existing.reference))
                fields = {key: value for key, value in form.cleaned_data.items() if key not in {"submission", "unit"}}
                if fields["guests"] > unit.capacity or not is_available(unit, fields["arrival"], fields["departure"]):
                    form.add_error(None, "Ce logement n’est plus disponible pour ces dates et ce nombre de voyageurs.")
                else:
                    stay, _ = StayRequest.objects.get_or_create(reference=reference, profile=profile, defaults={"unit": unit, **fields})
                    return _private(redirect("business:stay_receipt", reference=stay.reference))

    return render(request, "business/stay_request.html", {"profile": profile, "business": business, "units": units, "form": form})


@never_cache
@require_GET
def stay_receipt(request, reference):
    stay = get_object_or_404(StayRequest.objects.select_related("profile__business", "unit"), reference=reference)
    business = stay.profile.business
    payment = latest_payment(stay)
    paid = verified_deposit(payment, stay.deposit_amount)
    can_pay = stay.status == StayRequest.Status.OFFER and stay.arrival >= timezone.localdate() and stay.deposit_amount and checkout_enabled(business.pk) and not paid
    contact_url = business.whatsapp_url(
        f"Bonjour, je vous contacte au sujet de ma demande de séjour EShelle {stay.short_reference}."
    )
    return _private(render(request, "business/stay_receipt.html", {
        "stay": stay, "business": business, "paid": paid, "can_pay": can_pay, "contact_url": contact_url,
        "payment_pending": bool(payment and payment.statut == "en_attente" and payment.ref_operateur),
    }))


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def reception(request, business_id):
    business = _owned_business(request, business_id)
    profile = HospitalityProfile.objects.filter(business=business).first()
    form = HospitalityProfileForm(request.POST if request.method == "POST" else None, instance=profile)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            BusinessProfile.objects.select_for_update().get(pk=business.pk)
            profile, _ = HospitalityProfile.objects.update_or_create(business=business, defaults=form.cleaned_data)
            if profile.enabled and profile.units.filter(active=True).exists():
                BusinessProfile.start_free_visibility(business.pk)
        messages.success(request, "Tes réglages d’hébergement ont été enregistrés.")
        return redirect("business:hospitality_reception", business_id=business.pk)
    stays = ()
    units = ()
    summary = None
    state = request.GET.get("status", "")
    if profile:
        units = profile.units.all()
        queryset = profile.requests.select_related("unit")
        if state in StayRequest.Status.values:
            queryset = queryset.filter(status=state)
        stays = Paginator(queryset, 25).get_page(request.GET.get("page"))
        summary = activity_summary(profile)
    return render(request, "business/hospitality_reception.html", {
        "business": business, "profile": profile, "form": form, "stays": stays, "units": units,
        "summary": summary, "status_filter": state, "statuses": StayRequest.Status.choices,
    })


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def manage_unit(request, business_id, unit_id=None):
    business = _owned_business(request, business_id)
    profile = get_object_or_404(HospitalityProfile, business=business)
    unit = get_object_or_404(profile.units, pk=unit_id) if unit_id else StayUnit(profile=profile)
    action = request.POST.get("action")
    form = StayUnitForm(request.POST if action == "save" else None, request.FILES if action == "save" else None, instance=unit)
    block_form = CalendarBlockForm(request.POST if action == "block" else None)
    import_form = CalendarImportForm(request.POST if action == "import" else None, request.FILES if action == "import" else None)
    if action == "save" and form.is_valid():
        unit = form.save()
        if profile.enabled and unit.active:
            BusinessProfile.start_free_visibility(business.pk)
        messages.success(request, "L’hébergement a été enregistré.")
        return redirect("business:hospitality_unit", business_id=business.pk, unit_id=unit.pk)
    if unit.pk and action in {"block", "remove", "import"}:
        with transaction.atomic():
            unit = profile.units.select_for_update().get(pk=unit.pk)
            if action == "remove":
                block_id = request.POST.get("block_id", "")
                if not (block_id.isascii() and block_id.isdecimal() and len(block_id) <= 18):
                    raise Http404
                get_object_or_404(unit.calendar_blocks, pk=block_id).delete()
                return redirect(request.path)
            if action == "block" and block_form.is_valid():
                arrival = block_form.cleaned_data["arrival"]
                departure = block_form.cleaned_data["departure"]
                if is_available(unit, arrival, departure):
                    unit.calendar_blocks.create(arrival=arrival, departure=departure)
                    return redirect(request.path)
                block_form.add_error(None, "Ces dates chevauchent un séjour ou un blocage existant.")
            if action == "import" and import_form.is_valid():
                source = import_form.cleaned_data["source"]
                try:
                    dates = import_calendar_dates(import_form.cleaned_data["calendar_file"].read(), timezone.localdate())
                except ValidationError as exc:
                    import_form.add_error("calendar_file", exc)
                else:
                    holds = list(stays_holding(unit).filter(departure__gt=timezone.localdate()).values_list("arrival", "departure"))
                    if any(start < held_end and end > held_start for start, end in dates for held_start, held_end in holds):
                        import_form.add_error(None, "Le calendrier chevauche un séjour EShelle. Vérifie les dates avant l’import.")
                    else:
                        unit.calendar_blocks.filter(source=source).delete()
                        StayCalendarBlock.objects.bulk_create([
                            StayCalendarBlock(unit=unit, source=source, arrival=arrival, departure=departure)
                            for arrival, departure in dates
                        ])
                        messages.success(request, f"Calendrier importé. Périodes chargées : {len(dates)}.")
                        return redirect(request.path)
    calendar_url = ""
    if unit.pk:
        calendar_url = request.build_absolute_uri(reverse("business:hospitality_calendar", args=[unit.calendar_key]))
    return _private(render(request, "business/hospitality_unit.html", {
        "business": business, "unit": unit, "form": form, "block_form": block_form, "import_form": import_form,
        "calendar_url": calendar_url,
        "blocks": unit.calendar_blocks.filter(departure__gte=timezone.localdate()) if unit.pk else (),
        "holds": stays_holding(unit).filter(departure__gte=timezone.localdate()).order_by("arrival") if unit.pk else (),
    }))


def _record_decision(stay, unit, payment, form):
    status = form.cleaned_data["status"]
    total = form.cleaned_data["quoted_total"] or 0
    deposit = form.cleaned_data["deposit_amount"] or 0
    if payment and payment.statut not in PAYMENT_FINAL and (
        status in {StayRequest.Status.NEW, StayRequest.Status.DECLINED}
        or (total, deposit) != (stay.quoted_total, stay.deposit_amount)
    ):
        form.add_error(None, "Un paiement est en cours ou a été reçu. Vérifie son état avant de modifier l’offre.")
        return False
    if status == StayRequest.Status.OFFER and deposit and not checkout_enabled(stay.profile.business_id):
        form.add_error("deposit_amount", "L’encaissement CamPay n’est pas encore activé pour cet établissement.")
        return False
    if status == StayRequest.Status.CONFIRMED and deposit and not verified_deposit(payment, deposit):
        form.add_error(None, "Attends la vérification de l’acompte avant de confirmer le séjour.")
        return False
    if (status == StayRequest.Status.CONFIRMED or (status == StayRequest.Status.OFFER and deposit)) and not is_available(
        unit, stay.arrival, stay.departure, exclude_stay=stay.pk,
    ):
        form.add_error(None, "Le logement est déjà bloqué sur ces dates.")
        return False
    now = timezone.now()
    if status != StayRequest.Status.NEW and not stay.first_response_at:
        stay.first_response_at = now
    stay.confirmed_at = (stay.confirmed_at or now) if status == StayRequest.Status.CONFIRMED else None
    stay.status, stay.quoted_total, stay.deposit_amount = status, total, deposit
    stay.save(update_fields=["status", "quoted_total", "deposit_amount", "first_response_at", "confirmed_at"])
    return True


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def manage_stay(request, business_id, stay_id):
    business = _owned_business(request, business_id)
    stay = get_object_or_404(StayRequest.objects.select_related("profile", "unit"), pk=stay_id, profile__business=business)
    form = StayDecisionForm(request.POST if request.method == "POST" else None, initial={
        "status": stay.status, "quoted_total": stay.quoted_total, "deposit_amount": stay.deposit_amount,
    })
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            unit = StayUnit.objects.select_for_update().get(pk=stay.unit_id)
            stay = StayRequest.objects.select_for_update().get(pk=stay.pk)
            if _record_decision(stay, unit, latest_payment(stay), form):
                messages.success(request, "La demande de séjour a été mise à jour.")
                return redirect(request.path)
    receipt_url = request.build_absolute_uri(reverse("business:stay_receipt", args=[stay.reference]))
    reply = f"Bonjour {stay.guest_name}, voici le suivi de ta demande de séjour chez {business.display_name} ({stay.short_reference}). {receipt_url}"
    payment = latest_payment(stay)
    return _private(render(request, "business/hospitality_stay.html", {
        "business": business, "stay": stay, "form": form, "payment": payment,
        "paid": verified_deposit(payment, stay.deposit_amount), "receipt_url": receipt_url,
        "reply_url": whatsapp_url(reply, number=stay.guest_phone.lstrip("+")),
    }))


@never_cache
@require_POST
def pay_stay(request, reference):
    from payments.views import _start_campay_checkout

    stay = get_object_or_404(StayRequest.objects.select_related("profile"), reference=reference)
    receipt = reverse("business:stay_receipt", args=[reference])
    with transaction.atomic():
        unit = StayUnit.objects.select_for_update().get(pk=stay.unit_id)
        stay = StayRequest.objects.select_for_update().get(pk=stay.pk)
        payment = latest_payment(stay)
        if (
            stay.status != StayRequest.Status.OFFER or stay.arrival < timezone.localdate() or not stay.deposit_amount
            or not checkout_enabled(stay.profile.business_id)
            or not is_available(unit, stay.arrival, stay.departure, exclude_stay=stay.pk)
        ):
            return _private(redirect(receipt))
        if payment and payment.statut not in PAYMENT_FINAL:
            target = payment.payment_link if payment.statut == "en_attente" and payment.payment_link else receipt
            return _private(redirect(target))
        payment = Transaction.objects.create(
            type_tx="service", methode="campay", montant=stay.deposit_amount,
            metadata={"source": "hospitality_deposit"},
        )
        StayDeposit.objects.create(stay=stay, payment=payment)
    return _private(_start_campay_checkout(
        request, payment, description=f"Acompte séjour EShelle {stay.short_reference}", fallback_url=receipt,
    ))


@never_cache
@require_POST
def check_stay_payment(request, reference):
    from payments.campay import CampayError, reconcile_transaction

    stay = get_object_or_404(StayRequest, reference=reference)
    payment = latest_payment(stay)
    if payment and payment.statut == "en_attente" and payment.ref_operateur and cache.add(
        f"stay-payment-verify:{payment.pk}", True, timeout=15,
    ):
        try:
            reconcile_transaction(payment)
        except CampayError:
            messages.warning(request, "CamPay n’a pas encore pu vérifier l’acompte. Réessaie dans un instant.")
    return _private(redirect("business:stay_receipt", reference=reference))


@require_GET
def calendar(request, key):
    unit = get_object_or_404(StayUnit, calendar_key=key)
    holds = stays_holding(unit).values_list("pk", "arrival", "departure")
    blocks = unit.calendar_blocks.filter(source="").values_list("pk", "arrival", "departure")
    stamp = timezone.now().strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//E-Shelle//Disponibilites//FR", "CALSCALE:GREGORIAN"]
    for kind, rows in (("stay", holds), ("block", blocks)):
        for pk, arrival, departure in rows:
            lines.extend([
                "BEGIN:VEVENT", f"UID:{unit.calendar_key.hex}-{kind}-{pk}@e-shelle.com", f"DTSTAMP:{stamp}",
                f"DTSTART;VALUE=DATE:{arrival:%Y%m%d}", f"DTEND;VALUE=DATE:{departure:%Y%m%d}",
                "SUMMARY:Occupé", "END:VEVENT",
            ])
    response = HttpResponse("\r\n".join([*lines, "END:VCALENDAR", ""]), content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"] = 'inline; filename="disponibilites.ics"'
    return _private(response)
