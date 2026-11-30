from decimal import Decimal

from django import forms
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _, gettext_lazy
from django.views.decorators.http import require_http_methods

from core.whatsapp import support_whatsapp_number, whatsapp_url

from .demo_tracking import Action, record_demo_completion, video_ads_portfolio, with_demo_reference
from .models import HomeAdSlide


PACKS = (
    ("essentiel", gettext_lazy("Essentiel"), 4, 35000, gettext_lazy("Pour mettre une offre en avant régulièrement.")),
    ("croissance", gettext_lazy("Croissance"), 8, 60000, gettext_lazy("Pour varier les angles autour de plusieurs offres.")),
    ("premium", gettext_lazy("Premium"), 12, 90000, gettext_lazy("Pour alimenter plusieurs campagnes chaque mois.")),
)
XAF_PER_EUR = Decimal("655.957")


class VideoBriefForm(forms.Form):
    offer = forms.CharField(label=gettext_lazy("Produit ou service"), max_length=150)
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


@require_http_methods(["GET", "HEAD", "POST"])
def video_ads_landing(request):
    brief = VideoBriefForm(request.POST if request.method == "POST" else None)
    demo_ref = (request.POST.get("demo_ref") or request.GET.get("demo_ref", ""))[:256]
    if request.method == "POST" and brief.is_valid():
        data = brief.cleaned_data
        plan = dict(brief.fields["plan"].choices)[data["plan"]]
        message = [
            _("Bonjour E-Shelle, je souhaite un devis pour des vidéos publicitaires."),
            _("Formule : %(plan)s") % {"plan": plan},
            _("Produit ou service : %(offer)s") % data,
            _("Objectif, public et canal : %(goal)s") % data,
        ]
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
    return render(request, "business/video_ads_landing.html", {
        "brief": brief,
        "packs": packs,
        "videos": videos,
        "featured_demo": featured,
        "demo_ref": demo_ref,
        "share_image": request.build_absolute_uri(featured.image.url) if featured and featured.image else "",
    })
