from django.urls import reverse
from django.utils.text import slugify
from django.utils.translation import get_language


def _reply(module, message, url="", label="", results=None):
    return {"module": module, "message": message, "redirect": bool(url),
            "redirect_url": url, "redirect_label": label, "results": results or []}


def guided_route(query, user, legacy_module):
    """Handle public shortcuts and scoped catalogue searches without a paid model."""
    english = (get_language() or "fr").startswith("en")
    phrase = " " + slugify(query).replace("-", " ") + " "

    def mentions(*values):
        return any(f" {value} " in phrase for value in values)

    if phrase.strip() in {"bonjour", "salut", "bonsoir", "hello", "hi", "hey", "merci", "thanks", "thank you"}:
        return _reply("general", "I can help you find a local offer, publish a business listing or open a creation studio. What do you need?"
                      if english else "Je peux t’aider à trouver une offre près de chez toi, à publier une fiche ou à ouvrir un studio de création. Que souhaites-tu faire ?")

    if legacy_module == "business_onboarding" or mentions(
        "creer ma fiche", "creer une fiche", "publier ma fiche", "inscrire mon entreprise", "inscrire mon etablissement",
        "create my listing", "create a listing", "create my free listing", "free business listing",
        "publish my listing", "list my business", "register my business",
    ):
        url = reverse("business:onboarding", query={"plan": "free"})
        if not getattr(user, "is_authenticated", False):
            url = reverse("accounts:register", query={"next": url})
        return _reply("business_onboarding", "Start with a free listing for your products, menu or services."
                      if english else "Commence par une fiche gratuite pour présenter tes produits, ton menu ou tes services.",
                      url, "Create my free listing" if english else "Créer ma fiche gratuite")
    if mentions("studio social", "social studio", "calendrier editorial", "content calendar"):
        return _reply("adgen", "Open Social Studio to plan your content." if english else "Ouvre Studio Social pour préparer tes contenus.",
                      reverse("social_studio:index"), "Open Social Studio" if english else "Ouvrir Studio Social")
    if mentions("studio video", "video studio", "video publicitaire", "video ad", "video ads"):
        return _reply("adgen", "Open the video studio to prepare an advert for your business."
                      if english else "Ouvre le studio vidéo pour préparer une publicité pour ton entreprise.",
                      reverse("video_ads_landing"), "Explore video ads" if english else "Découvrir le studio vidéo")
    if mentions("adgen", "studio de creation", "where can i create", "ou creer", "ou faire") and (
        legacy_module == "adgen" or mentions("adgen", "studio de creation", "image", "visual", "logo")
    ):
        return _reply("adgen", "AdGen Studio helps you prepare a visual for your business."
                      if english else "AdGen Studio t’aide à préparer un visuel pour ton entreprise.",
                      reverse("adgen:dashboard"), "Open AdGen Studio" if english else "Ouvrir AdGen Studio")
    if mentions("agent ia whatsapp", "agent whatsapp", "whatsapp ai agent", "ai agents", "agents ia"):
        return _reply("general", "See the available AI agents and what they can do."
                      if english else "Découvre les agents IA disponibles et leurs fonctionnalités.",
                      reverse("public_agents"), "Explore AI agents" if english else "Voir les agents IA")

    if legacy_module in {"resto", "auto", "immobilier", "services"} or (
        (english or legacy_module == "general")
        and mentions("looking for", "i need", "i want", "find", "cherche", "je veux", "besoin d un", "besoin d une")
    ):
        return _discovery_route(query, english, legacy_module)
    return None


def _discovery_route(query, english, legacy_module):
    from business.customer_assistant import interpret_request, search_public_offers

    sector = legacy_module if legacy_module in {"resto", "auto", "immobilier", "services"} else ""
    criteria = interpret_request({"question": query, "country": "", "city": "", "district": "",
                                  "sector": sector, "budget": None, "currency": ""}, use_ai=False)
    if not (criteria.sector or criteria.country or criteria.city or criteria.district):
        return None
    offers, providers = search_public_offers(criteria)
    results = [{"title": row["name"], "subtitle": row["location"],
                "details": row["price"] or row["price_label"], "url": row["url"],
                "primary_url": row["contact_url"], "primary_label": "Contact" if english else "Contacter"}
               for row in (offers + providers)[:5]]
    search_url = reverse("business:discover_assistant", query={
        "question": query[:320], "country": criteria.country, "city": criteria.city, "district": criteria.district,
        "sector": criteria.sector,
    })
    if results:
        message = "Here are published matches for your search." if english else "Voici des résultats publiés qui correspondent à ta recherche."
    else:
        message = ("I found no published matches. Try broadening the filters in the assisted search." if english
                   else "Je n’ai trouvé aucun résultat publié. Tu peux élargir les filtres dans la recherche assistée.")
    return _reply(criteria.sector or "general", message, search_url,
                  "Open assisted search" if english else "Ouvrir la recherche assistée", results)
