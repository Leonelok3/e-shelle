import json
import re
import sqlite3
from contextlib import closing
from hashlib import sha256
from urllib.parse import urlsplit

import requests
from django.conf import settings
from django.urls import reverse

from business.product_seo import offer_path
from business.public_directory import catalogue_path, directory_path, published_catalogue_items, published_providers
from business.public_languages import language_urls


def indexnow_key():
    key = getattr(settings, "INDEXNOW_KEY", "")
    return key if re.fullmatch(r"[A-Za-z0-9-]{8,128}", key) else ""


def default_state_file():
    return settings.BASE_DIR / "output" / "seo" / "indexnow.sqlite3"


def _fingerprint(parts):
    return sha256(json.dumps(parts, ensure_ascii=False, default=str).encode()).hexdigest()


def _public_snapshot():
    urls = {}
    provider_fields = (
        "name", "name_en", "description", "description_en", "city", "country", "district", "module",
        "phone", "whatsapp", "logo", "promo_image", "promo_headline", "promo_headline_en",
        "promo_offer", "promo_offer_en",
    )
    profiles = {}
    english_profiles = {}
    for slug, name, name_en, description, description_en, *facts in (
        published_providers().order_by().values_list("public_slug", *provider_fields).iterator()
    ):
        path = reverse("business_public_short", args=[slug])
        profiles[slug] = urls[path] = _fingerprint((name, name_en, description, description_en, *facts))
        languages = language_urls(path, description, description_en)
        if languages:
            english_profiles[slug] = languages["en"]
            urls[languages["en"]] = profiles[slug]

    catalogues = {}
    rows = published_catalogue_items().select_related("business").only(
        "business__public_slug", "title", "title_en", "description", "description_en", "price_label",
        "price_label_en", "image", "stock_quantity", "sku", "category", "item_type", "order",
    ).prefetch_related("images").order_by("business_id", "order", "pk")
    for item in rows.iterator(chunk_size=250):
        slug = item.business.public_slug
        if slug not in profiles:
            continue
        photos = sorted(str(photo.image) for photo in item.images.all())
        product = _fingerprint((
            profiles[slug], item.title, item.title_en, item.description, item.description_en, item.price_label,
            item.price_label_en, str(item.image), photos, item.stock_quantity is not None, bool(item.stock_quantity),
            item.sku, item.category, item.item_type,
        ))
        path = offer_path(slug, item.pk)
        urls[path] = product
        languages = language_urls(path, item.description, item.description_en)
        if languages:
            urls[languages["en"]] = product
        catalogues.setdefault(slug, []).append((item.pk, product))

    for slug, items in catalogues.items():
        urls[catalogue_path(slug)] = _fingerprint(items)
        profile_path = reverse("business_public_short", args=[slug])
        urls[profile_path] = _fingerprint((profiles[slug], items[:24]))
        if slug in english_profiles:
            urls[english_profiles[slug]] = urls[profile_path]
    if profiles:
        urls[directory_path()] = _fingerprint(sorted(profiles.items()))
    return urls


def submit_catalogue_changes(state_file, key, batch_size):
    origin = settings.SITE_URL.rstrip("/")
    site = urlsplit(origin)
    if site.scheme != "https" or not site.hostname or site.netloc != site.hostname or site.path or site.query or site.fragment:
        raise ValueError("SITE_URL doit être l’origine HTTPS canonique du site.")

    state_file.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(state_file, timeout=2)) as connection, connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS notified (origin TEXT, path TEXT, fingerprint TEXT, PRIMARY KEY (origin, path))"
        )
        connection.execute("BEGIN IMMEDIATE")
        previous = dict(connection.execute("SELECT path, fingerprint FROM notified WHERE origin = ?", (origin,)))
        current = _public_snapshot()
        removals = sorted(previous.keys() - current.keys())
        updates = [path for path, fingerprint in current.items() if previous.get(path) != fingerprint]
        batch = (removals + updates)[:batch_size]
        if not batch:
            return 0, 0
        result = requests.post("https://api.indexnow.org/indexnow", json={
            "host": site.hostname, "key": key,
            "keyLocation": origin + reverse("indexnow_key_file", args=[key]),
            "urlList": [origin + path for path in batch],
        }, timeout=12, allow_redirects=False)
        if result.status_code not in {200, 202}:
            raise ValueError(f"IndexNow a renvoyé HTTP {result.status_code}. Le lot reste à envoyer.")
        connection.executemany(
            "DELETE FROM notified WHERE origin = ? AND path = ?", ((origin, path) for path in batch if path not in current),
        )
        connection.executemany(
            "INSERT OR REPLACE INTO notified (origin, path, fingerprint) VALUES (?, ?, ?)",
            ((origin, path, current[path]) for path in batch if path in current),
        )
    return len(batch), len(removals) + len(updates) - len(batch)
