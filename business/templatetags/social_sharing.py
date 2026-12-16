from urllib.parse import quote, urlencode

from django import template
from django.utils.html import strip_tags
from django.utils.text import Truncator

from business.first_results import share_url

register = template.Library()


def contact_target(request, business, item):
    """Never turn a private listing or a draft into a public web page."""
    if not business.is_active or request.user.pk != business.owner_id or not request.user.is_authenticated:
        return ""
    if not business.clean_whatsapp_number:
        return ""
    message = f"Bonjour, je souhaite en savoir plus sur {item.display_title}." if item else "Bonjour, je souhaite découvrir vos offres."
    from whatsapp_commerce.immigration_agent import IMMIGRATION_BUSINESS_ID, is_immigration_inbox
    if business.pk == IMMIGRATION_BUSINESS_ID and business.module == "services":
        from whatsapp_commerce.immigration_catalog import SERVICES
        from whatsapp_commerce.models import BusinessWhatsAppConnection
        from whatsapp_commerce.services import normalize_phone

        if not hasattr(request, "_share_services"):
            request._share_services = set()
            connection = BusinessWhatsAppConnection.objects.filter(
                business=business, status="active", agent_enabled=True, activation__answer_catalog=True).first()
            if (connection and is_immigration_inbox(connection)
                    and normalize_phone(connection.display_phone_number).lstrip("+") == business.clean_whatsapp_number):
                request._share_services = set(connection.agent_catalog_items.filter(
                    business=business, is_active=True, sku__in=["I97-"+code for code in SERVICES]
                ).values_list("sku", flat=True))
        if request._share_services and not item:
            message = "CATALOGUE"
        elif item and item.sku in request._share_services:
            message = "SERVICE " + item.sku[4:]
    return business.whatsapp_url(message)


@register.inclusion_tag("business/social_share.html", takes_context=True)
def social_share(context, business, item=None, *, estate=False, compact=False, expanded=False):
    request = context.get("request") or getattr(context, "request", None)
    if not business or request is None:
        return {}
    english = context.get("LANGUAGE_CODE") == "en"
    published = business.is_published and business.public_slug
    title, price, summary = business.display_name, "", business.display_promo_headline
    if estate:
        if not published or not getattr(item, "share_url", "") or item.agence_id != business.pk:
            return {}
        url, title = item.share_url, item.titre
    elif isinstance(item, dict):
        path = item.get("detail_url") or ""
        if not published or not path.startswith("/") or path.startswith("//"):
            return {}
        url, title = request.build_absolute_uri(path), item["title"]
        price, summary = item.get("price"), item.get("description")
    else:
        if item:
            if not item.is_active or item.business_id != business.pk:
                return {}
            title, price, summary = item.display_title, item.display_price_label, item.display_description
        url = share_url(business, item, "social") if published else contact_target(request, business, item)
    if not url:
        return {}
    heading = f"{title} · {business.display_name}" if item else title
    summary = Truncator(" ".join(strip_tags(str(summary or "")).split())).chars(175)
    caption = "\n".join(str(part) for part in (heading, price, summary) if part)
    post = caption + "\n\n" + url
    wa_message = getattr(item, "share_message", "") or post
    links = [
        ("WhatsApp", "https://wa.me/?"+urlencode({"text": wa_message}, quote_via=quote)),
        ("Facebook", "https://www.facebook.com/sharer/sharer.php?"+urlencode({"u": url})),
        ("LinkedIn", "https://www.linkedin.com/sharing/share-offsite/?"+urlencode({"url": url})),
        ("X", "https://twitter.com/intent/tweet?"+urlencode({"text": Truncator(heading).chars(112), "url": url})),
        ("Telegram", "https://t.me/share/url?"+urlencode({"url": url, "text": caption})),
    ]
    assets = not getattr(request, "_share_assets_rendered", False)
    request._share_assets_rendered = True
    return {"assets": assets, "links": links, "url": url, "title": heading, "caption": caption,
            "post": post, "contact_only": not published, "compact": compact, "expanded": expanded, "en": english}
