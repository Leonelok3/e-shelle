#!/usr/bin/env python
"""Fail deployment when critical public static assets are missing."""

from pathlib import Path
import os
import sys

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "edu_cm.settings")

try:
    import django
    from django.conf import settings
except Exception as exc:
    print(f"Unable to load Django settings: {exc}", file=sys.stderr)
    raise SystemExit(1)

django.setup()

from django.contrib.staticfiles.storage import ManifestFilesMixin, staticfiles_storage

static_root = Path(settings.STATIC_ROOT)
required_assets = [
    "css/eshelle.css",
    "css/eshelle-premium.css",
    "css/home.css",
    "css/langues.css",
    "css/lesson_engine.css",
    "css/preparation_tests.css",
    "css/canada-navigation.css",
    "css/immigration97.css",
    "css/tcf-daily.css",
    "js/tcf-daily.js",
    "js/preparation_tests.js",
    "immobilier_cameroun/css/immobilier.css",
    "immobilier_cameroun/js/immobilier.js",
    "img/immigration97-logo.png",
    "img/logo.png",
    "admin/css/base.css",
    "admin/css/changelists.css",
    "admin/css/dark_mode.css",
    "admin/css/login.css",
    "admin/css/nav_sidebar.css",
    "admin/css/responsive.css",
    "admin/js/core.js",
    "admin/js/nav_sidebar.js",
    "admin/js/theme.js",
    "admin/img/icon-yes.svg",
]

missing = [asset for asset in required_assets if not (static_root / asset).is_file()]

if missing:
    print("Missing critical static assets after collectstatic:", file=sys.stderr)
    for asset in missing:
        print(f" - {static_root / asset}", file=sys.stderr)
    raise SystemExit(1)

if isinstance(staticfiles_storage, ManifestFilesMixin) and not (static_root / "staticfiles.json").is_file():
    print(f"Missing manifest file: {static_root / 'staticfiles.json'}", file=sys.stderr)
    raise SystemExit(1)

print("Critical static assets are present.")
