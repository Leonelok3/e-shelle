"""
AdGen — Formulaires
"""
from django import forms

from business.locations import PROFILE_COUNTRY_CODES

from .models import AdCampaign, PAYS_CHOICES, VILLE_CHOICES


class CampaignForm(forms.ModelForm):
    pays = forms.ChoiceField(
        choices=[(value, label) for value, label in PAYS_CHOICES if value.upper() in PROFILE_COUNTRY_CODES],
        label="Pays cible",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    ville = forms.ChoiceField(
        choices=VILLE_CHOICES,
        required=False,
        label="Ville cible",
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    class Meta:
        model  = AdCampaign
        fields = [
            "nom_produit",
            "description",
            "photo_produit",
            "photo_produit_2",
            "photo_produit_3",
            "prix",
            "ancien_prix",
            "cible",
            "pays",
            "ville",
        ]
        widgets = {
            "nom_produit": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Ex: Huile de palme rouge naturelle",
            }),
            "description": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 4,
                "placeholder": "Décrivez votre produit : composition, avantages, comment ça marche...",
            }),
            "photo_produit": forms.ClearableFileInput(attrs={
                "class": "form-control",
                "accept": "image/*",
            }),
            "photo_produit_2": forms.ClearableFileInput(attrs={
                "class": "form-control",
                "accept": "image/*",
            }),
            "photo_produit_3": forms.ClearableFileInput(attrs={
                "class": "form-control",
                "accept": "image/*",
            }),
            "prix": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Ex: 2500 FCFA",
            }),
            "ancien_prix": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Ex: Livraison Gratuite, Promo -50%, Satisfait ou Remboursé",
            }),
            "cible": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Ex: +237 699 99 99 99",
            }),
            "pays": forms.Select(attrs={"class": "form-select"}),
            "ville": forms.Select(attrs={"class": "form-select"}),
        }
        labels = {
            "nom_produit": "Nom du produit",
            "description": "Description du produit",
            "photo_produit": "Photo principale du produit",
            "photo_produit_2": "Photo secondaire du produit",
            "photo_produit_3": "Troisième photo du produit",
            "prix":        "Prix de vente",
            "ancien_prix": "Avantage / Accroche secondaire (facultatif)",
            "cible":       "Numéro WhatsApp",
            "pays":        "Pays cible",
            "ville":       "Ville cible",
        }

    def clean_nom_produit(self):
        val = self.cleaned_data.get("nom_produit", "").strip()
        if len(val) < 3:
            raise forms.ValidationError("Le nom du produit doit faire au moins 3 caractères.")
        return val

    def clean_description(self):
        val = self.cleaned_data.get("description", "").strip()
        if len(val) < 20:
            raise forms.ValidationError("La description doit faire au moins 20 caractères.")
        if len(val) > 2000:
            raise forms.ValidationError("Limitez la description à 2 000 caractères.")
        # Sécurité : on retire les balises HTML
        import html
        return html.escape(val)

    def clean(self):
        data = super().clean()
        for name in ("photo_produit", "photo_produit_2", "photo_produit_3"):
            photo = data.get(name)
            if photo and getattr(photo, "size", 0) > 8 * 1024 * 1024:
                self.add_error(name, "Chaque photo doit peser moins de 8 Mo.")
        return data

    def clean_prix(self):
        val = self.cleaned_data.get("prix", "").strip()
        if not val:
            raise forms.ValidationError("Le prix est obligatoire.")
        return val
