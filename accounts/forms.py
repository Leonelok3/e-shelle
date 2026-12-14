from django import forms
from django.contrib.auth.forms import AuthenticationForm

from business.locations import MarketCountryField


class ProfileCountryForm(forms.Form):
    pays = MarketCountryField(required=False, stored=True)

    def __init__(self, data, *, current, css_class, english=False):
        super().__init__(data, initial={"pays": current})
        self.fields["pays"] = MarketCountryField(
            current=current, stored=True, required=False, english=english,
            widget=forms.Select(attrs={"class": css_class, "autocomplete": "country-name"}),
        )


class LoginForm(AuthenticationForm):
    username = forms.CharField(label="Nom d'utilisateur")
    password = forms.CharField(label="Mot de passe", widget=forms.PasswordInput)
