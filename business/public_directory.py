from django.conf import settings
from django.core.paginator import EmptyPage, Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_safe

from .models import BusinessCatalogItem, BusinessProfile
from .product_seo import catalogue_price, catalogue_price_label, offer_path


def published_providers():
    return BusinessProfile.publicly_visible().exclude(public_slug="").exclude(public_slug__isnull=True)


def published_catalogue_items():
    return BusinessCatalogItem.objects.filter(is_active=True, business__in=published_providers())


def directory_path(page=1):
    return reverse("business:provider_directory_page", args=[page]) if page > 1 else reverse("business:provider_directory")


def catalogue_path(slug, page=1):
    if page > 1:
        return reverse("business_public_catalogue_page", args=[slug, page])
    return reverse("business_public_catalogue", args=[slug])


def _render_directory(request, rows, page, path_for, business=None):
    try:
        listing = Paginator(rows, 24).page(page)
    except EmptyPage as error:
        raise Http404 from error
    entries = []
    for row in listing:
        if business:
            label = row.display_price_label
            entries.append({
                "name": row.display_title, "url": offer_path(business.public_slug, row.pk),
                "description": row.display_description, "detail": catalogue_price_label(label, catalogue_price(label)),
                "image_url": row.image_url,
            })
        else:
            entries.append({
                "name": row.display_name, "url": row.get_absolute_url(), "description": row.display_description,
                "detail": " · ".join(part for part in (row.display_module, row.city, row.district) if part),
            })
    return render(request, "business/public_directory.html", {
        "business": business, "entries": entries, "page": listing, "canonical": settings.SITE_URL.rstrip("/") + path_for(page),
        "previous": path_for(listing.previous_page_number()) if listing.has_previous() else "",
        "next": path_for(listing.next_page_number()) if listing.has_next() else "",
    })


@require_safe
def provider_directory(request, page=1):
    if page == 1 and request.resolver_match.url_name == "provider_directory_page":
        return redirect(directory_path(), permanent=True)
    return _render_directory(request, published_providers().order_by("-pk"), page, directory_path)


@require_safe
def public_catalogue(request, public_slug, page=1):
    business = get_object_or_404(published_providers(), public_slug=public_slug)
    if page == 1 and request.resolver_match.url_name == "business_public_catalogue_page":
        return redirect(catalogue_path(public_slug), permanent=True)

    def page_path(number):
        return catalogue_path(public_slug, number)

    rows = business.catalog_items.filter(is_active=True).order_by("order", "pk")
    return _render_directory(request, rows, page, page_path, business)
