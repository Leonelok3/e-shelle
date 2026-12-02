from decimal import Decimal
from urllib.parse import urlencode

from django import forms
from django.shortcuts import redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.utils.translation import get_language, gettext as _, gettext_lazy
from django.views.decorators.http import require_http_methods

from core.whatsapp import support_whatsapp_number, whatsapp_url

from .demo_tracking import Action, record_demo_completion, video_ads_portfolio, with_demo_reference
from .models import BusinessProfile, HomeAdSlide
from .product_seo import offer_path


PACKS = (
    ("essentiel", gettext_lazy("Essentiel"), 4, 35000, gettext_lazy("Pour mettre une offre en avant régulièrement.")),
    ("croissance", gettext_lazy("Croissance"), 8, 60000, gettext_lazy("Pour varier les angles autour de plusieurs offres.")),
    ("premium", gettext_lazy("Premium"), 12, 90000, gettext_lazy("Pour alimenter plusieurs campagnes chaque mois.")),
)
XAF_PER_EUR = Decimal("655.957")
STUDIO_COVER = "img/video-studio-cover.webp"
OASIS_SLUG = "oasis-lounge-bafoussam-bafoussam"
OASIS_VISUALS = (
    ("menu", "poulet", "Poulet grillé et frites", "Grilled chicken and fries", 1050),
    ("milkshake", "milkshake", "Milkshake", "Milkshake", 840),
    ("anniversaire", "anniversaire", "Pack anniversaire et soirée", "Birthday and party package", 840),
)
VIDEO_FORMATS = (
    ("spot", gettext_lazy("Spot produit"), "30 s", "img/video-studio-product.webp",
     gettext_lazy("Du plat au produit en rayon, montrez les détails qui donnent envie d’essayer.")),
    ("avatar", gettext_lazy("Avatar parlant"), gettext_lazy("Format court"), "img/video-studio-avatar.webp",
     gettext_lazy("Présentez un service face caméra avec une voix, un texte et un avatar adaptés à votre marque.")),
    ("film", gettext_lazy("Film de marque et série"), gettext_lazy("Sur devis"), "img/immobilier-agences.webp",
     gettext_lazy("Racontez votre activité en plusieurs scènes, avec un fil narratif, des voix et des sous-titres selon le brief.")),
)


class VideoBriefForm(forms.Form):
    offer = forms.CharField(label=gettext_lazy("Produit ou service"), max_length=150)
    video_format = forms.ChoiceField(
        label=gettext_lazy("Type de vidéo"), required=False,
        choices=[("", gettext_lazy("À définir ensemble"))] + [(key, label) for key, label, *_ in VIDEO_FORMATS],
    )
    plan = forms.ChoiceField(
        label=gettext_lazy("Formule"),
        choices=[("", gettext_lazy("Sur mesure"))] + [(key, label) for key, label, *_ in PACKS],
        required=False,
    )
    goal = forms.CharField(
        label=gettext_lazy("Objectif, public et canal"),
        max_length=500,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    reference = forms.URLField(label=gettext_lazy("Lien vers l’offre (facultatif)"), required=False, max_length=500)


def _oasis_case():
    business = BusinessProfile.publicly_visible().filter(public_slug=OASIS_SLUG).first()
    offers = list(business.catalog_items.filter(is_active=True).values_list("pk", "title")) if business else []
    english = get_language() == "en"
    visuals = []
    for filename, keyword, french_title, english_title, height in OASIS_VISUALS:
        offer_id = next((pk for pk, title in offers if keyword in title.casefold()), None)
        visuals.append({
            "image": f"img/oasis-lounge/{filename}.webp",
            "title": english_title if english else french_title,
            "height": height,
            "url": offer_path(business.public_slug, offer_id) if offer_id is not None else "",
        })
    return {
        "visuals": visuals,
        "profile_url": business.get_absolute_url() if business else "",
    }


@require_http_methods(["GET", "HEAD", "POST"])
def video_ads_landing(request):
    demo_ref = (request.POST.get("demo_ref") or request.GET.get("demo_ref", ""))[:256]
    selected_format = request.GET.get("format", "")
    if selected_format not in {key for key, *_ in VIDEO_FORMATS}:
        selected_format = ""
    brief = VideoBriefForm(
        request.POST if request.method == "POST" else None,
        initial={"video_format": selected_format},
    )
    if request.method == "POST" and brief.is_valid():
        data = brief.cleaned_data
        plan = dict(brief.fields["plan"].choices)[data["plan"]]
        message = [
            _("Bonjour E-Shelle, je souhaite un devis pour des vidéos publicitaires."),
            _("Formule : %(plan)s") % {"plan": plan},
            _("Produit ou service : %(offer)s") % data,
            _("Objectif, public et canal : %(goal)s") % data,
        ]
        if data["video_format"]:
            format_name = dict(brief.fields["video_format"].choices)[data["video_format"]]
            message.append(_("Type de vidéo : %(format)s") % {"format": format_name})
        if data["reference"]:
            message.append(_("Lien : %(reference)s") % data)
        number = support_whatsapp_number()
        reference = record_demo_completion(demo_ref, Action.VIDEO_BRIEF, whatsapp_number=number)
        return redirect(whatsapp_url(with_demo_reference("\n".join(message), reference), number))

    packs = [
        {
            "key": key,
            "name": label,
            "total": total,
            "per_format": total // 2,
            "weekly": total // 4,
            "xaf": amount,
            "eur": (Decimal(amount) / XAF_PER_EUR).quantize(Decimal("0.01")),
            "description": description,
            "quote_url": whatsapp_url(
                _("Bonjour E-Shelle, je souhaite un devis pour le pack %(plan)s de %(total)s vidéos par mois.")
                % {"plan": label, "total": total},
            ),
        }
        for key, label, total, amount, description in PACKS
    ]
    portfolio = video_ads_portfolio()
    featured = HomeAdSlide.featured_demo(HomeAdSlide.FeaturedPage.VIDEO_ADS) or portfolio.first()
    videos = list(portfolio.exclude(pk=featured.pk)[:5]) if featured else []
    page_url = reverse("video_ads_landing")
    tracking = {"demo_ref": demo_ref} if demo_ref else {}
    formats = [
        {"key": key, "title": label, "duration": duration, "image": image, "description": description,
         "brief_url": f"{page_url}?{urlencode({'format': key, **tracking})}#brief-video"}
        for key, label, duration, image, description in VIDEO_FORMATS
    ]
    cover_url = static(STUDIO_COVER)
    return render(request, "business/video_ads_landing.html", {
        "brief": brief,
        "packs": packs,
        "videos": videos,
        "featured_demo": featured,
        "demo_ref": demo_ref,
        "formats": formats,
        "oasis_case": _oasis_case(),
        "share_image": request.build_absolute_uri(featured.image.url if featured and featured.image else cover_url),
    })
