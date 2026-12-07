"""Check the public pages, protected entry points and release assets."""
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlparse

import requests


ORIGIN = "https://e-shelle.com"
REMOVED_BRAND = "immigration97"
CANADA_FOOTER_LINK = '<a class="canada-footer-brand" href="/canada/">E-Shelle Canada</a>'
CANADA_FOOTER_PATHS = {"/canada/", "/prep/fr/tcf/", "/jobs/canada/"}
CANADA_NAVIGATION_CSS = "css/canada-navigation.css"
BRAND_ACCENT_CSS = "css/es-brand-accent.css"
HOME_CSS = "css/es-home.css"
NEWS_CSS = "css/es-morning-news.css"
DIRECTORY_CSS = "css/es-provider-directory.css"
DIGITAL_CSS = "css/es-digital.css"
ADGEN_CSS = "css/es-adgen.css"
BUSINESS_LOCATION_JS = "js/business-location.js"
PROFILE_TRANSLATION_JS = "js/business-profile-translation.js"
SOCIAL_PROFILES = (
    "facebook.com/profile.php?id=61592929354034",
    "instagram.com/e.shelleltd/",
    "youtube.com/@e-shellecom",
    "tiktok.com/@eshelle.com",
    "linkedin.com/company/144596949/",
    "x.com/eshelleja7",
)
RELEASE = sys.argv[1]


class StylesheetLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = set()

    def handle_starttag(self, tag, attrs):
        if tag == "link":
            attributes = dict(attrs)
            if "stylesheet" in (attributes.get("rel") or "").split():
                self.paths.add(urlparse(attributes.get("href") or "").path)


def fetch(path, *, allow_redirects=True, language="fr"):
    return requests.get(
        ORIGIN + path,
        params={"release": RELEASE},
        headers={"Accept-Language": language},
        allow_redirects=allow_redirects,
        timeout=30,
    )


for path in (
    "/canada/",
    "/prep/fr/tcf/",
    "/canada/pass/",
    "/accounts/login/?next=/canada/parcours/",
    "/jobs/canada/",
):
    response = fetch(path)
    response.raise_for_status()
    assert urlparse(response.url).hostname == "e-shelle.com", path
    assert "e-shelle canada" in response.text.lower(), path
    assert REMOVED_BRAND not in response.text.lower(), path
    if path in CANADA_FOOTER_PATHS:
        assert response.text.count(CANADA_FOOTER_LINK) == 1, path
        assert "canada-footer-logo" not in response.text, path
    print("OK", path)

for path in ("/", "/tarifs/"):
    response = fetch(path)
    response.raise_for_status()
    assert all(profile in response.text for profile in SOCIAL_PROFILES), path
    print("OK footer", path)
    if path == "/":
        assert "Fais découvrir ton entreprise en ligne" in response.text, path
        stylesheets = StylesheetLinks()
        stylesheets.feed(response.text)
        for asset in (HOME_CSS, BRAND_ACCENT_CSS):
            assert f"/static/{asset}" in stylesheets.paths, f"Feuille de style absente de l’accueil : {asset}"
        assert "data-home-journey" in response.text and 'href="/actualites/"' in response.text, path
        assert "/accounts/register/?next=/business/onboarding/?plan=free" in unquote(response.text), path

response = fetch("/", language="en")
response.raise_for_status()
assert "Showcase your business online" in response.text, "Accueil anglais"
print("OK accueil FR/EN")

for language, heading in (("fr", "Actualités IA et business"), ("en", "AI and business news")):
    response = fetch("/actualites/", language=language)
    response.raise_for_status()
    assert f"<h1>{heading}</h1>" in response.text and NEWS_CSS in response.text, "Actualités " + language
    print("OK actualités", language)

response = fetch("/business/recherche-assistee/")
response.raise_for_status()
assert 'id="id_question"' in response.text, "Recherche assistée"
print("OK recherche assistée")

response = fetch("/business/prestataires/")
response.raise_for_status()
assert DIRECTORY_CSS in response.text, "Annuaire des prestataires"
print("OK annuaire des prestataires")

for path, heading_id in (("/boutique/", "digital-catalogue-title"), ("/formations/", "digital-courses-title")):
    for language in ("fr", "en"):
        response = fetch(path, language=language)
        response.raise_for_status()
        stylesheets = StylesheetLinks()
        stylesheets.feed(response.text)
        assert f'id="{heading_id}"' in response.text, (path, language)
        assert f"/static/{DIGITAL_CSS}" in stylesheets.paths, (path, language)
        print("OK", path, language)

response = fetch("/pub/", allow_redirects=False)
assert response.status_code == 302
assert urlparse(response.headers["Location"]).path == "/accounts/login/"
print("OK Studio AdGen protégé")

response = fetch("/admin/guide/", allow_redirects=False)
assert response.status_code == 302
assert urlparse(response.headers["Location"]).path == "/admin/login/"
print("OK guide admin protégé")

checked_assets = (
    CANADA_NAVIGATION_CSS, HOME_CSS, BRAND_ACCENT_CSS, NEWS_CSS, DIRECTORY_CSS,
    BUSINESS_LOCATION_JS, PROFILE_TRANSLATION_JS, DIGITAL_CSS, ADGEN_CSS,
)
for asset in (
    "img/logo.png", "css/eshelle-canada.css", "js/eshelle-canada-drafts.js",
    "css/admin-guide.css", *checked_assets,
):
    response = fetch(f"/static/{asset}")
    response.raise_for_status()
    assert response.content, asset
    if asset in checked_assets:
        source = Path(__file__).resolve().parents[1] / "static" / asset
        assert response.content == source.read_bytes(), asset
    print("OK static", asset)
