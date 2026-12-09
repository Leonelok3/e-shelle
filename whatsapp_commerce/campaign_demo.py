import re
from datetime import timedelta
from io import BytesIO
from uuid import UUID, uuid4

import qrcode
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from business.models import BusinessProfile
from core.whatsapp import whatsapp_url

from .models import CampaignInboxDemo


LIFETIME = timedelta(minutes=30)
MESSAGE = "Test WhatsApp E-Shelle"
MARKER = re.compile(r"\[ES-INBOX-([0-9a-f]{32})\]$", re.IGNORECASE)


def _enabled():
    return bool(settings.WHATSAPP_COMMERCE_ENABLED and settings.WHATSAPP_PHONE_ID and settings.WHATSAPP_APP_SECRET)


def receive_demo_message(body, message_id, sent_at):
    """Consume demo traffic only after the signed platform webhook identifies its own inbox."""
    match = MARKER.search(body)
    if match is None:
        return False
    if body[:match.start()].strip() == MESSAGE and _enabled() and message_id and sent_at:
        now = timezone.now()
        CampaignInboxDemo.objects.filter(
            reference=UUID(hex=match[1]),
            received_at__isnull=True,
            expires_at__gt=now,
            expires_at__lte=sent_at + LIFETIME + timedelta(seconds=1),
        ).update(received_at=now)
    return True


def _current_demo(user):
    return CampaignInboxDemo.objects.filter(owner=user, expires_at__gt=timezone.now()).first()


def _chat_url(preview):
    return whatsapp_url(f"{MESSAGE} [ES-INBOX-{preview.reference.hex}]")


def _trial_url(user):
    businesses = list(BusinessProfile.objects.filter(owner=user, is_active=True).values_list("pk", flat=True)[:2])
    if not businesses:
        return reverse("business:onboarding")
    if len(businesses) == 1:
        return reverse("whatsapp_commerce:campaign_trial", args=businesses)
    return reverse("whatsapp_commerce:campaigns_home")


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def demo(request):
    enabled = _enabled()
    if request.method == "POST":
        if not enabled:
            raise Http404
        now = timezone.now()
        preview, created = CampaignInboxDemo.objects.get_or_create(
            owner=request.user, defaults={"expires_at": now + LIFETIME},
        )
        if not created:
            CampaignInboxDemo.objects.filter(pk=preview.pk).filter(
                Q(expires_at__lte=now) | Q(received_at__isnull=False),
            ).update(reference=uuid4(), expires_at=now + LIFETIME, received_at=None)
        return redirect("whatsapp_commerce:campaign_demo")

    preview = _current_demo(request.user) if enabled else None
    return render(request, "whatsapp_commerce/campaign_demo.html", {
        "enabled": enabled,
        "preview": preview,
        "chat_url": _chat_url(preview) if preview and not preview.received_at else "",
        "demo_message": MESSAGE,
        "trial_url": _trial_url(request.user),
    })


@login_required
@never_cache
@require_GET
def demo_status(request):
    preview = _current_demo(request.user) if _enabled() else None
    return JsonResponse({"active": bool(preview), "received": bool(preview and preview.received_at)})


@login_required
@never_cache
@require_GET
def demo_qr(request):
    preview = _current_demo(request.user) if _enabled() else None
    if not preview or preview.received_at:
        raise Http404
    png = BytesIO()
    qrcode.make(_chat_url(preview)).save(png, format="PNG")
    return HttpResponse(png.getvalue(), content_type="image/png")
