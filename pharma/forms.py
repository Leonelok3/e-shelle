from django import forms
from django.utils import timezone

from core.whatsapp import public_whatsapp_number

from .models import DemandeDisponibilite, Medicament, Pharmacie, QuartierPharma, StockPharmacie, VillePharma


class PharmacieForm(forms.ModelForm):
    class Meta:
        model = Pharmacie
        fields = ("nom", "ville", "quartier", "adresse", "telephone", "whatsapp", "horaires", "garde", "garde_jusquau", "garde_info")
        widgets = {
            "telephone": forms.TextInput(attrs={"type": "tel"}),
            "whatsapp": forms.TextInput(attrs={"type": "tel"}),
            "garde_jusquau": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }
        help_texts = {"whatsapp": "Facultatif. Indique le numéro WhatsApp professionnel de l’officine."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["ville"].queryset = VillePharma.objects.filter(active=True)
        self.fields["quartier"].queryset = QuartierPharma.objects.filter(active=True, ville__active=True).select_related("ville")
        if self.instance.is_verified:
            for field in ("nom", "ville", "quartier", "adresse"):
                self.fields[field].disabled = True

    def clean(self):
        cleaned = super().clean()
        ville, quartier = cleaned.get("ville"), cleaned.get("quartier")
        if quartier and ville and quartier.ville_id != ville.pk:
            self.add_error("quartier", "Choisis un quartier de la ville sélectionnée.")
        if cleaned.get("garde") and {"garde", "garde_jusquau"}.intersection(self.changed_data):
            until = cleaned.get("garde_jusquau")
            if until is None or until < timezone.localdate():
                self.add_error("garde_jusquau", "Indique le dernier jour de la garde, à compter d’aujourd’hui.")
        for field in ("telephone", "whatsapp"):
            value = cleaned.get(field)
            if value:
                number = public_whatsapp_number(value, "Cameroun")
                if not number:
                    self.add_error(field, "Saisis un numéro valide avec son indicatif.")
                else:
                    cleaned[field] = f"+{number}" if field == "telephone" else number
        return cleaned


class DisponibiliteForm(forms.Form):
    telephone = forms.CharField(label="Ton numéro WhatsApp", max_length=24, widget=forms.TextInput(attrs={"autocomplete": "tel", "type": "tel"}))
    jeton = forms.CharField(widget=forms.HiddenInput)

    def clean_telephone(self):
        phone = public_whatsapp_number(self.cleaned_data["telephone"], "Cameroun")
        if not phone:
            raise forms.ValidationError("Saisis un numéro WhatsApp valide avec son indicatif.")
        return f"+{phone}"


class DemandeEtatForm(forms.Form):
    statut = forms.ChoiceField(label="État de la demande", choices=DemandeDisponibilite.Statut.choices)
    actualiser_stock = forms.BooleanField(label="Reporter ce résultat sur le stock public", required=False)

    def __init__(self, *args, demande, **kwargs):
        super().__init__(*args, **kwargs)
        if not demande.medicament_id:
            self.fields.pop("actualiser_stock")
            self.fields["statut"].choices = [
                choice for choice in DemandeDisponibilite.Statut.choices
                if choice[0] in {DemandeDisponibilite.Statut.NOUVELLE, DemandeDisponibilite.Statut.CONTACT}
            ]

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("actualiser_stock") and cleaned.get("statut") not in {
            DemandeDisponibilite.Statut.DISPONIBLE, DemandeDisponibilite.Statut.INDISPONIBLE,
        }:
            self.add_error("actualiser_stock", "Choisis un résultat de disponibilité pour actualiser le stock.")
        return cleaned


class StockForm(forms.ModelForm):
    class Meta:
        model = StockPharmacie
        fields = ("disponible", "prix")
        labels = {"disponible": "Disponibilité déclarée", "prix": "Prix indicatif en FCFA"}


class AjoutStockForm(StockForm):
    medicament = forms.ModelChoiceField(Medicament.objects.none(), label="Référence du catalogue")

    def __init__(self, *args, pharmacie, search="", **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["medicament"].queryset = Medicament.objects.filter(
            actif=True, nom__icontains=search,
        ).exclude(stocks__pharmacie=pharmacie)
        self.order_fields(["medicament", "disponible", "prix"])
