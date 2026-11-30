import re
import uuid
from datetime import timedelta
from urllib.parse import parse_qs, urlencode, urlsplit

from django.core import signing
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import get_language, gettext_lazy
from django.views.decorators.http import require_POST

from core.whatsapp import whatsapp_url

from .models import HomeAdSlide, PageDemoInteraction


Page = HomeAdSlide.FeaturedPage
Action = PageDemoInteraction.Action
Kind = PageDemoInteraction.Kind
LIFETIME = timedelta(days=7)
TOKEN_SALT = "business.page-demo-click"
DEMO_SUFFIX = re.compile(r"\s*\[ES-DEMO-([0-9a-f]{32})\]\s*$", re.IGNORECASE)

DEFAULTS = {
    Page.HOME: (gettext_lazy("Créer ma fiche"), "business:onboarding", Action.ONBOARDING, ""),
    Page.AGENTS: (gettext_lazy("Ouvrir Mes agents"), "business:agents_home", Action.CUSTOM, ""),
    Page.RESTAURANT: (gettext_lazy("Créer ma fiche restaurant"), "business:onboarding", Action.ONBOARDING, "resto"),
    Page.ESTATE: (gettext_lazy("Activer l’agent de mon agence"), "business:onboarding", Action.ONBOARDING, "immobilier"),
    Page.EDUCATION: (gettext_lazy("Créer la fiche de mon centre"), "business:onboarding", Action.ONBOARDING, "edu"),
    Page.VIDEO_ADS: (gettext_lazy("Recevoir un devis vidéo"), "video_ads_landing", Action.VIDEO_BRIEF, ""),
    Page.ABOUT: (gettext_lazy("Créer ma fiche"), "business:onboarding", Action.ONBOARDING, ""),
    Page.CONTACT: (gettext_lazy("Contacter E-Shelle"), "services:contact", Action.CUSTOM, ""),
    Page.PRICING: (gettext_lazy("Comparer les forfaits"), "tarifs", Action.CUSTOM, ""),
}


def video_ads_portfolio():
    return HomeAdSlide.public_media(timezone.now()).filter(
        show_in_video_ads=True, media_type=HomeAdSlide.MediaType.VIDEO,
    )


def demo_button_label(video, page):
    french = video.demo_button_label
    english = video.demo_button_label_en
    return (english or french if get_language() == "en" else french) or DEFAULTS[page][0]


def _published_demo(page, pk):
    if page not in DEFAULTS:
        raise Http404
    video = HomeAdSlide.featured_demo(page)
    if video is None and page == Page.VIDEO_ADS:
        video = video_ads_portfolio().first()
    if video is None or video.pk != pk:
        raise Http404
    return video


def _whatsapp_destination(url):
    parsed = urlsplit(url)
    if parsed.scheme == "https" and parsed.netloc == "wa.me" and re.fullmatch(r"/[1-9][0-9]{6,14}/?", parsed.path):
        return parsed.path.strip("/"), parse_qs(parsed.query).get("text", [""])[0]
    return "", ""


def demo_reference(click):
    return signing.dumps(click.reference.hex, salt=TOKEN_SALT)


def _find_click(token, action):
    if not token or len(token) > 256:
        return None
    try:
        reference = uuid.UUID(signing.loads(token, salt=TOKEN_SALT, max_age=LIFETIME.total_seconds()))
    except (signing.BadSignature, ValueError):
        return None
    return PageDemoInteraction.objects.filter(reference=reference, kind=Kind.CLICK, action=action)


def record_demo_completion(token, action, *, module=None, whatsapp_number=""):
    clicks = _find_click(token, action)
    if clicks is None:
        return None
    if module is not None:
        clicks = clicks.filter(Q(module="") | Q(module=module))
    if whatsapp_number:
        clicks.filter(completed_at__isnull=True).update(completed_at=timezone.now(), whatsapp_number=whatsapp_number)
        return clicks.filter(whatsapp_number=whatsapp_number).values_list("reference", flat=True).first()
    clicks.filter(completed_at__isnull=True).update(completed_at=timezone.now())
    return None


def with_demo_reference(message, reference):
    return f"{message} [ES-DEMO-{reference.hex}]" if reference else message


def record_demo_whatsapp_message(reference, receiving_number):
    digits = "".join(character for character in receiving_number if character.isascii() and character.isdigit())
    if not digits:
        return
    PageDemoInteraction.objects.filter(
        reference=reference, kind=Kind.CLICK, whatsapp_number=digits,
        received_at__isnull=True, created_at__gte=timezone.now() - LIFETIME,
    ).update(received_at=timezone.now())


@require_POST
def play(request, page, pk):
    video = _published_demo(page, pk)
    try:
        reference = uuid.UUID(request.POST.get("reference", ""))
    except ValueError:
        return HttpResponse(status=400)
    PageDemoInteraction.objects.get_or_create(
        reference=reference, defaults={"slide": video, "kind": Kind.PLAY},
    )
    return HttpResponse(status=204)


@require_POST
def click(request, page, pk):
    video = _published_demo(page, pk)
    if video.demo_button_url:
        number, message = _whatsapp_destination(video.demo_button_url)
        tracked = PageDemoInteraction.objects.create(
            slide=video, kind=Kind.CLICK, action=Action.CUSTOM, whatsapp_number=number,
        )
        if number:
            return redirect(whatsapp_url(with_demo_reference(message or str(DEFAULTS[page][0]), tracked.reference), number))
        return redirect(video.demo_button_url)

    _, route, action, module = DEFAULTS[page]
    tracked = PageDemoInteraction.objects.create(slide=video, kind=Kind.CLICK, action=action, module=module)
    target = reverse(route)
    if action == Action.ONBOARDING:
        query = {"demo_ref": demo_reference(tracked)}
        if module:
            query["module"] = module
        if page == Page.ESTATE:
            query["plan"] = "business"
        target += "?" + urlencode(query)
    elif action == Action.VIDEO_BRIEF:
        target += "?" + urlencode({"demo_ref": demo_reference(tracked)}) + "#brief-video"
    elif page == Page.PRICING:
        target += "#merchant-plans-title"
    return redirect(target)
