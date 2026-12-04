"""Verify Canada pages, the shared footer and the admin guide login gate."""
import sys
from urllib.parse import urlparse

import requests


ORIGIN = "https://e-shelle.com"
REMOVED_BRAND = "immigration97"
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

for asset in ("img/logo.png", "css/eshelle-canada.css", "js/eshelle-canada-drafts.js", "css/admin-guide.css"):
    response = fetch(f"/static/{asset}")
    response.raise_for_status()
    assert response.content, asset
    print("OK static", asset)
