"""Search public immigration catalogues without asking the language model to invent offers."""

import hashlib
import re
from dataclasses import dataclass
from datetime import date, timedelta
from urllib.parse import quote, urlencode, urlsplit

import requests
from django.conf import settings
from django.core.cache import cache
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone
from django.utils.html import strip_tags

from germany_opportunities.availability import available_offers, available_scholarships
from germany_opportunities.tasks import BA_API_KEY, BA_BASE_URL, _extract_offer_items
from jobs.canada_validation import parse_deadline
from jobs.models import CanadaJobOffer, CanadaNews, CanadaScholarship, CanadaVisitorOpportunity


BA_SEARCH = "https://www.arbeitsagentur.de/jobsuche/"
TRADES = {
    "électricien": (r"electricien\w*|electrician\w*|elektroniker\w*|electrotechni\w*", ("électricien", "electricien", "electrician", "électrotechni"), ("Elektroniker", "Elektriker", "Elektrotechnik")),
    "plombier": (r"plombier\w*|plumber\w*|anlagenmechaniker\w*", ("plombier", "plumber"), ("Anlagenmechaniker Sanitär", "Installateur")),
    "soudeur": (r"soudeur\w*|welder\w*|schweisser\w*", ("soudeur", "welder"), ("Schweißer", "Schweisser")),
    "mécanicien": (r"mecanicien\w*|mechanic\w*|mechatroniker\w*", ("mécanicien", "mecanicien", "mechanic"), ("Mechatroniker", "Mechaniker")),
    "informatique": (r"informati\w*|developpeur\w*|software|fachinformatiker\w*", ("informatique", "développeur", "developer", "software"), ("Fachinformatiker", "Softwareentwickler")),
    "soins infirmiers": (r"infirmi\w*|nurse\w*|pflege\w*", ("infirmi", "nurse"), ("Pflegefachkraft", "Pflegefachmann", "Pflegefachfrau")),
    "cuisine": (r"cuisinier\w*|cook\w*|koch\w*", ("cuisinier", "cook", "chef de cuisine"), ("Koch", "Köchin")),
    "logistique": (r"logisti\w*|magasinier\w*|warehouse|lager\w*", ("logistique", "warehouse", "magasinier"), ("Lagerlogistik", "Fachlagerist")),
    "comptabilité": (r"comptab\w*|accountant\w*|buchhalter\w*", ("comptable", "accountant", "comptabilité"), ("Buchhalter", "Steuerfachangestellte")),
    "maçon": (r"macon\w*|mason\w*|maurer\w*", ("maçon", "macon", "mason"), ("Maurer", "Mauerwerk")),
}
COUNTRY = re.compile(r"\b(canada|allemagne|germany|deutschland)\b")
REQUEST = re.compile(r"\b(?:emplois?|jobs?|bourses?|tirages?|actualites|conferences?|salons professionnels?)\b")
JOB_REQUEST = re.compile(r"\b(?:offres?|annonces?|cherch\w*|trouv\w*|nouve\w*|postes?|disponibl\w*)\b")


@dataclass(frozen=True)
class Search:
    kind: str
    countries: tuple[str, ...]
    trade: str = ""
    days: int = 0


def search_request(command, previous=None):
    countries = tuple(dict.fromkeys("ca" if match[1] == "canada" else "de" for match in COUNTRY.finditer(command)))
    known_trade = next((name for name, (pattern, _, _) in TRADES.items() if re.search(rf"\b(?:{pattern})\b", command)), "")
    followup = bool(previous and (re.fullmatch(r"(?:et\s+)?(?:au\s+|en\s+)?(?:canada|allemagne|germany|deutschland)", command)
                                  or command in {"aujourd'hui", "cette semaine", "7 jours"}))
    if not (followup or REQUEST.search(command) or (JOB_REQUEST.search(command) and (countries or known_trade or previous or "ausbildung" in command))):
        return None
    if re.search(r"\b(?:visa|permis|autorisation) (?:de |du )?(?:travail|emploi)\b", command) and not JOB_REQUEST.search(command):
        return None
    if followup:
        kind = previous.kind
    elif "ausbildung" in command:
        kind = "training"
    elif re.search(r"\bbourses?\b", command):
        kind = "scholarships"
    elif re.search(r"\b(?:tirages?|actualites)\b", command):
        kind = "news"
    elif re.search(r"\b(?:conferences?|salons professionnels?)\b", command):
        kind = "events"
    else:
        kind = "jobs"
    default_countries = ("de",) if kind == "training" else ("ca",) if kind in {"news", "events"} else ("ca", "de")
    if kind == "training":
        countries = default_countries
    trade = ""
    if kind in {"jobs", "training"}:
        trade = known_trade
        if not trade:
            match = re.search(r"(?:je suis |metier de |offres? (?:d'emploi )?(?:de |pour )|ausbildung (?:en |pour )|^(?:emplois?|jobs?|offres?) )([a-z][a-z -]{1,64})", command)
            if match:
                candidate = re.split(r"\b(?:au|aux|en|dans|avec|et|ou|pour|canada|allemagne|aujourd'hui|recentes?)\b", match[1], maxsplit=1)[0].strip()
                if candidate and candidate not in {"emploi", "travail", "mon domaine", "mon secteur", "stages", "des places"}:
                    trade = candidate
        if followup:
            trade = previous.trade
    days = 1 if "aujourd'hui" in command else 7 if re.search(r"\b(?:cette semaine|7 jours)\b", command) else 0
    if followup:
        return Search(kind, countries or previous.countries, trade, days or previous.days)
    return Search(kind, countries or default_countries, trade, days)


def _web(route, **params):
    return settings.SITE_URL.rstrip("/") + reverse(route, query={key: value for key, value in params.items() if value})


def _safe_url(value, fallback):
    try:
        parsed = urlsplit(value or "")
        if parsed.scheme == "https" and parsed.hostname and not (parsed.username or parsed.password) and not re.search(r"\s", value):
            return value[:500]
    except ValueError:
        pass
    return fallback


def _text(value, limit):
    return " ".join(strip_tags(value if isinstance(value, str) else "").split())[:limit]


def _item(title, detail, link):
    return f"• {_text(title, 135)}" + (f"\n  {_text(detail, 175)}" if detail else "") + f"\n  {link}"


def _filter_titles(rows, terms):
    if not terms:
        return rows
    match = Q()
    for term in terms:
        match |= Q(title__icontains=term) | Q(title__icontains=term.capitalize())
    return rows.filter(match)


def _canada_jobs(search, limit, today):
    terms = TRADES[search.trade][1] if search.trade in TRADES else (search.trade,) if search.trade else ()
    rows = _filter_titles(CanadaJobOffer.objects.filter(is_active=True), terms)
    if search.days:
        rows = rows.filter(source_posted_date__range=(today - timedelta(days=search.days - 1), today))
    page = _web("jobs:canada_jobs", q=search.trade, recent=str(search.days) if search.days == 7 else "")
    items = []
    for row in rows.order_by(F("source_posted_date").desc(nulls_last=True), "-fetched_at", "-pk").iterator(chunk_size=50):
        deadline = parse_deadline(row.deadline)
        if deadline and deadline < today:
            continue
        date_label = f"publiée le {row.source_posted_date:%d/%m/%Y}" if row.source_posted_date else "date source non indiquée"
        international = {True: "candidatures internationales indiquées", False: "autorisation de travail requise"}.get(row.international_recruitment, "ouverture internationale à vérifier")
        items.append(_item(row.title, " · ".join(filter(None, (row.company, row.city, row.province, date_label, international))), _safe_url(row.url_apply, page)))
        if len(items) == limit:
            break
    return items, page


def _germany_training(search, limit, today):
    terms = TRADES[search.trade][2] if search.trade in TRADES else (search.trade,) if search.trade else ()
    rows = _filter_titles(available_offers(), terms)
    if search.days:
        rows = rows.filter(fetched_at__date__gte=today - timedelta(days=search.days - 1))
    page = _web("germany_opportunities:catalogue", q=terms[0] if terms else "")
    items = []
    for row in rows.order_by("-fetched_at", "-pk")[:limit]:
        start = f"début {row.start_date:%d/%m/%Y}" if row.start_date else ""
        detail = " · ".join(filter(None, (row.company, row.city, start, f"ajoutée le {row.fetched_at:%d/%m/%Y}")))
        url = settings.SITE_URL.rstrip("/") + reverse("germany_opportunities:offer_detail", args=[row.pk])
        items.append(_item(row.title, detail, url))
    return items, page


def _agency_jobs(term):
    key = "immigration:ba-jobs:" + hashlib.sha256(term.encode()).hexdigest()[:24]
    cached = cache.get(key)
    if cached is not None:
        return None if cached == "unavailable" else cached
    try:
        response = requests.get(BA_BASE_URL, headers={"X-API-Key": BA_API_KEY, "Accept": "application/json"},
                                params={"was": term, "angebotsart": 1, "page": 1, "size": 20},
                                timeout=(1.5, 2.5), allow_redirects=False)
        payload = response.json() if response.status_code == 200 else None
    except (requests.RequestException, ValueError):
        payload = None
    if not isinstance(payload, dict) or not any(key in payload for key in ("stellenangebote", "offers", "items", "ergebnisliste", "maxErgebnisse")):
        cache.set(key, "unavailable", timeout=30)
        return None
    rows = []
    for row in _extract_offer_items(payload)[:20]:
        if not isinstance(row, dict):
            continue
        ref = row.get("refnr") or row.get("referenznummer") or row.get("refNr") or row.get("id")
        title = row.get("titel") or row.get("stellenangebotsTitel") or row.get("title")
        if not isinstance(ref, str) or not re.fullmatch(r"[A-Za-z0-9_-]{3,100}", ref) or not isinstance(title, str) or not title.strip():
            continue
        if re.search(r"\b(?:ausbildung|ausbildungsplatz|azubi)\b", title, re.I):
            continue
        employer, place = row.get("arbeitgeber"), row.get("arbeitsort")
        if isinstance(employer, dict):
            employer = employer.get("name")
        if isinstance(place, dict):
            place = place.get("ort")
        locations = row.get("stellenlokationen")
        if not place and isinstance(locations, list) and locations and isinstance(locations[0], dict):
            address = locations[0].get("adresse")
            if isinstance(address, dict):
                place = address.get("ort")
        posted = row.get("aktuelleVeroeffentlichungsdatum") or row.get("veroeffentlichungsdatum") or ""
        try:
            published = date.fromisoformat(posted[:10])
        except (ValueError, TypeError):
            published = None
        rows.append((ref, title, _text(employer, 75), _text(place, 55), published))
    cache.set(key, rows, timeout=300)
    return rows


def _germany_jobs(search, limit, today):
    term = TRADES[search.trade][2][0] if search.trade in TRADES else ""
    public_term = term or search.trade
    page = BA_SEARCH + "?" + urlencode({"angebotsart": 1, **({"was": public_term} if public_term else {})})
    if search.trade and not term:
        return None, page
    rows = _agency_jobs(term)
    if rows is None:
        return None, page
    items = []
    for ref, title, company, city, posted in sorted(dict.fromkeys(rows), key=lambda row: row[4] or date.min, reverse=True):
        if search.days and (not posted or not today - timedelta(days=search.days - 1) <= posted <= today):
            continue
        detail = " · ".join(filter(None, (company, city, f"publiée le {posted:%d/%m/%Y}" if posted else "")))
        items.append(_item(title, detail, f"{BA_SEARCH}jobdetail/{quote(ref, safe='')}"))
        if len(items) == limit:
            break
    return items, page


def _other_catalogue(search, country, limit, today):
    if country == "de":
        page = _web("germany_opportunities:catalogue") + "#bourses-disponibles"
        rows = available_scholarships().order_by("deadline", "-pk")
        if search.days:
            rows = rows.filter(fetched_at__date__gte=today - timedelta(days=search.days - 1))
        return [_item(row.title, f"{row.provider} · clôture {row.deadline:%d/%m/%Y}", _safe_url(row.url, page)) for row in rows[:limit]], page
    if search.kind == "news":
        page = _web("jobs:canada_news")
        rows = list(CanadaNews.objects.filter(is_active=True).order_by("-fetched_at", "-pk")[:50])
        scored = sorted(((parse_deadline(row.published_date), row) for row in rows), key=lambda pair: pair[0] or date.min, reverse=True)
        return [_item(row.title, f"Publiée le {posted:%d/%m/%Y}" if posted else row.category, _safe_url(row.url_source, page))
                for posted, row in scored if not search.days or (posted and today - timedelta(days=search.days - 1) <= posted <= today)][:limit], page
    model, route = ((CanadaScholarship, "jobs:canada_scholarships") if search.kind == "scholarships" else (CanadaVisitorOpportunity, "jobs:canada_visitor_opps"))
    page = _web(route)
    items = []
    rows = model.objects.filter(is_active=True)
    if search.days:
        rows = rows.filter(fetched_at__date__gte=today - timedelta(days=search.days - 1))
    for row in rows.order_by("-fetched_at", "-pk").iterator(chunk_size=50):
        deadline = parse_deadline(row.deadline)
        if deadline and deadline < today:
            continue
        provider = row.provider if search.kind == "scholarships" else row.organizer
        items.append(_item(row.title, f"{provider} · clôture {deadline:%d/%m/%Y}" if deadline else provider, _safe_url(row.url_apply, page)))
        if len(items) == limit:
            break
    return items, page


def opportunity_reply(search):
    labels = {"jobs": "Offres d’emploi", "training": "Offres d’Ausbildung (formation en alternance)",
              "scholarships": "Bourses d’études", "news": "Actualités et tirages", "events": "Événements"}
    parts = [labels[search.kind] + (f" · {search.trade}" if search.trade else "")]
    today = timezone.localdate()
    limit = 2 if len(search.countries) > 1 else 3
    for country in search.countries:
        parts.append("🇨🇦 Canada" if country == "ca" else "🇩🇪 Allemagne")
        if country == "de" and search.kind == "news":
            parts.append("Actualités officielles sur le travail et l’immigration en Allemagne\nhttps://www.make-it-in-germany.com/en/advice-support/news")
            continue
        if country == "de" and search.kind == "events":
            parts.append(f"L’espace Allemagne n’a pas de flux d’actualités ou d’événements pour cette recherche. Explorer l’espace : {_web('allemagne_hub')}")
            continue
        if search.kind == "jobs":
            items, link = (_canada_jobs if country == "ca" else _germany_jobs)(search, limit, today)
        elif search.kind == "training":
            items, link = _germany_training(search, limit, today)
        else:
            items, link = _other_catalogue(search, country, limit, today)
        if items:
            parts += items
        elif items is None:
            parts.append("Je n’ai pas pu confirmer des résultats en direct pour cette recherche. Voici la recherche à ouvrir sur le portail officiel.")
        else:
            parts.append("Aucun résultat correspondant dans ce catalogue" + (" pour cette période." if search.days else "."))
        parts.append(f"Consulter le catalogue : {link}")
    if search.kind == "jobs" and "de" in search.countries:
        parts.append("Pour chercher une alternance séparément, écris OFFRES AUSBILDUNG suivi de ton métier.")
    return "\n\n".join(parts)
