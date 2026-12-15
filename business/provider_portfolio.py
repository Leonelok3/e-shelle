"""Owner-facing priorities for a collection of business profiles."""

from django.conf import settings
from django.db.models import BooleanField, Case, Count, IntegerField, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Coalesce
from django.utils import timezone

from whatsapp_commerce.follow_ups import booking_cases, payment_cases, review_cases
from whatsapp_commerce.models import BusinessWhatsAppConnection

from .models import BusinessProfile


def _case_count(query, business_field, eligible):
    grouped = query.order_by().values(business_field).annotate(total=Count("pk")).values("total")
    return Case(
        When(eligible, then=Coalesce(Subquery(grouped, output_field=IntegerField()), Value(0))),
        default=Value(0),
    )


def portfolio_profiles(profiles, search, priorities_only):
    if search:
        profiles = profiles.filter(
            Q(name__icontains=search) | Q(name_en__icontains=search) | Q(city__icontains=search),
        )
    eligible = Q(
        plan__in=(BusinessProfile.Plan.BUSINESS, BusinessProfile.Plan.PREMIUM),
        is_active=True, is_trial=False, subscription_expires_at__gt=timezone.now(),
    )
    business = OuterRef("pk")
    profiles = profiles.select_related("content_type", "whatsapp_connection").annotate(
        portfolio_crm=Case(When(eligible, then=Value(True)), default=Value(False), output_field=BooleanField()),
        conversation_count=_case_count(review_cases(business), "connection__business_id", eligible),
        booking_count=_case_count(booking_cases(business), "connection__business_id", eligible),
        payment_count=_case_count(payment_cases(business), "business_id", eligible),
    )
    if priorities_only:
        profiles = profiles.filter(Q(conversation_count__gt=0) | Q(booking_count__gt=0) | Q(payment_count__gt=0))
    return profiles


def prepare_portfolio_profile(profile):
    connection = getattr(profile, "whatsapp_connection", None)
    profile.portfolio_connected = bool(connection and connection.status == BusinessWhatsAppConnection.Status.ACTIVE)
    profile.portfolio_agent_active = (
        profile.portfolio_connected and connection.agent_enabled
        and getattr(settings, "WHATSAPP_COMMERCE_AI_ENABLED", False)
    )
