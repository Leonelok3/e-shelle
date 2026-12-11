from django import forms
from django.utils.translation import gettext_lazy as _
from django.core.validators import URLValidator
from django.utils import timezone

from adgen.models import AdCampaign
from business.models import BusinessProfile
from facebook_agent.models import FacebookPageConfig
from adgen.services.studio_offers import owned_offers

from .models import Channel, EditorialBrief, SocialPost, Stage
from .offers import find_offer, public_url
from .opportunities import check_opportunity


http_url = URLValidator(schemes=["http", "https"])
LOCAL_DATETIME = "%Y-%m-%dT%H:%M"


class BriefForm(forms.ModelForm):
    offer = forms.ChoiceField(label=_("Partir d’une offre publiée"), required=False)
    channels = forms.MultipleChoiceField(
        label=_("Canaux à préparer"), choices=Channel.choices, required=False, widget=forms.CheckboxSelectMultiple,
    )
    message = forms.CharField(
        label=_("Informations à communiquer"), max_length=5000, required=False, widget=forms.Textarea(attrs={"rows": 5}),
    )
    target_url = forms.URLField(
        label=_("Lien de destination"), max_length=500, required=False, validators=[http_url], assume_scheme="https",
    )

    class Meta:
        model = EditorialBrief
        fields = ("title", "objective", "audience", "message", "call_to_action", "target_url", "business", "adgen_campaign")
        labels = {
            "title": _("Titre du brief"),
            "objective": _("Objectif"),
            "audience": _("Public visé"),
            "call_to_action": _("Appel à l’action"),
            "business": _("Fiche professionnelle"),
            "adgen_campaign": _("Campagne AdGen"),
        }

    def __init__(self, *args, owner, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["business"].queryset = BusinessProfile.objects.filter(owner=owner).order_by("name")
        self.fields["adgen_campaign"].queryset = AdCampaign.objects.filter(user=owner).order_by("-created_at")
        self.owner = owner
        self.selected_offer = None
        if self.instance.pk:
            self.fields.pop("channels")
            self.fields.pop("offer")
            if self.instance.offer_id:
                self.fields["business"].disabled = True
                self.fields["target_url"].disabled = True
        else:
            self.fields["offer"].choices = [("", _("Créer un brief libre"))] + [
                (offer.key, f"{offer.title} · {offer.price} · {offer.business.display_name}")
                for offer in owned_offers(owner, limit=None)
            ]
            self.fields["title"].required = False
            self.order_fields(("offer", "title"))

    def clean(self):
        data = super().clean()
        if data.get("offer"):
            offer = find_offer(self.owner, data["offer"])
            if not offer:
                self.add_error("offer", _("Cette offre n’est plus disponible. Sélectionne une offre publiée."))
            else:
                self.selected_offer = offer
                data["business"] = offer.business
                data["target_url"] = public_url(offer.path)
                data["title"] = data.get("title") or offer.title[:160]
                data["message"] = data.get("message") or offer.description[:5000]
        if not data.get("title"):
            self.add_error("title", _("Renseigne un titre ou sélectionne une offre publiée."))
        return data


class ChannelsForm(forms.Form):
    channels = forms.MultipleChoiceField(
        label=_("Canaux à ajouter"), choices=Channel.choices, widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, existing, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["channels"].choices = [(key, label) for key, label in Channel.choices if key not in existing]


class PostForm(forms.ModelForm):
    body = forms.CharField(label=_("Texte de la publication"), max_length=20000, widget=forms.Textarea(attrs={"rows": 12}))
    media_url = forms.URLField(
        label=_("Lien du visuel ou de la vidéo"), max_length=500, required=False,
        validators=[http_url], assume_scheme="https",
    )
    stage = forms.ChoiceField(label=_("État éditorial"), choices=[(value, label) for value, label in Stage.choices if value != Stage.PUBLISHED])
    scheduled_at = forms.DateTimeField(
        label=_("Date et heure prévues"), required=False, input_formats=[LOCAL_DATETIME],
        widget=forms.DateTimeInput(format=LOCAL_DATETIME, attrs={"type": "datetime-local"}),
    )
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    confirm_price = forms.BooleanField(label=_("J’ai vérifié le prix dans le texte et le visuel"), required=False)
    expected_offer_price = forms.CharField(required=False, widget=forms.HiddenInput)

    class Meta:
        model = SocialPost
        fields = ("body", "media_url", "stage", "scheduled_at", "revision")

    def __init__(self, *args, offer=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.offer = offer
        if not offer or offer.price == self.instance.reviewed_price:
            self.fields.pop("confirm_price")
            self.fields.pop("expected_offer_price")
        else:
            self.initial["expected_offer_price"] = offer.price

    def clean(self):
        data = super().clean()
        date = data.get("scheduled_at")
        if data.get("stage") == Stage.PLANNED and not date:
            self.add_error("scheduled_at", "Choisissez une date pour placer la publication dans le calendrier.")
        if date and date != self.instance.scheduled_at and date < timezone.now() and data.get("stage") == Stage.PLANNED:
            self.add_error("scheduled_at", "Choisissez une date future.")
        if self.instance.brief.offer_id and data.get("stage") in (Stage.READY, Stage.PLANNED):
            if not self.offer:
                self.add_error("stage", "L’offre doit être publiée pour valider ce contenu.")
            elif warning := check_opportunity(self.offer, self.instance.brief.opportunity, date if data["stage"] == Stage.PLANNED else None):
                self.add_error("stage", warning)
            elif "confirm_price" in self.fields and (
                not data.get("confirm_price") or data.get("expected_offer_price") != self.offer.price
            ):
                self.add_error("confirm_price", "Confirme le prix actuel après avoir relu ton contenu.")
        return data


class PublishForm(forms.Form):
    published_url = forms.URLField(
        label="Lien de la publication", max_length=500, required=True, validators=[http_url], assume_scheme="https",
    )


class FacebookDraftForm(forms.Form):
    page = forms.ModelChoiceField(label="Page Facebook", queryset=FacebookPageConfig.objects.none())

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["page"].queryset = FacebookPageConfig.objects.filter(is_active=True).only("page_name", "page_id")
