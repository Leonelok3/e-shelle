from django import template

from business.sectors import SECTOR_BY_PAGE, SECTORS, inventory_url, public_sector_profiles, sector_directory_url


register = template.Library()
register.simple_tag(inventory_url, name="sector_inventory")


@register.inclusion_tag("business/sector_profiles.html", takes_context=True)
def sector_profiles(context):
    request = context.get("request")
    match = getattr(request, "resolver_match", None)
    key = SECTOR_BY_PAGE.get(getattr(match, "view_name", None))
    if not key:
        return {}
    return {
        "sector": SECTORS[key],
        "sector_url": sector_directory_url(key),
        "profiles": public_sector_profiles(key).order_by("-pk")[:6],
        "LANGUAGE_CODE": context.get("LANGUAGE_CODE"),
    }
