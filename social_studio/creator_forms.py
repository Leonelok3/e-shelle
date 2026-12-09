from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.utils import timezone
from django.utils.translation import get_language

from .creator_ai import SCENE_FIELDS, SCRIPT_FIELDS, clean_scenes
from .models import Channel, CreatorBrand, CreatorContent, CreatorResult


def tr(french, english):
    return english if (get_language() or "fr").startswith("en") else french


def format_choices():
    return [("face", tr("Face caméra", "To camera")), ("hybrid", tr("Hybride", "Hybrid")),
            ("faceless", tr("Sans visage", "Faceless"))]


class BrandForm(forms.ModelForm):
    class Meta:
        model = CreatorBrand
        exclude = ["membership"]
        widgets = {"examples": forms.Textarea(attrs={"rows": 3}), "exclusions": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        labels = {
            "niche": ("Niche", "Niche"), "audience": ("Audience", "Audience"),
            "language": ("Langue des contenus", "Content language"), "tone": ("Ton", "Tone"),
            "examples": ("Exemples de ton et de style", "Tone and style examples"),
            "exclusions": ("Sujets à éviter", "Topics to avoid"),
            "channel": ("Réseau", "Network"), "format": ("Format", "Format"),
        }
        for field, labels_pair in labels.items():
            self.fields[field].label = tr(*labels_pair)
        self.fields["format"].choices = format_choices()


class SeriesForm(forms.Form):
    title = forms.CharField(max_length=140)
    brief = forms.CharField(max_length=2500, widget=forms.Textarea(attrs={"rows": 5}))
    minutes = forms.IntegerField(min_value=15, max_value=600, initial=90)
    starts_on = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    apply_coach = forms.BooleanField(required=False)

    def __init__(self, *args, brand, coach=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["title"].label = tr("Titre de la série", "Series title")
        self.fields["brief"].label = tr("Idée ou brief client", "Idea or client brief")
        self.fields["minutes"].label = tr("Temps total de production (minutes)", "Total production time (minutes)")
        self.fields["starts_on"].label = tr("Début du calendrier proposé", "Start of the proposed calendar")
        self.fields["starts_on"].initial = timezone.localdate()
        self.fields["channel"] = forms.ChoiceField(choices=Channel.choices, label=tr("Réseau", "Network"))
        self.fields["format"] = forms.ChoiceField(choices=format_choices(), label=tr("Format", "Format"))
        self.fields["channel"].initial = brand.channel
        self.fields["format"].initial = brand.format
        if coach:
            self.fields["apply_coach"].label = tr("Tester ce changement", "Test this change") + " — " + coach
        else:
            self.fields.pop("apply_coach")

    def clean_starts_on(self):
        value = self.cleaned_data["starts_on"]
        if not 2000 <= value.year <= 2100:
            raise ValidationError(tr("Choisis une date entre 2000 et 2100.", "Choose a date between 2000 and 2100."))
        return value


class ContentForm(forms.ModelForm):
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)

    class Meta:
        model = CreatorContent
        fields = ["title", "objective", "hook", "cta", "format", "revision"]
        widgets = {"hook": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        labels = {
            "title": ("Titre", "Title"), "objective": ("Objectif", "Objective"),
            "hook": ("Accroche", "Hook"), "cta": ("Appel à l’action", "Call to action"),
            "format": ("Mode de tournage", "Filming mode"),
            "spoken": ("Script parlé", "Spoken script"), "caption": ("Légende", "Caption"),
            "edit": ("Plan de montage", "Editing plan"), "script_cta": ("Appel à l’action du script", "Script CTA"),
            "seconds": ("Durée (secondes)", "Duration (seconds)"), "visual": ("Visuel", "Visual"),
            "overlay": ("Texte à l’écran", "On-screen text"), "prompt": ("Prompt vidéo pour CapCut", "Video prompt for CapCut"),
        }
        for key in self.Meta.fields[:-1]:
            self.fields[key].label = tr(*labels[key])
        self.fields["format"].choices = format_choices()
        self.scenes = []
        script = self.instance.script
        if script:
            for key, limit in SCRIPT_FIELDS.items():
                field = "script_cta" if key == "cta" else key
                self.fields[field] = forms.CharField(
                    label=tr(*labels[field]), initial=script[key], max_length=limit,
                    widget=forms.Textarea(attrs={"rows": 3}),
                )
            offset = 0
            for index, scene in enumerate(script["scenes"]):
                field = f"seconds_{index}"
                self.fields[field] = forms.IntegerField(label=tr(*labels["seconds"]), min_value=1, max_value=120,
                                                       initial=scene["seconds"])
                fields = [self[field]]
                for key, limit in SCENE_FIELDS.items():
                    field = f"{key}_{index}"
                    self.fields[field] = forms.CharField(label=tr(*labels[key]), max_length=limit, initial=scene[key],
                                                        required=key == "visual")
                    fields.append(self[field])
                self.scenes.append((offset, offset + scene["seconds"], fields))
                offset += scene["seconds"]
        scene_fields = {field.name for _, _, fields in self.scenes for field in fields}
        self.main_fields = [self[key] for key in self.fields if key not in scene_fields and key != "revision"]

    def clean(self):
        data = super().clean()
        if self.scenes and not self.errors:
            scenes = [{key: data[f"{key}_{index}"] for key in ("seconds", *SCENE_FIELDS)}
                      for index in range(len(self.scenes))]
            try:
                data["script"] = {
                    **{key: data["script_cta" if key == "cta" else key] for key in SCRIPT_FIELDS},
                    "scenes": clean_scenes(scenes, ai=False),
                }
            except ValueError as error:
                raise ValidationError(tr("Le découpage doit durer au maximum 180 secondes.",
                                         "The shot plan must be 180 seconds or shorter.")) from error
        return data


class ResultForm(forms.ModelForm):
    class Meta:
        model = CreatorResult
        fields = ["days_observed", "views", "retention", "clicks", "inquiries"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        labels = {
            "days_observed": ("Fenêtre depuis la publication (jours)", "Window since publication (days)"),
            "views": ("Vues saisies", "Reported views"), "retention": ("Rétention moyenne (%)", "Average retention (%)"),
            "clicks": ("Clics saisis", "Reported clicks"), "inquiries": ("Demandes reçues", "Reported inquiries"),
        }
        for key, field in self.fields.items():
            field.label = tr(*labels[key])
        self.fields["days_observed"].min_value = 1
        self.fields["days_observed"].max_value = 90
        self.fields["days_observed"].validators += [MinValueValidator(1), MaxValueValidator(90)]
        self.fields["retention"].validators += [MinValueValidator(0), MaxValueValidator(100)]
