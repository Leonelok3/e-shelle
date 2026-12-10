from decimal import Decimal, ROUND_HALF_UP

from django import template
from django.utils.translation import gettext as _

register = template.Library()

XAF_PER_EURO = Decimal("655.957")
PLAN_PRICES = {"free": 0, "business": 15000, "premium": 30000}


@register.filter
def home_eur(xaf):
    if xaf == 0:
        return "0\u00a0€"
    euros = (Decimal(xaf) / XAF_PER_EURO).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    amount = f"{euros:,.2f}".translate(str.maketrans({",": "\u202f", ".": ","}))
    return f"≈\u00a0{amount}\u00a0€"


@register.filter
def home_xaf(xaf):
    amount = format(Decimal(xaf).normalize(), ",f").translate(str.maketrans({",": "\u202f", ".": ","}))
    return f"{amount}\u00a0F\u00a0CFA"


@register.filter
def home_dual_price(xaf):
    return f"{home_eur(xaf)} ({home_xaf(xaf)})"


@register.filter
def xaf_with_eur(xaf):
    return f"{home_xaf(xaf)} ({home_eur(xaf)})"


@register.filter
def catalogue_dual_price(label):
    from business.education import MONTHLY_SUFFIX
    from business.product_seo import catalogue_price

    label = (label or "").strip()
    base, monthly = MONTHLY_SUFFIX.subn("", label)
    price = catalogue_price(base)
    if price and price[1] == "XAF":
        return home_dual_price(price[0]) + (" " + _("/ mois") if monthly else "")
    return label


@register.simple_tag
def home_prices():
    return PLAN_PRICES


@register.simple_tag
def home_faq():
    from business.models import BusinessProfile

    pricing = _("Une fiche gratuite reste visible %(days)s jours. Business coûte %(business)s et Premium %(premium)s par fiche pour 30 jours. Les frais de messagerie Meta sont facturés séparément.")
    return (
        (
            _("Combien coûte une fiche E-Shelle ?"),
            pricing % {
                "days": BusinessProfile.FREE_VISIBILITY_DAYS,
                "business": xaf_with_eur(PLAN_PRICES["business"]),
                "premium": xaf_with_eur(PLAN_PRICES["premium"]),
            },
        ),
        (
            _("Est-ce que ça marche dans mon pays ?"),
            _("Tu peux créer et gérer une fiche en ligne à distance. Avant de choisir une formule payante, vérifie les moyens de paiement disponibles. La connexion WhatsApp Business dépend aussi de ton pays, de ton numéro et des règles Meta."),
        ),
        (
            _("Comment connecter mon numéro WhatsApp Business ?"),
            _("Avec Business ou Premium, lance la connexion depuis ton compte E-Shelle. Prépare ton numéro et tes accès Meta. Notre équipe peut t’aider à suivre les étapes."),
        ),
        (
            _("Est-ce que mon numéro peut être bloqué ?"),
            _("Meta peut limiter les envois ou suspendre un numéro. Demande l’accord de tes contacts, utilise les modèles requis et respecte les demandes de désinscription."),
        ),
        (
            _("L’agent IA remplace-t-il mon personnel ?"),
            _("L’agent répond aux questions courantes à partir de ta fiche et de tes offres. Ton équipe garde la main sur les décisions et les demandes qui exigent une validation."),
        ),
        (
            _("Dans quelle devise est-ce que je paie ?"),
            _("Les forfaits sont facturés en F CFA. L’équivalent en euros est indicatif. Les moyens disponibles s’affichent lors de l’activation. Tu conviens du paiement et de la livraison directement avec tes clients."),
        ),
        (
            _("Puis-je gérer mon activité en Afrique depuis l’étranger ?"),
            _("Oui. Tu peux créer et gérer ta fiche depuis Paris, Bruxelles, Londres ou Montréal et consulter les vues et les clics dans ton tableau de bord."),
        ),
        (
            _("Puis-je arrêter après 30 jours ?"),
            _("Les formules payantes sont activées pour 30 jours. Vérifie les conditions de renouvellement affichées au moment de l’activation."),
        ),
    )
