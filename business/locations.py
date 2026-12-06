import json
import unicodedata
from pathlib import Path

from django import forms
from django.db.models import Exists, OuterRef, Q
from django.utils.translation import get_language


COUNTRIES = json.loads(Path(__file__).with_name("locations.json").read_text(encoding="utf-8"))
RANKED_CITIES = json.loads(Path(__file__).with_name("location_cities.json").read_text(encoding="utf-8"))["cities"]

AFRICAN_ARAB_LEAGUE_MEMBERS = frozenset({"DJ", "DZ", "EG", "KM", "LY", "MA", "MR", "SD", "SO", "TN"})
AFRICAN_NON_UN_MEMBER_CODES = frozenset({"EH", "IO", "RE", "SH", "YT"})
PROFILE_COUNTRIES = tuple(
    country for country in COUNTRIES
    if country.get("africa") and country["code"] not in AFRICAN_ARAB_LEAGUE_MEMBERS | AFRICAN_NON_UN_MEMBER_CODES
)
PROFILE_COUNTRY_CODES = frozenset(country["code"] for country in PROFILE_COUNTRIES)


def location_key(value):
    return unicodedata.normalize("NFC", value.strip()).casefold()


def stored_country(country):
    return country.get("stored", country["fr"])


COUNTRY_ALIASES = {
    location_key(value): country
    for country in COUNTRIES
    for value in (country["code"], country["fr"], country["en"], stored_country(country))
}
LEGACY_CITIES = {
    stored_country(country): country["cities"] for country in COUNTRIES if country.get("cities")
}
CITY_SUGGESTIONS = {
    stored_country(country): RANKED_CITIES[country["code"]]
    for country in COUNTRIES if RANKED_CITIES[country["code"]]
}
DISTRICT_SUGGESTIONS = {
    country: {city: districts for city, districts in cities.items() if districts}
    for country, cities in LEGACY_CITIES.items() if any(cities.values())
}


def country_label(value):
    country = COUNTRY_ALIASES.get(location_key(value))
    language = "en" if (get_language() or "").startswith("en") else "fr"
    return country[language] if country else value


def country_code(value):
    country = COUNTRY_ALIASES.get(location_key(value))
    return country["code"] if country else value


def country_filter(value):
    country = COUNTRY_ALIASES.get(location_key(value))
    values = {value}
    if country:
        values.update((country["code"], country["fr"], country["en"], stored_country(country)))
    return Q.create([("country__iexact", name) for name in values], connector=Q.OR)


def market_country_choices(*, english=False, stored=False):
    language = "en" if english else "fr"
    return sorted(
        ((stored_country(row) if stored else row["code"], row[language]) for row in PROFILE_COUNTRIES),
        key=lambda option: location_key(option[1]),
    )


def market_country_filter(field="country", code=""):
    if code and code not in PROFILE_COUNTRY_CODES:
        return Q(pk__in=[])
    rows = (row for row in PROFILE_COUNTRIES if not code or row["code"] == code)
    values = {
        value for row in rows for value in (row["code"], row["fr"], row["en"], stored_country(row))
    }
    return Q.create([(f"{field}__iexact", value) for value in sorted(values)], connector=Q.OR)


def market_inventory(rows, code="", *, agency_field=None):
    """Native records without a Business location keep their original Cameroon market."""
    from django.contrib.contenttypes.models import ContentType

    from .models import BusinessProfile

    if code and code not in PROFILE_COUNTRY_CODES:
        return rows.none()
    linked = BusinessProfile.objects.filter(
        content_type=ContentType.objects.get_for_model(rows.model), object_id=OuterRef("pk"),
    ).exclude(country="")
    rows = rows.alias(
        has_market_location=Exists(linked),
        matches_market=Exists(linked.filter(market_country_filter(code=code))),
    )
    native = Q(matches_market=True)
    if not code or code == "CM":
        native |= Q(has_market_location=False)
    if agency_field:
        native &= Q(**{f"{agency_field}__isnull": True}) | Q(**{f"{agency_field}__country": ""})
        native |= market_country_filter(f"{agency_field}__country", code)
    return rows.filter(native)


def market_filters(request, code):
    return {
        "market_country": code if code in PROFILE_COUNTRY_CODES else "",
        "market_countries": market_country_choices(english=request.LANGUAGE_CODE == "en"),
    }


def native_city_choices(rows, code, *, english=False):
    cities = set(RANKED_CITIES.get(code, ()))
    cities.update(rows.order_by().exclude(ville="").values_list("ville", flat=True).distinct())
    return [
        ("", "All cities" if english else "Toutes les villes"),
        *((city, city) for city in sorted(cities, key=location_key)),
    ]


def directory_countries(profiles, selected=""):
    values = profiles.order_by().exclude(country="").values_list("country", flat=True).distinct()
    choices = {}
    for value in (*values, selected):
        code = country_code(value)
        if code in PROFILE_COUNTRY_CODES:
            choices[code] = country_label(code)
    return sorted(choices.items(), key=lambda choice: location_key(choice[1]))


class BusinessLocationForm(forms.Form):
    country = forms.ChoiceField(widget=forms.Select(attrs={"autocomplete": "country-name"}))
    city = forms.CharField(max_length=100, widget=forms.TextInput(attrs={
        "autocomplete": "address-level2", "aria-describedby": "business-city-help",
    }))
    district = forms.CharField(max_length=120, required=False, widget=forms.TextInput(attrs={
        "autocomplete": "address-level3", "list": "business-district-suggestions",
    }))

    def __init__(self, data=None, *, business=None, english=False):
        language = "en" if english else "fr"
        self.district_submitted = data is not None and "district" in data
        self.original = {field: getattr(business, field, "") for field in self.base_fields}
        current_country = COUNTRY_ALIASES.get(location_key(self.original["country"]))
        if current_country:
            self.original["country"] = stored_country(current_country)
        initial = self.original.copy()
        if data is not None:
            data = data.copy()
            for field, value in initial.items():
                if business is not None and field not in data:
                    data[field] = value
            country = COUNTRY_ALIASES.get(location_key(data.get("country", "")))
            if country:
                data["country"] = stored_country(country)
            if data.get("city") == "Autre" and data.get("city_custom"):
                data["city"] = data["city_custom"]
        super().__init__(data, initial=initial)
        self.fields["country"].label = "Country" if english else "Pays"
        self.fields["city"].label = "City" if english else "Ville"
        self.fields["district"].label = "Neighbourhood (optional)" if english else "Quartier (facultatif)"
        countries = {stored_country(country): country[language] for country in PROFILE_COUNTRIES}
        if initial["country"] and initial["country"] not in countries:
            countries[initial["country"]] = current_country[language] if current_country else initial["country"]
        choices = sorted(countries.items(), key=lambda item: unicodedata.normalize("NFKD", item[1].casefold()))
        self.fields["country"].choices = [("", "Select a country" if english else "Choisir un pays"), *choices]
        self.suggestions = {
            "cities": {country: CITY_SUGGESTIONS[country] for country in countries if country in CITY_SUGGESTIONS},
            "districts": {country: DISTRICT_SUGGESTIONS[country] for country in countries if country in DISTRICT_SUGGESTIONS},
        }
        if business is not None:
            # Existing incomplete profiles remain editable without guessing their location.
            for field in ("country", "city"):
                self.fields[field].required = bool(initial[field])

    def clean(self):
        values = super().clean()
        if self.errors:
            return values
        country, city = values["country"], values["city"]
        location_changed = (country, location_key(city)) != (self.original["country"], location_key(self.original["city"]))
        if location_changed:
            for field in ("country", "city"):
                if not values[field]:
                    self.add_error(field, self.fields[field].error_messages["required"])
            if self.errors:
                return values
        cities = (*CITY_SUGGESTIONS.get(country, ()), *LEGACY_CITIES.get(country, {}))
        city = next((label for label in cities if location_key(label) == location_key(city)), city)
        district = "" if location_changed and not self.district_submitted else values["district"]
        values["city"] = city
        values["district"] = next(
            (label for label in DISTRICT_SUGGESTIONS.get(country, {}).get(city, ()) if location_key(label) == location_key(district)),
            district,
        )
        return values
