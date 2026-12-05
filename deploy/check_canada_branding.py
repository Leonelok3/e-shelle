"""Verify Canada pages, the shared footer and the admin guide login gate."""
import sys
from pathlib import Path
from urllib.parse import urlparse

import requests


ORIGIN = "https://e-shelle.com"
REMOVED_BRAND = "immigration97"
CANADA_FOOTER_LINK = '<a class="canada-footer-brand" href="/canada/">E-Shelle Canada</a>'
CANADA_FOOTER_PATHS = {"/canada/", "/prep/fr/tcf/", "/jobs/canada/"}
CANADA_NAVIGATION_CSS = "css/canada-navigation.css"
BUSINESS_LOCATION_JS = "js/business-location.js"
SOCIAL_PROFILES = (
    "facebook.com/profile.php?id=61592929354034",
    "instagram.com/e.shelleltd/",
    "youtube.com/@e-shellecom",
    "tiktok.com/@eshelle.com",
    "linkedin.com/company/144596949/",
    "x.com/eshelleja7",
)
RELEASE = sys.argv[1]


def fetch(path, *, allow_redirects=True):
    return requests.get(
        ORIGIN + path,
        params={"release": RELEASE},
        headers={"Accept-Language": "fr"},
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

response = fetch("/admin/guide/", allow_redirects=False)
assert response.status_code == 302
assert urlparse(response.headers["Location"]).path == "/admin/login/"
print("OK guide admin protégé")

for asset in (
    "img/logo.png", "css/eshelle-canada.css", "js/eshelle-canada-drafts.js",
    "css/admin-guide.css", CANADA_NAVIGATION_CSS, BUSINESS_LOCATION_JS,
):
    response = fetch(f"/static/{asset}")
    response.raise_for_status()
    assert response.content, asset
    if asset in {CANADA_NAVIGATION_CSS, BUSINESS_LOCATION_JS}:
        source = Path(__file__).resolve().parents[1] / "static" / asset
        assert response.content == source.read_bytes(), asset
    print("OK static", asset)
