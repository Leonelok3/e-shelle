from business.locations import COUNTRIES
from business.services import get_audience_for_campaign

from .models import ManagedCampaignRequest


COUNTRY_CODES = frozenset(country["code"] for country in COUNTRIES)
LANGUAGES = ManagedCampaignRequest.Language.choices
LANGUAGE_CODES = frozenset(ManagedCampaignRequest.Language.values)


def country_choices(locale):
    return sorted(
        ((country["code"], country[locale]) for country in COUNTRIES),
        key=lambda choice: choice[1].casefold(),
    )


def audience_for_market(business, country, language):
    return get_audience_for_campaign(business).filter(
        consented_at__isnull=False,
        custom_fields__campaign_country=country,
        custom_fields__campaign_language=language,
    )


def template_matches_language(template, language):
    return template["language"].replace("-", "_").split("_", 1)[0].lower() == language
