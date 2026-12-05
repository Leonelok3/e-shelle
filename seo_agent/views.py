from django.contrib.admin.views.decorators import staff_member_required
from django.conf import settings
from django.core.paginator import EmptyPage, Paginator
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_safe
from xml.sax.saxutils import escape

from business.product_seo import catalogue_images, offer_path
from business.public_directory import published_catalogue_items
from business.public_languages import language_urls

from .indexnow import indexnow_key
from .services import (
    CTAAgent,
    ContentSEOAgent,
    GoogleBusinessAgent,
    LocalSEOAgent,
    SEOCorrectionAgent,
    SEOAuditAgent,
    SchemaAgent,
    build_sitemap_entries,
    search_catalogue_status,
)


def staff_required(view_func):
    return staff_member_required(view_func, login_url="/accounts/login/")


@staff_required
def dashboard(request):
    audit = SEOAuditAgent().run()
    local_agent = LocalSEOAgent()
    geo_ideas = local_agent.ideas()
    geo_priorities = local_agent.prioritized_pages(request=request)
    ai_search_status = {
        "canonical_sitemap": f"{settings.SITE_URL.rstrip('/')}/sitemap.xml",
        "product_sitemap": settings.SITE_URL.rstrip("/") + reverse("product_sitemap_index"),
        "llms_txt": f"{settings.SITE_URL.rstrip('/')}/llms.txt",
        "robots_txt": f"{settings.SITE_URL.rstrip('/')}/robots.txt",
        "catalogue": search_catalogue_status(),
        "indexnow_configured": bool(indexnow_key()),
        "ai_crawlers": [
            "OAI-SearchBot", "GPTBot", "ChatGPT-User",
            "Claude-SearchBot", "Claude-User", "ClaudeBot",
            "PerplexityBot", "Google-Extended",
        ],
        "geo_empty_guard": "noindex, follow (Actif)",
        "geo_alias_redirect": "301 Permanent Redirect (Actif)",
        "json_ld_schemas": ["Organization", "WebSite", "CollectionPage", "BreadcrumbList", "ItemList", "LocalBusiness", "FAQPage", "Product", "Offer", "Service"],
    }

    # Partage Facebook Premium (AEO)
    try:
        from business.models import FacebookShareLog
        today = timezone.localdate()
        facebook_shares_today = FacebookShareLog.objects.filter(status="success", shared_at__date=today).count()
        last_facebook_share = (
            FacebookShareLog.objects.filter(status="success")
            .select_related("business")
            .order_by("-shared_at")
            .first()
        )
    except Exception:
        facebook_shares_today = 0
        last_facebook_share = None

    return render(
        request,
        "seo_agent/dashboard.html",
        {
            "audit": audit,
            "geo_ideas": geo_ideas[:18],
            "geo_priorities": geo_priorities,
            "geo_total": len(geo_ideas),
            "schema_suggestions": SchemaAgent().suggestions(),
            "cta_suggestions": CTAAgent().suggestions(),
            "content_briefs": ContentSEOAgent().briefs(),
            "gbp_drafts": GoogleBusinessAgent().drafts(),
            "sitemap_entries": build_sitemap_entries(request),
            "ai_search_status": ai_search_status,
            "facebook_shares_today": facebook_shares_today,
            "last_facebook_share": last_facebook_share,
        },
    )


@staff_required
def correction_plan(request):
    file_path = request.GET.get("file", "")
    issue = request.GET.get("issue", "")
    try:
        plan = SEOCorrectionAgent().plan_for(file_path, issue)
        error = ""
    except Exception as exc:
        plan = None
        error = str(exc)
    return render(request, "seo_agent/correction_plan.html", {"plan": plan, "error": error})


def article_index(request):
    return render(request, "seo_agent/article_index.html")


def article_marche_numerique(request):
    return render(
        request,
        "seo_agent/article_marche_numerique.html",
        {
            "published_at": timezone.datetime(2026, 5, 31),
        },
    )


def robots_txt(request):
    # Common disallowed directories to avoid indexing private/auth zones
    disallowed = [
        "Disallow: /admin/",
        "Disallow: /accounts/",
        "Disallow: /dashboard/",
        "Disallow: /seo/",
        "Disallow: /whatsapp/",
        "Disallow: /whatsapp-commerce/business/",
        "Disallow: /commercial-agent/",
        "Disallow: /phone-ocr/",
        "Disallow: /rencontres/profil/",
        "Disallow: /rencontres/messages/",
        "Disallow: /rencontres/matchs/",
        "Disallow: /rencontres/match/",
        "Disallow: /rencontres/ajax/",
        "Disallow: /rencontres/moderation/",
        "Disallow: /rencontres/parametres/",
    ]
    
    lines = []
    
    # Search/retrieval bots are distinct from model-training crawlers.
    # Keep the currently allowed training agents unchanged and explicitly
    # include the search agents used for answers with web citations.
    ai_bots = [
        "OAI-SearchBot", "GPTBot", "ChatGPT-User",
        "Claude-SearchBot", "Claude-User", "ClaudeBot",
        "Google-Extended", "PerplexityBot",
    ]
    for bot in ai_bots:
        lines.append(f"User-agent: {bot}")
        lines.append("Allow: /")
        lines.extend(disallowed)
        lines.append("")
        
    # Rules for general search engines (Google, Bing, etc.)
    lines.append("User-agent: *")
    lines.append("Allow: /")
    lines.extend(disallowed)
    lines.append("")
    
    # Reference sitemap dynamically
    lines.append(f"Sitemap: {settings.SITE_URL.rstrip('/')}/sitemap.xml")
    lines.append(f"Sitemap: {settings.SITE_URL.rstrip('/')}{reverse('product_sitemap_index')}")
    
    return HttpResponse("\n".join(lines), content_type="text/plain; charset=utf-8")


def _sitemap_language_links(languages):
    return [
        f'<xhtml:link rel="alternate" hreflang="{language}" href="{escape(url)}"/>'
        for language, url in languages.items()
    ]


def sitemap_xml(request):
    entries = build_sitemap_entries(request)
    xml = ['<?xml version="1.0" encoding="UTF-8"?>']
    xml.append('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">')
    for entry in entries:
        languages = entry.get("languages", {})
        for url in languages.values() if languages else (entry["loc"],):
            xml.append("  <url>")
            xml.append(f"    <loc>{escape(url)}</loc>")
            if entry.get("lastmod"):
                xml.append(f"    <lastmod>{escape(entry['lastmod'])}</lastmod>")
            xml.extend(_sitemap_language_links(languages))
            xml.append("  </url>")
    xml.append("</urlset>")
    return HttpResponse("\n".join(xml), content_type="application/xml; charset=utf-8")


def _public_catalogue_pages():
    rows = (
        published_catalogue_items()
        .select_related("business").only(
            "business__public_slug", "business__updated_at", "updated_at", "image", "description", "description_en",
        )
        .prefetch_related("images").order_by("pk")
    )
    return Paginator(rows, 1000, allow_empty_first_page=False)


@require_safe
def product_sitemap_index(request):
    base = settings.SITE_URL.rstrip("/")
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for page in _public_catalogue_pages().page_range:
        url = base + reverse("product_sitemap_page", args=[page])
        lines.append(f"<sitemap><loc>{escape(url)}</loc></sitemap>")
    lines.append("</sitemapindex>")
    return HttpResponse("\n".join(lines), content_type="application/xml; charset=utf-8")


@require_safe
def indexnow_key_file(request, key):
    if key != indexnow_key():
        raise Http404
    return HttpResponse(key, content_type="text/plain; charset=utf-8")


@require_safe
def product_sitemap_page(request, page):
    try:
        items = _public_catalogue_pages().page(page)
    except EmptyPage as exc:
        raise Http404 from exc
    base = settings.SITE_URL.rstrip("/")
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
        'xmlns:image="http://www.google.com/schemas/sitemap-image/1.1" xmlns:xhtml="http://www.w3.org/1999/xhtml">',
    ]
    for item in items:
        url = base + offer_path(item.business.public_slug, item.pk)
        languages = language_urls(url, item.description, item.description_en)
        updated_at = max(item.updated_at, item.business.updated_at, *(photo.created_at for photo in item.images.all()))
        images = catalogue_images(item)
        for loc in languages.values() if languages else (url,):
            lines.append(f"<url><loc>{escape(loc)}</loc><lastmod>{updated_at.isoformat()}</lastmod>")
            lines.extend(_sitemap_language_links(languages))
            for image in images:
                lines.append(f"<image:image><image:loc>{escape(image)}</image:loc></image:image>")
            lines.append("</url>")
    lines.append("</urlset>")
    return HttpResponse("\n".join(lines), content_type="application/xml; charset=utf-8")
