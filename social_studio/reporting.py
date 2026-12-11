from datetime import date, datetime, time, timedelta

from django.contrib.auth.decorators import login_required
from django.utils.translation import gettext as _
from django.core.paginator import Paginator
from django.db.models import Count, F, Q
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from immobilier_cameroun.models import StatutVisite
from salonhub.bookings.models import Appointment
from whatsapp_commerce.checkout import verified_order_payment
from whatsapp_commerce.models import BusinessWhatsAppBooking, WhatsAppDraftOrder, WhatsAppOfferClick

from .models import SocialPost


def activity(posts, since, until):
    clicks = WhatsAppOfferClick.objects.filter(
        social_post__in=posts, created_at__gte=since, created_at__lt=until,
        connection__business_id=F("social_post__brief__business_id"),
    )
    records = {
        row["social_post_id"]: {**row, "paid": 0, "bookings": 0}
        for row in clicks.order_by().values("social_post_id").annotate(
            clicks=Count("pk"), conversations=Count("entry_message__contact", distinct=True),
        )
    }
    paid = WhatsAppDraftOrder.objects.filter(
        source_click__in=clicks, business_id=F("source_click__connection__business_id"),
        contact_id=F("source_click__entry_message__contact_id"),
        catalog_item_id=F("source_click__catalog_item_id"), status=WhatsAppDraftOrder.Status.CONFIRMED,
        payment_transaction__commande_id=F("boutique_order__pk"),
    ).exclude(boutique_order__statut__in=["annulee", "remboursee"]).filter(verified_order_payment())
    bookings = BusinessWhatsAppBooking.objects.filter(
        source_click__in=clicks, contact__business_id=F("source_click__connection__business_id"),
        contact_id=F("source_click__entry_message__contact_id"),
        appointment__status__in=[Appointment.Status.CONFIRMED, Appointment.Status.DONE],
    ).filter(
        Q(source_click__catalog_item__isnull=False, property_visit__isnull=True)
        | Q(property_visit__statut=StatutVisite.CONFIRME, property_visit__bien_id=F("source_click__property_listing_id")),
    )
    for label, queryset in (("paid", paid), ("bookings", bookings)):
        for row in queryset.order_by().values("source_click__social_post_id").annotate(total=Count("pk")):
            result = records.get(row["source_click__social_post_id"])
            if result is not None:
                result[label] = row["total"]
    return records


def recommend(totals, best):
    if totals["clicks"] < 5 and not (totals["paid"] or totals["bookings"]):
        return _("Les données sont encore limitées. Teste le lien suivi et continue à le diffuser avant de comparer les contenus.")
    if totals["clicks"] >= 5 and not totals["conversations"]:
        return _("Des personnes cliquent sur WhatsApp. Demande à quelqu’un de tester le parcours jusqu’à l’envoi du message.")
    if totals["conversations"] >= 3 and not (totals["paid"] or totals["bookings"]):
        return _("Les contenus déclenchent des conversations. Vérifie le prix et le parcours de paiement ou de réservation.")
    if best and best["paid"] + best["bookings"]:
        return _("Reprends l’accroche du contenu qui a généré le plus de résultats confirmés et teste une deuxième version.")
    return _("Continue la collecte pour comparer les résultats confirmés sur une semaine complète.")


def week_start(raw):
    try:
        selected = date.fromisoformat(raw)
        if not 2 <= selected.year <= 9998:
            selected = timezone.localdate()
    except ValueError:
        selected = timezone.localdate()
    return selected - timedelta(days=selected.weekday())


@login_required
@require_safe
@never_cache
def results(request):
    start = week_start(request.GET.get("semaine", ""))
    end = start + timedelta(days=7)
    since = timezone.make_aware(datetime.combine(start, time.min))
    until = timezone.make_aware(datetime.combine(end, time.min))
    posts = SocialPost.objects.for_owner(request.user).filter(brief__offer_id__isnull=False)
    publication = request.GET.get("publication", "")
    if publication.isascii() and publication.isdecimal() and len(publication) <= 18:
        posts = posts.filter(pk=int(publication))
    records = activity(posts, since, until)
    ordered = sorted(records, key=lambda key: (
        -(records[key]["paid"] + records[key]["bookings"]), -records[key]["conversations"], -records[key]["clicks"], key,
    ))
    totals = {key: sum(row[key] for row in records.values()) for key in ("clicks", "conversations", "paid", "bookings")}
    page = Paginator(ordered, 25).get_page(request.GET.get("page"))
    visible_posts = posts.select_related("brief").in_bulk(page.object_list)
    rows = [{**records[key], "post": visible_posts[key]} for key in page if key in visible_posts]
    best = records[ordered[0]] if ordered else None
    highlight = None
    if best and best["paid"] + best["bookings"]:
        highlight = posts.select_related("brief").filter(pk=ordered[0]).first()
    return render(request, "social_studio/results.html", {
        "rows": rows, "page": page, "totals": totals, "start": start, "last_day": end - timedelta(days=1),
        "previous": start - timedelta(days=7), "following": end,
        "recommendation": recommend(totals, best), "highlight": highlight,
    })
