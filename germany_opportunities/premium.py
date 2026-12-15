from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from core.destination_pass import remember_goal
from payments.stripe_pass import StripePass


PRICE = Decimal("9.00")
PRICE_LABEL = format(PRICE.normalize(), "f").replace(".", ",") + " €"
OFFER = StripePass(
    product="allemand-pro", app_key="allemand", currency="EUR", name="DeutschSpace Premium",
    pricing_route="germany_opportunities:premium_pricing", return_route="germany_opportunities:premium_return",
    plan_defaults={"price_eur": PRICE, "is_active": True, "is_popular": True, "order": 2},
)


@login_required
@never_cache
@require_POST
def checkout(request):
    remember_goal(request, OFFER)
    return OFFER.checkout(request, lambda user: PRICE)


@login_required
@never_cache
@require_GET
def payment_return(request):
    return OFFER.payment_return(request)
