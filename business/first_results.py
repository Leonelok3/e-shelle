"""First-offer sharing and results for the provider workspace."""

import io
import re
import uuid
from datetime import timedelta
from math import ceil
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from .models import BusinessCatalogItem, BusinessLeadEvent, BusinessProfile, BusinessReportedOutcome
from .product_seo import offer_path
from .sectors import inventory_url


CHANNELS = {
    "wa": ("Statut WhatsApp", "WhatsApp status"),
    "qr": ("QR code", "QR code"),
    "social": ("Lien réseaux sociaux", "Social link"),
    "search": ("Moteur de recherche", "Search engine"),
    "assistant": ("Assistant IA", "AI assistant"),
    "eshelle": ("Navigation E-Shelle", "E-Shelle navigation"),
    "unknown": ("Source inconnue", "Unknown source"),
}
SEARCH_DOMAINS = {"google.com", "google.fr", "bing.com", "search.yahoo.com", "duckduckgo.com", "qwant.com"}
ASSISTANT_DOMAINS = {"chatgpt.com", "gemini.google.com", "claude.ai", "perplexity.ai", "meta.ai", "copilot.microsoft.com"}
AUTOMATED_VISITOR = re.compile(r"bot|spider|crawler|facebookexternalhit|preview", re.I)


def campaign_channel(request):
    tag = request.GET.get("via", "")
    return tag if tag in ("wa", "qr", "social") else ""


def countable_visit(request, business):
    from whatsapp_commerce.offer_tracking import is_prefetch

    return (
        request.method == "GET" and not (request.user.is_authenticated and request.user.pk == business.owner_id)
        and not is_prefetch(request)
        and not AUTOMATED_VISITOR.search(request.headers.get("User-Agent", ""))
    )


def visit_channel(request):
    channel = campaign_channel(request)
    if channel:
        return channel
    try:
        hostname = urlsplit(request.headers.get("Referer", "")[:400]).hostname or ""
    except ValueError:
        return "unknown"
    if any(hostname == domain or hostname.endswith("." + domain) for domain in ASSISTANT_DOMAINS):
        return "assistant"
    if any(hostname == domain or hostname.endswith("." + domain) for domain in SEARCH_DOMAINS):
        return "search"
    if hostname == request.get_host().split(":")[0]:
        return "eshelle"
    return "unknown"


def record_public_view(request, business, *, item=None):
    if not countable_visit(request, business):
        return
    metadata = {"catalog_item_id": item.pk} if item else {}
    BusinessLeadEvent.objects.create(
        business=business, event_type=BusinessLeadEvent.EventType.VIEW,
        source=f"results_{visit_channel(request)}", metadata=metadata,
    )


def share_url(business, item, channel):
    path = offer_path(business.public_slug, item.pk) if item else business.get_absolute_url()
    return f"{settings.SITE_URL.rstrip('/')}{path}?{urlencode({'via': channel})}"


def selected_offer(request, business):
    offer_id = request.GET.get("offer", "")
    offers = business.catalog_items.filter(is_active=True)
    if not offer_id:
        return offers.first()
    if not offer_id.isascii() or not offer_id.isdecimal() or len(offer_id) > 18:
        raise Http404
    return get_object_or_404(offers, pk=int(offer_id))


def record_outcome(request, business):
    kind = request.POST.get("kind")
    try:
        submission = uuid.UUID(request.POST.get("submission", ""))
    except ValueError:
        raise Http404 from None
    if kind not in BusinessReportedOutcome.Kind.values:
        raise Http404
    offer = None
    offer_id = request.POST.get("offer", "")
    if offer_id:
        if not offer_id.isascii() or not offer_id.isdecimal() or len(offer_id) > 18:
            raise Http404
        offer = get_object_or_404(business.catalog_items, pk=int(offer_id))
    outcome, created = BusinessReportedOutcome.objects.get_or_create(
        business=business, submission=submission, defaults={"kind": kind, "offer": offer},
    )
    return outcome, created


def period(business, now):
    if business.plan == BusinessProfile.Plan.FREE and business.free_visibility_expires_at:
        end = business.free_visibility_expires_at
        return end - timedelta(days=business.FREE_VISIBILITY_DAYS), min(end, now)
    return now - timedelta(days=14), now


def report(business, now, english):
    start, end = period(business, now)
    events = business.lead_events.filter(created_at__gte=start, created_at__lte=end)
    views = events.filter(event_type=BusinessLeadEvent.EventType.VIEW, source__startswith="results_")
    clicks = events.filter(event_type=BusinessLeadEvent.EventType.WHATSAPP).filter(
        Q(metadata__owner_test=False) | Q(metadata__owner_test__isnull=True),
    )
    outcomes = business.reported_outcomes.filter(created_at__range=(start, end))
    views_by_channel = {
        row["source"].removeprefix("results_"): row["total"]
        for row in views.order_by().values("source").annotate(total=Count("pk")).order_by("-total")
        if row["source"].removeprefix("results_") in CHANNELS
    }
    clicks_by_channel = dict.fromkeys(CHANNELS, 0)
    for row in clicks.filter(metadata__catalog_item_id__isnull=False).order_by().values("metadata__results_channel").annotate(total=Count("pk")):
        channel = row["metadata__results_channel"]
        if not isinstance(channel, str) or channel not in CHANNELS:
            channel = "unknown"
        clicks_by_channel[channel] += row["total"]
    channels = [
        (label[english], views_by_channel.get(channel, 0), clicks_by_channel[channel])
        for channel, label in CHANNELS.items() if channel in views_by_channel or clicks_by_channel[channel]
    ]
    offer_views = dict(views.order_by().values_list("metadata__catalog_item_id").annotate(total=Count("pk")))
    offer_clicks = dict(clicks.order_by().values_list("metadata__catalog_item_id").annotate(total=Count("pk")))
    items = sorted(business.catalog_items.filter(is_active=True), key=lambda item: -offer_views.get(item.pk, 0))
    rows = [(item, offer_views.get(item.pk, 0), offer_clicks.get(item.pk, 0)) for item in items[:10]]
    return {
        "start": start, "end": end, "view_count": views.filter(metadata__catalog_item_id__isnull=True).count(),
        "offer_view_count": views.filter(metadata__catalog_item_id__isnull=False).count(), "click_count": clicks.count(),
        "channels": channels, "rows": rows,
        "enquiry_count": outcomes.filter(kind=BusinessReportedOutcome.Kind.ENQUIRY).count(),
        "sale_count": outcomes.filter(kind=BusinessReportedOutcome.Kind.SALE).count(),
    }


def next_action(business, offer, results):
    if business.free_visibility_pending:
        return "publish"
    if not business.is_published:
        return "renew"
    if not business.clean_whatsapp_number or not business.city or not business.country:
        return "profile"
    if offer and not offer.image:
        return "photo"
    if offer and not offer.display_price_label:
        return "price"
    if results["click_count"]:
        return "record"
    if results["offer_view_count"] and offer:
        return "improve"
    return "share"


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def first_results(request, business_id):
    business = get_object_or_404(BusinessProfile, pk=business_id, owner=request.user)
    business.check_expiry()
    offer = selected_offer(request, business)
    if request.method == "POST":
        if not business.is_published:
            raise Http404
        outcome, created = record_outcome(request, business)
        if created:
            messages.success(request, "Result recorded." if request.LANGUAGE_CODE == "en" else "Résultat enregistré.")
        return redirect(reverse("business:first_results", args=[business.pk],
                                query={"offer": outcome.offer_id} if outcome.offer and outcome.offer.is_active else None,
                                fragment="report-outcome"))
    english = request.LANGUAGE_CODE == "en"
    now = timezone.now()
    results = report(business, now, english)
    if not request.GET.get("offer") and results["rows"]:
        offer = results["rows"][0][0]
    context = {**results, "business": business, "offer": offer, "action": next_action(business, offer, results),
               "inventory": inventory_url(business, add=True), "submission": uuid.uuid4()}
    if business.plan == BusinessProfile.Plan.FREE and business.free_visibility_expires_at:
        context["days_left"] = max(0, ceil((business.free_visibility_expires_at - now).total_seconds() / 86400))
    if business.is_published:
        status_link = share_url(business, offer, "wa")
        text = (f"Discover {offer.display_title if offer else business.display_name}: " if english
                else f"Découvre {offer.display_title if offer else business.display_name} : ")
        context.update({
            "public_link": offer_path(business.public_slug, offer.pk) if offer else business.get_absolute_url(),
            "social_link": share_url(business, offer, "social"),
            "whatsapp_share": f"https://wa.me/?{urlencode({'text': text + status_link})}",
            "whatsapp_test": business.whatsapp_url("Hello, this is a contact test." if english else "Bonjour, ceci est un test de contact."),
        })
    return render(request, "business/first_results.html", context)


@login_required
@never_cache
@require_GET
def first_results_qr(request, business_id):
    import qrcode

    business = get_object_or_404(BusinessProfile.publicly_visible(), pk=business_id, owner=request.user)
    offer = selected_offer(request, business)
    buffer = io.BytesIO()
    qrcode.make(share_url(business, offer, "qr")).save(buffer, format="PNG")
    return HttpResponse(buffer.getvalue(), content_type="image/png", headers={"Content-Disposition": 'inline; filename="e-shelle-qr.png"'})
