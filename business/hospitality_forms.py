from django import forms
from django.utils import timezone

from core.whatsapp import public_whatsapp_number

from .hospitality_models import HospitalityProfile, StayCalendarBlock, StayRequest, StayUnit


class HospitalityProfileForm(forms.ModelForm):
    class Meta:
        model = HospitalityProfile
        fields = ["kind", "enabled"]
        labels = {"kind": "Type d’établissement", "enabled": "Accepter les demandes de séjour sur ma fiche"}


class StayUnitForm(forms.ModelForm):
    nightly_rate = forms.IntegerField(label="Prix indicatif par nuit (FCFA)", min_value=1, max_value=100_000_000)
    capacity = forms.IntegerField(label="Voyageurs maximum", min_value=1, max_value=100)
    photo = forms.ImageField(label="Photo", required=False)

    class Meta:
        model = StayUnit
        fields = ["name", "description", "photo", "nightly_rate", "capacity", "active"]
        labels = {"name": "Nom de la chambre ou du logement", "active": "Visible pour les voyageurs"}

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        if photo and getattr(photo, "content_type", None):
            image = photo.image
            if photo.size > 8 * 1024 * 1024 or image.format not in {"JPEG", "PNG", "WEBP"}:
                raise forms.ValidationError("Choisis une photo JPG, PNG ou WebP de 8 Mo maximum.")
        return photo


class DateRangeForm(forms.Form):
    arrival = forms.DateField(label="Arrivée", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    departure = forms.DateField(label="Départ", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))

    def clean(self):
        cleaned = super().clean()
        arrival, departure = cleaned.get("arrival"), cleaned.get("departure")
        if arrival and departure and departure <= arrival:
            self.add_error("departure", "Le départ doit être après l’arrivée.")
        return cleaned


class StayRequestForm(DateRangeForm):
    unit = forms.ModelChoiceField(queryset=StayUnit.objects.none(), label="Chambre ou logement")
    guests = forms.IntegerField(label="Voyageurs", min_value=1, max_value=100)
    guest_name = forms.CharField(label="Ton nom", max_length=120, widget=forms.TextInput(attrs={"autocomplete": "name"}))
    guest_phone = forms.CharField(label="Ton numéro WhatsApp", max_length=28, widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel"}))
    submission = forms.CharField(widget=forms.HiddenInput)

    def __init__(self, *args, profile, **kwargs):
        super().__init__(*args, **kwargs)
        self.profile = profile
        self.fields["unit"].queryset = profile.units.filter(active=True)
        self.order_fields(["unit", "arrival", "departure", "guests", "guest_name", "guest_phone", "submission"])

    def clean_guest_phone(self):
        phone = public_whatsapp_number(self.cleaned_data["guest_phone"], self.profile.business.country)
        if not phone:
            raise forms.ValidationError("Saisis un numéro valide avec l’indicatif du pays.")
        return f"+{phone}"

    def clean_arrival(self):
        arrival = self.cleaned_data["arrival"]
        if arrival < timezone.localdate():
            raise forms.ValidationError("L’arrivée doit être aujourd’hui ou plus tard.")
        return arrival

    def clean(self):
        cleaned = super().clean()
        unit, guests = cleaned.get("unit"), cleaned.get("guests")
        if unit and guests and guests > unit.capacity:
            self.add_error("guests", f"Cette chambre ou ce logement peut accueillir {unit.capacity} personne(s).")
        return cleaned


class HospitalityDemoForm(DateRangeForm):
    unit = forms.ChoiceField(label="Hébergement", choices=[("Chambre double", "Chambre double"), ("Studio meublé", "Studio meublé")])
    guests = forms.IntegerField(label="Voyageurs", min_value=1, max_value=2, initial=2)


class StayDecisionForm(forms.Form):
    status = forms.ChoiceField(label="État", choices=StayRequest.Status.choices)
    quoted_total = forms.IntegerField(label="Total du séjour (FCFA)", min_value=0, max_value=100_000_000, required=False)
    deposit_amount = forms.IntegerField(label="Acompte (FCFA)", min_value=0, max_value=100_000_000, required=False)

    def clean(self):
        cleaned = super().clean()
        total, deposit = cleaned.get("quoted_total") or 0, cleaned.get("deposit_amount") or 0
        if cleaned.get("status") in {StayRequest.Status.OFFER, StayRequest.Status.CONFIRMED} and total <= 0:
            self.add_error("quoted_total", "Indique le prix total convenu pour le séjour.")
        if deposit > total:
            self.add_error("deposit_amount", "L’acompte doit être inférieur ou égal au total.")
        if cleaned.get("status") == StayRequest.Status.NEW and deposit:
            self.add_error("deposit_amount", "Prépare d’abord une offre pour demander un acompte.")
        return cleaned


class CalendarBlockForm(DateRangeForm):
    pass


class CalendarImportForm(forms.Form):
    source = forms.CharField(label="Nom du calendrier source", max_length=60)
    calendar_file = forms.FileField(label="Fichier iCalendar (.ics)", widget=forms.ClearableFileInput(attrs={"accept": ".ics,text/calendar"}))

    def clean_source(self):
        return self.cleaned_data["source"].strip().casefold()

    def clean_calendar_file(self):
        upload = self.cleaned_data["calendar_file"]
        if upload.size > 256 * 1024:
            raise forms.ValidationError("Le fichier doit faire au maximum 256 Ko.")
        return upload
