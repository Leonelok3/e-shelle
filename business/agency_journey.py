"""Starting points for clients exploring the E-Shelle AI agency."""

GOALS = {
    "appels": {
        "route": "public_agents",
        "fragment": "#appels-whatsapp",
        "fr": {
            "title": "Faire répondre aux appels WhatsApp",
            "summary": "Un assistant vocal accueille tes clients en français, en anglais ou en portugais et répond à partir de ta fiche.",
            "setup": "Connecte ton numéro WhatsApp Business puis demande un pilote à E-Shelle.",
            "measure": "Les appels pris et les réponses vérifiées pendant le pilote.",
            "demo": "Voir un exemple d’appel",
        },
        "en": {
            "title": "Answer WhatsApp calls",
            "summary": "A voice assistant greets customers in French, English or Portuguese and answers using your listing.",
            "setup": "Connect your WhatsApp Business number and ask E-Shelle to set up a pilot.",
            "measure": "Calls answered and answers verified during the pilot.",
            "demo": "See a sample call",
        },
    },
    "commandes": {
        "route": "whatsapp_seller_landing",
        "fr": {
            "title": "Traiter les demandes et commandes",
            "summary": "Un agent répond à partir de ton catalogue et prépare les commandes sur WhatsApp.",
            "setup": "Publie tes offres et tes prix, puis teste les réponses de l’agent avec ton équipe.",
            "measure": "Les demandes qui aboutissent à une commande confirmée.",
            "demo": "Voir l’agent vendeur WhatsApp",
        },
        "en": {
            "title": "Handle enquiries and orders",
            "summary": "An agent answers from your catalogue and prepares orders on WhatsApp.",
            "setup": "Publish your offers and prices, then test the agent’s replies with your team.",
            "measure": "Enquiries that turn into confirmed orders.",
            "demo": "See the WhatsApp sales agent",
        },
    },
    "rendez-vous": {
        "route": "immobilier:offres_agences",
        "fr": {
            "title": "Réserver des rendez-vous",
            "summary": "Un agent recueille les informations utiles et propose les créneaux disponibles.",
            "setup": "Renseigne tes horaires et définis les demandes que ton équipe doit reprendre.",
            "measure": "Les rendez-vous confirmés à partir des demandes reçues.",
            "demo": "Voir l’exemple des visites immobilières",
        },
        "en": {
            "title": "Book appointments",
            "summary": "An agent gathers the relevant details and offers available time slots.",
            "setup": "Set your hours and decide which requests your team should take over.",
            "measure": "Confirmed appointments from incoming requests.",
            "demo": "See the property viewing example",
        },
    },
    "visibilite": {
        "route": "video_ads_landing",
        "fr": {
            "title": "Faire connaître une offre",
            "summary": "Les outils de campagne et le studio vidéo t’aident à présenter une offre et à suivre les réactions.",
            "setup": "Choisis une offre, prépare un contenu et valide-le avant de le publier.",
            "measure": "Les demandes reçues pour cette offre après publication.",
            "demo": "Voir le studio vidéo publicitaire",
        },
        "en": {
            "title": "Get an offer noticed",
            "summary": "Campaign tools and the video studio help you present an offer and track the response.",
            "setup": "Choose one offer, prepare a piece of content and approve it before publishing.",
            "measure": "Enquiries about that offer after publication.",
            "demo": "See the advertising video studio",
        },
    },
}


def agency_goals(language):
    language = "en" if language == "en" else "fr"
    return {
        key: {"key": key, "route": goal["route"], "fragment": goal.get("fragment", ""), **goal[language]}
        for key, goal in GOALS.items()
    }
