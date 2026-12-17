from collections import Counter
from urllib.parse import urlencode

from django.db.models import Count, Sum
from django.urls import reverse

from billing.affiliates import legacy_affiliation_allowed
from .locations import country_label


INVITES = (
    ("Français", "Découvre E-Shelle pour présenter tes offres et suivre tes clients WhatsApp. Je peux percevoir une commission si tu t’abonnes."),
    ("English", "Showcase your offers and manage WhatsApp leads with E-Shelle. I may earn a commission if you subscribe."),
    ("Português", "Apresente as suas ofertas e acompanhe os clientes no WhatsApp com a E-Shelle. Posso receber uma comissão se assinar."),
    ("Deutsch", "Mit E-Shelle kannst du Angebote zeigen und WhatsApp-Anfragen verwalten. Für dein Abo kann ich eine Provision erhalten."),
    ("Español", "Presenta tus ofertas y gestiona tus clientes de WhatsApp con E-Shelle. Puedo recibir una comisión si te suscribes."),
)


def partner_overview(request, profile, businesses, commissions):
    if not profile.is_enabled or not legacy_affiliation_allowed(profile):
        return None
    link = request.build_absolute_uri(reverse("billing:ref_redirect", args=[profile.ref_code],
                                      query={"next": reverse("business:provider_plans")}))
    invites = []
    for language, caption in INVITES:
        text = caption + " " + link
        invites.append((language, text, "https://wa.me/?" + urlencode({"text": text})))
    countries = Counter()
    for country, n in businesses.order_by().values_list("country").annotate(n=Count("pk")):
        countries[country_label(country) if country else "Non renseigné"] += n
    earnings = commissions.filter(status__in=["PENDING", "PAID"], transaction__status="COMPLETED",
                                  transaction__metadata__product_type="provider_subscription").order_by().values_list(
        "transaction__metadata__provider_country", "currency", "status").annotate(total=Sum("amount"))
    return {"invites": invites, "countries": countries.most_common(),
            "earnings": [(country_label(country) if country else "Non renseigné", currency, status, total)
                         for country, currency, status, total in earnings]}
