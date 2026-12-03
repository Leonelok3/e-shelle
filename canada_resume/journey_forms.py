from django import forms
from django.utils import timezone

from .journey import SKILLS
from .models import ImmigrationJourney


class JourneyForm(forms.ModelForm):
    class Meta:
        model = ImmigrationJourney
        fields = ['goal', 'exam', 'working_level', 'target_level', 'daily_minutes', 'target_date']
        widgets = {'target_date': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'})}
        labels = {'goal': 'Mon objectif', 'exam': 'Le test que je prépare',
                  'working_level': 'Mon niveau de travail actuel', 'target_level': 'Le niveau que je souhaite travailler',
                  'daily_minutes': 'Le temps que je peux consacrer chaque jour',
                  'target_date': 'Date de mon examen ou de ma prochaine échéance (facultatif)'}
        help_texts = {'working_level': 'Vous pourrez faire le bilan de départ pour choisir un point de départ adapté.'}

    def clean(self):
        data = super().clean()
        levels = [item[0] for item in ImmigrationJourney.LEVELS]
        if data.get('target_level') in levels and data.get('working_level') in levels:
            if levels.index(data['target_level']) < levels.index(data['working_level']):
                self.add_error('target_level', 'Choisissez votre niveau actuel ou un niveau supérieur.')
        return data


class ExamResultsForm(forms.Form):
    date = forms.DateField(label="Date du test", widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for skill, label in SKILLS.items():
            self.fields[skill] = forms.IntegerField(label=label, min_value=0, max_value=999)

    def clean_date(self):
        date = self.cleaned_data["date"]
        if date > timezone.localdate():
            raise forms.ValidationError("Saisissez la date passée figurant sur votre attestation.")
        return date
