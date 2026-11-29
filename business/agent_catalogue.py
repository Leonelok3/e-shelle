"""Catalogue public des produits et des agents présents dans E-Shelle."""

import unicodedata
from typing import NamedTuple

from django.conf import settings
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_safe
from django.views.decorators.vary import vary_on_cookie


class Entry(NamedTuple):
    name: str
    description: str
    route: str = ""
    access: str = ""
    arsenal_key: str = ""
    public_setting: str = ""


class Group(NamedTuple):
    slug: str
    title: str
    summary: str
    entries: tuple[Entry, ...]
    featured: str = ""


GROUPS = (
    Group("ventes", "Ventes et rendez-vous", "Suivre la conversation jusqu’à la commande, au paiement ou à la visite.", (
        Entry("Vendeur WhatsApp et vocal", "Répondez sur votre catalogue, préparez des commandes et traitez les notes vocales selon vos réglages.", "whatsapp_seller_landing"),
        Entry("Catalogue et import WhatsApp", "Préparez des brouillons d’articles depuis les messages transférés au numéro d’import configuré.", "business:agents_home", "business"),
        Entry("Agent Rendez-vous", "Proposez des créneaux, confirmez les réservations et gérez les reports depuis l’agenda relié.", "business:agents_home", "business"),
        Entry("Conseiller immobilier", "Présentez les biens publiés de votre agence, qualifiez la demande et proposez un créneau de visite.", "immobilier:offres_agences"),
        Entry("Commandes, stock et paiements", "Suivez les commandes, la disponibilité, le règlement, les reçus et l’expédition.", "business:agents_home", "business"),
        Entry("CRM, devis et SAV", "Préparez les devis à valider et transmettez les demandes qui nécessitent une reprise par votre équipe.", "business:agents_home", "business"),
        Entry("Rappels, suivis et alertes", "Configurez les rappels de rendez-vous et les suivis de commande. Gérez les demandes de disponibilité.", "business:agents_home", "business"),
        Entry("Mise en route et pilotage", "Connectez votre numéro, testez les agents et suivez les résultats par offre.", "business:agents_home", "business"),
        Entry("Agent Livraison Client", "Préparez depuis votre fiche le kit client avec les éléments de présence en ligne et de communication.", "business:dashboard", "business", "livraison-client"),
    ), "Vendeur WhatsApp et vocal"),
    Group("visibilite", "Marketing et visibilité", "Préparer les campagnes, les visuels et la visibilité de vos offres.", (
        Entry("Studio Social", "Préparez les briefs, déclinez vos publications et organisez le calendrier de vos réseaux.", "social_studio:index", "account"),
        Entry("Agent Opportunités Marketing", "Repérez les créneaux libres et les retours en stock pour préparer une campagne et suivre ses résultats.", "social_studio:opportunities", "account"),
        Entry("Marketing WhatsApp Business", "Préparez les campagnes de votre fiche pour les contacts consentants et consultez les résultats.", "whatsapp_commerce:campaigns_home", "business"),
        Entry("AdGen Studio", "Préparez les textes publicitaires, exportez vos montages et comparez les résultats des versions reliées à vos offres.", "adgen:dashboard", "account", "adgen", "ADGEN_PUBLIC_URL"),
        Entry("Audio Studio", "Préparez une voix-off ou une ambiance musicale et associez-les à une campagne AdGen.", "adgen:studio_audio", "account", "audio"),
        Entry("Visibilité locale et produit", "Complétez votre vitrine et relisez les descriptions d’offres générées avant leur publication.", "business:agents_home", "business"),
        Entry("Générateur IA", "Utilisez des modèles de génération de texte et retrouvez les contenus produits dans votre historique.", "ai_engine:generateur", "account"),
        Entry("Communication E-Shelle", "Consultez les offres et supports pour la communication et la prospection de terrain.", "business:eshelle_communication"),
    ), "AdGen Studio"),
    Group("assistants", "Assistants et outils de l’équipe", "Les assistants E-Shelle et les outils métier de l’Arsenal IA.", (
        Entry("Agent IA Central", "Décrivez ce que vous cherchez et retrouvez les services ou les offres E-Shelle adaptés.", "chat:home", "", "central"),
        Entry("E-Shelle AI", "Discutez avec l’assistant, préparez vos contenus et utilisez les outils de création d’images et de vidéo selon votre accès.", "eshelle_ai:chat", "account", public_setting="AI_PUBLIC_URL"),
        Entry("Agent Prospection", "Qualifie les prospects, prépare des relances et suit leur progression commerciale.", "commercial_agent:dashboard", "team", "prospection"),
        Entry("Agent WhatsApp", "Prépare les campagnes internes, leurs modèles et le suivi de livraison.", "whatsapp_agent:wa_dashboard", "team", "whatsapp"),
        Entry("Agent Facebook", "Prépare, planifie et suit les publications Facebook des différentes activités E-Shelle.", "facebook_agent:dashboard", "team", "facebook"),
        Entry("Agent SEO Local", "Analyse les pages, le référencement local, les données structurées et les pistes de visibilité.", "seo_agent:dashboard", "team", "seo"),
        Entry("Agent Fidélisation", "Repère les prestataires à relancer et prépare des suggestions de suivi.", "business:ai_arsenal#agent-fidelisation", "team", "fidelisation"),
        Entry("Agent Opportunités", "Repère les recherches sans résultat et les transforme en opportunités de recrutement ou de vente.", "business:ai_arsenal#agent-opportunites", "team", "opportunites"),
        Entry("Agent Import Shopify · ExProd", "Compare les produits fournisseurs, prépare les marges et accompagne l’import en brouillon.", "lebelage_importer:dashboard", "team", "shopify"),
        Entry("Phone OCR", "Extrait les numéros depuis des images pour préparer une liste de contacts à vérifier.", "phone_ocr_agent:dashboard", "team"),
        Entry("Meta Tech Provider", "Suit l’état des connexions WhatsApp Business et des numéros des prestataires.", "whatsapp_commerce:tech_provider_dashboard", "team"),
    ), "Agent IA Central"),
    Group("applications", "Applications pour les entreprises", "Les logiciels pour présenter une activité, vendre, s’équiper et développer son réseau.", (
        Entry("Fiches Business", "Gérez votre profil, votre catalogue et les résultats de votre vitrine.", "business:dashboard", "account"),
        Entry("Création de fiche", "Confiez la préparation de votre vitrine professionnelle à l’équipe E-Shelle.", "done_for_you_landing"),
        Entry("Shelle Premium", "Demandez la création d’une carte de prestataire et présentez votre activité.", "shelle_premium:formulaire"),
        Entry("Boutique numérique", "Parcourez les ebooks, logiciels, cours et modèles à télécharger.", "boutique:index", public_setting="BOUTIQUE_PUBLIC_URL"),
        Entry("Boutique en ligne", "Découvrez la vitrine de vente et le parcours de contact pour les commerces.", "shop_landing"),
        Entry("Services Web E-Shelle", "Consultez les services de création de sites, de boutiques et d’automatisation.", "services:index", public_setting="SERVICES_PUBLIC_URL"),
        Entry("Création SaaS", "Présentez votre besoin pour une application métier personnalisée.", "saas_landing"),
        Entry("Business Key", "Découvrez le programme partenaire, les liens de recommandation et le suivi des commissions.", "business:partner"),
        Entry("Annuaire local", "Explorez les fiches des prestataires par ville et activité.", "business:geo_index"),
        Entry("OCD LIVE", "Réservez un passage en direct pour présenter une activité ou une offre.", "ocd_live:index", public_setting="OCD_LIVE_PUBLIC_URL"),
        Entry("Artist Hub", "Inscrivez-vous aux castings et suivez votre candidature.", "artist_hub:casting:index"),
        Entry("TIBO", "Parcourez le catalogue de la boutique et retrouvez votre panier et vos commandes.", "tibo:home"),
        Entry("Espace E-Shelle", "Accédez au tableau de bord de votre compte et aux applications associées.", "/dashboard/", "account"),
    )),
    Group("services-locaux", "Services et marchés locaux", "Les applications sectorielles de l’écosystème E-Shelle.", (
        Entry("E-Shelle Resto", "Trouvez des restaurants et consultez leurs menus et coordonnées.", "resto:home", public_setting="RESTO_PUBLIC_URL"),
        Entry("Immobilier Cameroun", "Parcourez les biens à vendre ou à louer et contactez les annonceurs.", "immobilier:liste_biens", public_setting="IMMOBILIER_PUBLIC_URL"),
        Entry("SalonHub", "Trouvez un salon et consultez ses services ou ses créneaux.", "salons:home", public_setting="SALONHUB_PUBLIC_URL"),
        Entry("E-Shelle Market", "Achetez ou vendez via les petites annonces, leurs catégories et les profils vendeurs.", "annonces:liste_annonces", public_setting="MARKET_PUBLIC_URL"),
        Entry("E-Shelle Auto", "Découvrez les annonces de véhicules et de pièces automobiles.", "auto:liste_vehicules", public_setting="AUTO_PUBLIC_URL"),
        Entry("Auto-école", "Trouvez une école de conduite et explorez les cours de préparation.", "auto_ecole:home"),
        Entry("Artisans", "Trouvez un artisan, consultez ses réalisations et envoyez une demande de travaux.", "artisans:accueil"),
        Entry("E-Shelle Agro", "Découvrez les produits, producteurs, appels d’offres et prix de marché.", "agro:accueil", public_setting="AGRO_PUBLIC_URL"),
        Entry("Assistant IA Agro", "Posez une question sur le marché agricole, ses acteurs ou ses produits.", "agro:assistant_ia"),
        Entry("E-Shelle Gaz", "Trouvez les dépôts de gaz et leurs informations de livraison.", "gaz:accueil", public_setting="GAZ_PUBLIC_URL"),
        Entry("E-Shelle Pharma", "Recherchez des pharmacies, des médicaments et les disponibilités renseignées.", "pharma:accueil", public_setting="PHARMA_PUBLIC_URL"),
        Entry("E-Shelle Santé", "Découvrez les professionnels et les offres de santé répertoriés.", "sante:accueil", public_setting="SANTE_PUBLIC_URL"),
        Entry("E-Shelle Pressing", "Trouvez un pressing et consultez ses services de nettoyage ou livraison.", "pressing:accueil", public_setting="PRESSING_PUBLIC_URL"),
        Entry("E-Shelle Jobs", "Consultez les offres d’emploi, de stage et de mission.", "jobs:accueil", public_setting="JOBS_PUBLIC_URL"),
        Entry("E-Shelle Transport", "Recherchez des trajets interurbains et des offres de covoiturage.", "transport:accueil", public_setting="TRANSPORT_PUBLIC_URL"),
        Entry("Simplo", "Accédez à l’application de transport, de courses et de livraison.", "/simplo/", public_setting="SIMPLO_PUBLIC_URL"),
        Entry("Njangi Digital", "Organisez un groupe de tontine et suivez ses activités.", "njangi:landing", public_setting="NJANGI_PUBLIC_URL"),
        Entry("Tchaslucpay", "Gérez les collectes, comptes et transactions. Les équipes disposent d’outils anti-fraude, de supervision et de coaching des collecteurs.", "/tchaslucpay/", public_setting="TCHASLUCPAY_PUBLIC_URL"),
        Entry("E-Shelle Love", "Découvrez l’application de rencontres et ses fonctionnalités de mise en relation.", "rencontres:accueil", public_setting="LOVE_PUBLIC_URL"),
        Entry("Coach Love", "Retrouvez l’espace de coaching intégré au parcours de rencontres.", "rencontres:coach", "account"),
    )),
    Group("apprentissage", "Apprentissage et mobilité", "Les plateformes de formation, les coachs et les outils de candidature.", (
        Entry("Formations E-Shelle", "Explorez les formations en ligne et les parcours de votre compte.", "formations:catalogue", public_setting="FORMATIONS_PUBLIC_URL"),
        Entry("EduCam Pro · MAPEX", "Préparez les examens camerounais avec des cours et des exercices.", "edu:landing", public_setting="MAPEX_PUBLIC_URL"),
        Entry("MathCM", "Révisez les mathématiques par classe, leçon et chapitre.", "math_cm:accueil", public_setting="MATHS_PUBLIC_URL"),
        Entry("Espace Langues", "Retrouvez les parcours de langues et les préparations aux examens.", "langues_hub", public_setting="LANGUES_PUBLIC_URL"),
        Entry("EnglishPrep", "Suivez des leçons d’anglais et préparez vos examens.", "englishprep:dashboard", "account", public_setting="ANGLAIS_PUBLIC_URL"),
        Entry("Coach IA anglais", "Entraînez-vous avec l’assistant intégré à EnglishPrep.", "englishprep:ai_coach", "account"),
        Entry("E-Shelle Allemagne", "Explorez les cours, examens et parcours pour préparer un projet en Allemagne.", "allemagne_hub"),
        Entry("Coach IA allemand", "Travaillez votre allemand avec le coach du module de langue.", "germanprep:ai_coach", "account"),
        Entry("Espace Italie", "Suivez les cours d’italien classés par niveau.", "italian_courses:category_list", public_setting="ITALIEN_PUBLIC_URL"),
        Entry("Préparation aux tests", "Préparez les examens de langue et accédez aux exercices par compétence.", "preparation_tests:home", public_setting="PREP_PUBLIC_URL"),
        Entry("Coach IA de français", "Échangez avec le coach du module de préparation aux examens de français.", "preparation_tests:ai_coach", "account"),
        Entry("Mon coach · TCF et TEF", "Travaillez vos compétences et retrouvez les explications dans le parcours guidé.", "preparation_tests:learning_center", "account"),
        Entry("TCF du jour", "Entraînez-vous sur les épreuves quotidiennes proposées dans E-Shelle.", "preparation_tests:tcf_daily"),
        Entry("Immigration97 · Espace Canada", "Explorez les ressources et parcours de préparation à un projet Canada.", "canada_landing"),
        Entry("Coach immigration Canada", "Préparez votre projet avec l’assistant du parcours Canada.", "canada_resume:immigration_coach", "account"),
        Entry("CV Canada", "Préparez votre profil et générez vos documents de candidature.", "canada_resume:dashboard", "account"),
        Entry("Simulateur d’entretien Canada", "Entraînez-vous à répondre aux questions d’entretien du parcours Canada.", "canada_resume:interview_simulation", "account"),
        Entry("Ausbildung et opportunités Allemagne", "Explorez les offres et les ressources de candidature en Allemagne.", "germany_opportunities:catalogue"),
        Entry("Simulateur d’entretien Allemagne", "Préparez un entretien dans l’espace dédié aux candidatures en Allemagne.", "germany_opportunities:interview_simulator_hub", "account"),
        Entry("Lebenslauf · CV Allemagne", "Préparez un CV et une lettre adaptés à votre candidature.", "lebenslauf:dashboard", "account"),
    )),
    Group("projets", "Projets techniques", "Les outils présents dans le dépôt avec un parcours autonome.", (
        Entry("VideoStory Local AI", "Prépare des scénarios, des scènes, des voix, des sous-titres et des montages dans un studio indépendant.", "/avatar/", "team"),
        Entry("Shellbot", "Assistant WhatsApp autonome pour configurer des parcours par entreprise.", access="local"),
        Entry("Import de contacts WhatsApp", "Utilitaire local pour importer des listes de contacts autorisés dans E-Shelle.", access="local"),
        Entry("Avatar IA", "Prépare une présentation vidéo à partir d’un texte, d’une voix et d’un avatar de référence.", "/avatar/", "team"),
    )),
)

ACCESS_LABELS = {"team": "Accès équipe", "account": "Avec un compte", "business": "Espace prestataire", "local": "Projet local"}


def _searchable(text):
    return "".join(char for char in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(char))


def _entry_url(entry, is_staff):
    if not entry.route or (entry.access == "team" and not is_staff):
        return ""
    if entry.public_setting:
        public_url = getattr(settings, entry.public_setting, "")
        if public_url:
            return public_url
    if entry.route.startswith("/"):
        return entry.route
    route, separator, fragment = entry.route.partition("#")
    return reverse(route) + separator + fragment


@require_safe
@vary_on_cookie
def public_agent_catalogue(request):
    query = request.GET.get("q", "").strip()[:100]
    terms = _searchable(query).split()
    is_staff = request.user.is_active and request.user.is_staff
    groups = []
    for group in GROUPS:
        entries = []
        for entry in group.entries:
            text = _searchable(f"{entry.name} {entry.description}")
            if all(term in text for term in terms):
                entries.append({
                    "name": entry.name, "description": entry.description,
                    "url": _entry_url(entry, is_staff),
                    "access": ACCESS_LABELS.get(entry.access, ""),
                    "featured": entry.name == group.featured,
                })
        if entries:
            groups.append({"slug": group.slug, "title": group.title, "summary": group.summary, "entries": entries})
    return render(request, "business/public_agents.html", {
        "catalogue_groups": groups, "query": query, "result_count": sum(len(group["entries"]) for group in groups),
    })
