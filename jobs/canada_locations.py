"""City centres from GeoNames (https://www.geonames.org/), CC BY 4.0."""
import csv
from functools import lru_cache
from math import asin, cos, radians, sin, sqrt
from pathlib import Path
from unicodedata import normalize

PROVINCES = {
    "AB": ("Alberta",), "BC": ("Colombie-Britannique", "British Columbia"),
    "MB": ("Manitoba",), "NB": ("Nouveau-Brunswick", "New Brunswick"),
    "NL": ("Terre-Neuve-et-Labrador", "Newfoundland and Labrador"),
    "NS": ("Nouvelle-Écosse", "Nova Scotia"), "ON": ("Ontario",),
    "PE": ("Île-du-Prince-Édouard", "Prince Edward Island"),
    "QC": ("Québec", "Quebec"), "SK": ("Saskatchewan",), "YT": ("Yukon",),
    "NT": ("Territoires du Nord-Ouest", "Northwest Territories"), "NU": ("Nunavut",),
}


def key(value):
    plain = normalize("NFKD", value.casefold()).encode("ascii", "ignore").decode()
    return " ".join(plain.replace("-", " ").split())


@lru_cache(maxsize=1)
def city_centres():
    centres = {}
    with Path(__file__).with_name("canada_city_centres.csv").open(encoding="utf-8") as source:
        for row in csv.DictReader(source):
            centres.setdefault((key(row["city"]), row["province"]), (float(row["lat"]), float(row["lng"])))
    return centres


def province_code(value):
    return next((code for code, names in PROVINCES.items() if key(value) in {key(code), *(key(name) for name in names)}), "")


def city_centre(city, province):
    name = key(city)
    name = {"quebec city": "quebec", "city of quebec": "quebec"}.get(name, name)
    return city_centres().get((name, province_code(province)))


def distance_km(start, destination):
    lat1, lon1 = map(radians, start)
    lat2, lon2 = map(radians, destination)
    chord = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * asin(sqrt(min(1, chord)))
