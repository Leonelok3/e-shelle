from django import template

from business.sectors import (
    SECTOR_BY_PAGE, SECTORS, directory_for_business, inventory_url, owner_application_url, public_sector_profiles,
    sector_directory_url,
)


register = template.Library()
register.simple_tag(inventory_url, name="sector_inventory")
register.simple_tag(directory_for_business, name="business_sector_directory")
register.simple_tag(owner_application_url, name="business_sector_application")


@register.simple_tag
def journey_crm_available(business):
    return (business.is_active and business.subscription_active and not business.is_trial
            and business.plan in (business.Plan.BUSINESS, business.Plan.PREMIUM))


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
