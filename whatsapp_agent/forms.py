from django import forms
from django.utils.translation import gettext_lazy as _

from business.models import BusinessProfile

from .models import Campagne
from .meta_templates import TemplateError, validate_selection
from whatsapp_commerce.campaigns import validate_business_campaign_template
from whatsapp_commerce.onboarding import MetaOnboardingError


class TemplateSelectionForm(forms.Form):
    meta_template = forms.CharField(required=False, max_length=540)
    meta_params = forms.JSONField(required=False)

    def __init__(self, *args, business=None, **kwargs):
        self.business = business
        super().__init__(*args, **kwargs)

    def clean(self):
        data = super().clean()
        key = data.get('meta_template', '')
        if key and 'meta_params' not in self.errors:
            if self.business:
                name, separator, language = key.partition("|")
                if not separator:
                    raise forms.ValidationError(_("Selectionne un modele et une langue valides."))
                try:
                    _connection, template = validate_business_campaign_template(
                        self.business,
                        name,
                        language,
                        data.get("meta_params") or [],
                    )
                    data["selected"] = template
                except MetaOnboardingError as exc:
                    raise forms.ValidationError(str(exc))
            else:
                try:
                    data['selected'] = validate_selection(key, data.get('meta_params') or [])
                except TemplateError as exc:
                    raise forms.ValidationError(str(exc))
        return data

    def apply(self, campaign):
        selected = self.cleaned_data.get('selected')
        campaign.template_meta_name = selected['name'] if selected else ''
        campaign.template_meta_language = selected['language'] if selected else ''
        campaign.template_meta_preview = selected['body'] if selected else ''
        campaign.template_meta_params = (self.cleaned_data.get('meta_params') or []) if selected else []


class CampagneForm(forms.ModelForm):
    """Formulaire de creation et edition de campagne WhatsApp."""

    consent_type = forms.ChoiceField(
        choices=Campagne.CONSENT_TYPES,
        initial=Campagne.CONSENT_MARKETING,
        required=False,
        label=Campagne._meta.get_field("consent_type").verbose_name,
        widget=forms.Select(attrs={"class": "wa-input"}),
    )
    business = forms.ModelChoiceField(
        queryset=BusinessProfile.objects.none(),
        required=False,
        label=_("Pour quel business ?"),
        widget=forms.Select(attrs={"class": "wa-input"}),
    )

    def __init__(self, *args, business_queryset=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["business"].queryset = business_queryset if business_queryset is not None else BusinessProfile.objects.none()
        self.fields['message_template'].required = False

    def clean(self):
        data = super().clean()
        if not data.get("consent_type"):
            data["consent_type"] = Campagne.CONSENT_MARKETING
        if not data.get('message_template') and not self.data.get('meta_template'):
            self.add_error('message_template', 'Renseigne un message ou selectionne un modele Meta.')
        return data

    class Meta:
        model = Campagne
        labels = {
            "nom": _("Nom de la campagne"),
            "filtre_role": _("Filtre par rôle"),
            "filtre_ville": _("Filtre par ville"),
            "filtre_date_inscription_depuis": _("Inscription depuis"),
            "audience_interest": _("Centre d’intérêt"),
            "message_template": _("Message à envoyer"),
        }
        fields = [
            "nom",
            "description",
            "business",
            "consent_type",
            "filtre_role",
            "filtre_ville",
            "filtre_date_inscription_depuis",
            "audience_interest",
            "message_template",
        ]
        widgets = {
            "nom": forms.TextInput(attrs={"class": "wa-input", "placeholder": _("Promotion week-end")}),
            "description": forms.Textarea(attrs={"class": "wa-input", "rows": 3}),
            "consent_type": forms.Select(attrs={"class": "wa-input"}),
            "filtre_role": forms.TextInput(attrs={"class": "wa-input", "placeholder": _("vendeur, acheteur, premium ou tous")}),
            "filtre_ville": forms.TextInput(attrs={"class": "wa-input", "placeholder": "Douala, Yaounde..."}),
            "filtre_date_inscription_depuis": forms.DateInput(attrs={"class": "wa-input", "type": "date"}),
            "audience_interest": forms.TextInput(attrs={"class": "wa-input", "placeholder": _("restaurant, poulet braisé...")}),
            "message_template": forms.Textarea(
                attrs={
                    "class": "wa-input",
                    "rows": 8,
                    "placeholder": "Bonjour {{prenom}}, decouvrez nos offres E-Shelle...",
                    "data-message-input": "true",
                }
            ),
        }
