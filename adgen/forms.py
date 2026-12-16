"""
AdGen — Formulaires
"""
from django import forms

from .models import AdCampaign


class CampaignForm(forms.ModelForm):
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
        ]
        widgets = {
            "nom_produit": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Ex. Préparation au TCF Canada",
            }),
            "description": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 4,
                "placeholder": "À qui s’adresse votre offre ? Décrivez le bénéfice, ce qui est inclus et comment en profiter.",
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
                "placeholder": "Ex. Première séance offerte",
            }),
            "cible": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Ex: +237 699 99 99 99",
            }),
        }
        labels = {
            "nom_produit": "Produit ou service",
            "description": "Description de l’offre",
            "photo_produit": "Photo principale du produit",
            "photo_produit_2": "Photo secondaire du produit",
            "photo_produit_3": "Troisième photo du produit",
            "prix":        "Prix de vente",
            "ancien_prix": "Accroche (facultatif)",
            "cible":       "Numéro WhatsApp",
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
