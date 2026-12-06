"""Catalogue public des produits et des agents présents dans E-Shelle."""

import unicodedata
from typing import NamedTuple

from django.conf import settings
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext, gettext_noop
from django.views.decorators.http import require_safe
from django.views.decorators.vary import vary_on_cookie

from .agency_journey import agency_goals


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
    Group("ventes", gettext_noop("Ventes et rendez-vous"), gettext_noop("Suivre la conversation jusqu’à la commande, au paiement ou à la visite."), (
        Entry(gettext_noop("Pilotage PME"), gettext_noop("Choisissez une priorité à partir des dossiers et des chiffres de votre fiche, puis préparez un brouillon avec un agent métier."), "business:agents_home", "business"),
        Entry(gettext_noop("Vendeur WhatsApp et vocal"), gettext_noop("Répondez sur votre catalogue, préparez des commandes et traitez les notes vocales selon vos réglages."), "whatsapp_seller_landing"),
        Entry(gettext_noop("Catalogue et import WhatsApp"), gettext_noop("Préparez des brouillons d’articles depuis les messages transférés au numéro d’import configuré."), "business:agents_home", "business"),
        Entry(gettext_noop("Agent Rendez-vous"), gettext_noop("Proposez des créneaux, confirmez les réservations et gérez les reports depuis l’agenda relié."), "business:agents_home", "business"),
        Entry(gettext_noop("Conseiller immobilier"), gettext_noop("Présentez les biens publiés de votre agence, qualifiez la demande et proposez un créneau de visite."), "immobilier:offres_agences"),
        Entry(gettext_noop("Commandes, stock et paiements"), gettext_noop("Suivez les commandes, la disponibilité, le règlement, les reçus et l’expédition."), "business:agents_home", "business"),
        Entry(gettext_noop("CRM, devis et SAV"), gettext_noop("Préparez les devis à valider et transmettez les demandes qui nécessitent une reprise par votre équipe."), "business:agents_home", "business"),
        Entry(gettext_noop("Rappels, suivis et alertes"), gettext_noop("Configurez les rappels de rendez-vous et les suivis de commande. Gérez les demandes de disponibilité."), "business:agents_home", "business"),
        Entry(gettext_noop("Mise en route et pilotage"), gettext_noop("Connectez votre numéro, testez les agents et suivez les résultats par offre."), "business:agents_home", "business"),
        Entry(gettext_noop("Agent Livraison Client"), gettext_noop("Préparez depuis votre fiche le kit client avec les éléments de présence en ligne et de communication."), "business:dashboard", "business", "livraison-client"),
    ), "Vendeur WhatsApp et vocal"),
    Group("visibilite", gettext_noop("Marketing et visibilité"), gettext_noop("Préparer les campagnes, les visuels et la visibilité de vos offres."), (
        Entry(gettext_noop("Studio Social"), gettext_noop("Préparez les briefs, déclinez vos publications et organisez le calendrier de vos réseaux."), "social_studio:index", "account"),
        Entry(gettext_noop("Agent Opportunités Marketing"), gettext_noop("Repérez les créneaux libres et les retours en stock pour préparer une campagne et suivre ses résultats."), "social_studio:opportunities", "account"),
        Entry(gettext_noop("Marketing WhatsApp Business"), gettext_noop("Préparez les campagnes de votre fiche pour les contacts consentants et consultez les résultats."), "whatsapp_commerce:campaigns_home", "business"),
        Entry("AdGen Studio", gettext_noop("Préparez les textes publicitaires, exportez vos montages et comparez les résultats des versions reliées à vos offres."), "adgen:dashboard", "account", "adgen", "ADGEN_PUBLIC_URL"),
        Entry("Audio Studio", gettext_noop("Préparez une voix-off ou une ambiance musicale et associez-les à une campagne AdGen."), "adgen:studio_audio", "account", "audio"),
        Entry(gettext_noop("Visibilité locale et produit"), gettext_noop("Complétez votre vitrine et relisez les descriptions d’offres générées avant leur publication."), "business:agents_home", "business"),
        Entry(gettext_noop("Générateur IA"), gettext_noop("Utilisez des modèles de génération de texte et retrouvez les contenus produits dans votre historique."), "ai_engine:generateur", "account"),
        Entry(gettext_noop("Communication E-Shelle"), gettext_noop("Consultez les offres et supports pour la communication et la prospection de terrain."), "business:eshelle_communication"),
    ), "AdGen Studio"),
    Group("assistants", gettext_noop("Assistants et outils de l’équipe"), gettext_noop("Les assistants E-Shelle et les outils métier de l’Arsenal IA."), (
        Entry(gettext_noop("Agent IA Central"), gettext_noop("Décrivez ce que vous cherchez et retrouvez les services ou les offres E-Shelle adaptés."), "chat:home", "", "central"),
        Entry("E-Shelle AI", gettext_noop("Discutez avec l’assistant, préparez vos contenus et utilisez les outils de création d’images et de vidéo selon votre accès."), "eshelle_ai:chat", "account", public_setting="AI_PUBLIC_URL"),
        Entry(gettext_noop("Agent Prospection"), gettext_noop("Qualifie les prospects, prépare des relances et suit leur progression commerciale."), "commercial_agent:dashboard", "team", "prospection"),
        Entry(gettext_noop("Agent WhatsApp"), gettext_noop("Prépare les campagnes internes, leurs modèles et le suivi de livraison."), "whatsapp_agent:wa_dashboard", "team", "whatsapp"),
        Entry(gettext_noop("Agent Facebook"), gettext_noop("Prépare, planifie et suit les publications Facebook des différentes activités E-Shelle."), "facebook_agent:dashboard", "team", "facebook"),
        Entry(gettext_noop("Agent SEO Local"), gettext_noop("Analyse les pages, le référencement local, les données structurées et les pistes de visibilité."), "seo_agent:dashboard", "team", "seo"),
        Entry(gettext_noop("Agent Fidélisation"), gettext_noop("Repère les prestataires à relancer et prépare des suggestions de suivi."), "business:ai_arsenal#agent-fidelisation", "team", "fidelisation"),
        Entry(gettext_noop("Agent Opportunités"), gettext_noop("Repère les recherches sans résultat et les transforme en opportunités de recrutement ou de vente."), "business:ai_arsenal#agent-opportunites", "team", "opportunites"),
        Entry(gettext_noop("Agent Import Shopify · ExProd"), gettext_noop("Compare les produits fournisseurs, prépare les marges et accompagne l’import en brouillon."), "lebelage_importer:dashboard", "team", "shopify"),
        Entry("Phone OCR", gettext_noop("Extrait les numéros depuis des images pour préparer une liste de contacts à vérifier."), "phone_ocr_agent:dashboard", "team"),
        Entry("Meta Tech Provider", gettext_noop("Suit l’état des connexions WhatsApp Business et des numéros des prestataires."), "whatsapp_commerce:tech_provider_dashboard", "team"),
    ), "Agent IA Central"),
    Group("applications", gettext_noop("Applications pour les entreprises"), gettext_noop("Les logiciels pour présenter une activité, vendre, s’équiper et développer son réseau."), (
        Entry(gettext_noop("Fiches Business"), gettext_noop("Gérez votre profil, votre catalogue et les résultats de votre vitrine."), "business:dashboard", "account"),
        Entry(gettext_noop("Création de fiche"), gettext_noop("Confiez la préparation de votre vitrine professionnelle à l’équipe E-Shelle."), "done_for_you_landing"),
        Entry("Shelle Premium", gettext_noop("Demandez la création d’une carte de prestataire et présentez votre activité."), "shelle_premium:formulaire"),
        Entry(gettext_noop("Boutique numérique"), gettext_noop("Parcourez les ebooks, logiciels, cours et modèles à télécharger."), "boutique:index", public_setting="BOUTIQUE_PUBLIC_URL"),
        Entry(gettext_noop("Boutique en ligne"), gettext_noop("Découvrez la vitrine de vente et le parcours de contact pour les commerces."), "shop_landing"),
        Entry(gettext_noop("Services Web E-Shelle"), gettext_noop("Consultez les services de création de sites, de boutiques et d’automatisation."), "services:index", public_setting="SERVICES_PUBLIC_URL"),
        Entry(gettext_noop("Création SaaS"), gettext_noop("Présentez votre besoin pour une application métier personnalisée."), "saas_landing"),
        Entry("Business Key", gettext_noop("Découvrez le programme partenaire, les liens de recommandation et le suivi des commissions."), "business:partner"),
        Entry(gettext_noop("Annuaire local"), gettext_noop("Explorez les fiches des prestataires par ville et activité."), "business:geo_index"),
        Entry("OCD LIVE", gettext_noop("Réservez un passage en direct pour présenter une activité ou une offre."), "ocd_live:index", public_setting="OCD_LIVE_PUBLIC_URL"),
        Entry("Artist Hub", gettext_noop("Inscrivez-vous aux castings et suivez votre candidature."), "artist_hub:casting:index"),
        Entry("TIBO", gettext_noop("Parcourez le catalogue de la boutique et retrouvez votre panier et vos commandes."), "tibo:home"),
        Entry(gettext_noop("Espace E-Shelle"), gettext_noop("Accédez au tableau de bord de votre compte et aux applications associées."), "/dashboard/", "account"),
    )),
    Group("services-locaux", gettext_noop("Services et marchés locaux"), gettext_noop("Les applications sectorielles de l’écosystème E-Shelle."), (
        Entry("E-Shelle Resto", gettext_noop("Trouvez des restaurants et consultez leurs menus et coordonnées."), "resto:home", public_setting="RESTO_PUBLIC_URL"),
        Entry(gettext_noop("Immobilier Cameroun"), gettext_noop("Parcourez les biens à vendre ou à louer et contactez les annonceurs."), "immobilier:liste_biens", public_setting="IMMOBILIER_PUBLIC_URL"),
        Entry("SalonHub", gettext_noop("Trouvez un salon et consultez ses services ou ses créneaux."), "salons:home", public_setting="SALONHUB_PUBLIC_URL"),
        Entry("E-Shelle Market", gettext_noop("Achetez ou vendez via les petites annonces, leurs catégories et les profils vendeurs."), "annonces:liste_annonces", public_setting="MARKET_PUBLIC_URL"),
        Entry("E-Shelle Auto", gettext_noop("Découvrez les annonces de véhicules et de pièces automobiles."), "auto:liste_vehicules", public_setting="AUTO_PUBLIC_URL"),
        Entry(gettext_noop("Auto-école"), gettext_noop("Trouvez une école de conduite et explorez les cours de préparation."), "auto_ecole:home"),
        Entry(gettext_noop("Artisans"), gettext_noop("Trouvez un artisan, consultez ses réalisations et envoyez une demande de travaux."), "artisans:accueil"),
        Entry("E-Shelle Agro", gettext_noop("Découvrez les produits, producteurs, appels d’offres et prix de marché."), "agro:accueil", public_setting="AGRO_PUBLIC_URL"),
        Entry(gettext_noop("Assistant IA Agro"), gettext_noop("Posez une question sur le marché agricole, ses acteurs ou ses produits."), "agro:assistant_ia"),
        Entry(gettext_noop("E-Shelle Gaz"), gettext_noop("Trouvez les dépôts de gaz et leurs informations de livraison."), "gaz:accueil", public_setting="GAZ_PUBLIC_URL"),
        Entry("E-Shelle Pharma", gettext_noop("Recherchez des pharmacies, des médicaments et les disponibilités renseignées."), "pharma:accueil", public_setting="PHARMA_PUBLIC_URL"),
        Entry(gettext_noop("E-Shelle Santé"), gettext_noop("Découvrez les professionnels et les offres de santé répertoriés."), "sante:accueil", public_setting="SANTE_PUBLIC_URL"),
        Entry(gettext_noop("E-Shelle Pressing"), gettext_noop("Trouvez un pressing et consultez ses services de nettoyage ou livraison."), "pressing:accueil", public_setting="PRESSING_PUBLIC_URL"),
        Entry("E-Shelle Jobs", gettext_noop("Consultez les offres d’emploi, de stage et de mission."), "jobs:accueil", public_setting="JOBS_PUBLIC_URL"),
        Entry("E-Shelle Transport", gettext_noop("Recherchez des trajets interurbains et des offres de covoiturage."), "transport:accueil", public_setting="TRANSPORT_PUBLIC_URL"),
        Entry("Simplo", gettext_noop("Accédez à l’application de transport, de courses et de livraison."), "/simplo/", public_setting="SIMPLO_PUBLIC_URL"),
        Entry("Njangi Digital", gettext_noop("Organisez un groupe de tontine et suivez ses activités."), "njangi:landing", public_setting="NJANGI_PUBLIC_URL"),
        Entry("Tchaslucpay", gettext_noop("Gérez les collectes, comptes et transactions. Les équipes disposent d’outils anti-fraude, de supervision et de coaching des collecteurs."), "/tchaslucpay/", public_setting="TCHASLUCPAY_PUBLIC_URL"),
        Entry("E-Shelle Love", gettext_noop("Découvrez l’application de rencontres et ses fonctionnalités de mise en relation."), "rencontres:accueil", public_setting="LOVE_PUBLIC_URL"),
        Entry(gettext_noop("Coach Love"), gettext_noop("Retrouvez l’espace de coaching intégré au parcours de rencontres."), "rencontres:coach", "account"),
    )),
    Group("apprentissage", gettext_noop("Apprentissage et mobilité"), gettext_noop("Les plateformes de formation, les coachs et les outils de candidature."), (
        Entry(gettext_noop("Formations E-Shelle"), gettext_noop("Explorez les formations en ligne et les parcours de votre compte."), "formations:catalogue", public_setting="FORMATIONS_PUBLIC_URL"),
        Entry("EduCam Pro · MAPEX", gettext_noop("Préparez les examens camerounais avec des cours et des exercices."), "edu:landing", public_setting="MAPEX_PUBLIC_URL"),
        Entry("MathCM", gettext_noop("Révisez les mathématiques par classe, leçon et chapitre."), "math_cm:accueil", public_setting="MATHS_PUBLIC_URL"),
        Entry(gettext_noop("Espace Langues"), gettext_noop("Retrouvez les parcours de langues et les préparations aux examens."), "langues_hub", public_setting="LANGUES_PUBLIC_URL"),
        Entry("EnglishPrep", gettext_noop("Suivez des leçons d’anglais et préparez vos examens."), "englishprep:dashboard", "account", public_setting="ANGLAIS_PUBLIC_URL"),
        Entry(gettext_noop("Coach IA anglais"), gettext_noop("Entraînez-vous avec l’assistant intégré à EnglishPrep."), "englishprep:ai_coach", "account"),
        Entry(gettext_noop("E-Shelle Allemagne"), gettext_noop("Explorez les cours, examens et parcours pour préparer un projet en Allemagne."), "allemagne_hub"),
        Entry(gettext_noop("Coach IA allemand"), gettext_noop("Travaillez votre allemand avec le coach du module de langue."), "germanprep:ai_coach", "account"),
        Entry(gettext_noop("Espace Italie"), gettext_noop("Suivez les cours d’italien classés par niveau."), "italian_courses:category_list", public_setting="ITALIEN_PUBLIC_URL"),
        Entry(gettext_noop("Préparation aux tests"), gettext_noop("Préparez les examens de langue et accédez aux exercices par compétence."), "preparation_tests:home", public_setting="PREP_PUBLIC_URL"),
        Entry(gettext_noop("Coach IA de français"), gettext_noop("Échangez avec le coach du module de préparation aux examens de français."), "preparation_tests:ai_coach", "account"),
        Entry(gettext_noop("Mon coach · TCF et TEF"), gettext_noop("Travaillez vos compétences et retrouvez les explications dans le parcours guidé."), "preparation_tests:learning_center", "account"),
        Entry(gettext_noop("TCF du jour"), gettext_noop("Entraînez-vous sur les épreuves quotidiennes proposées dans E-Shelle."), "preparation_tests:tcf_daily"),
        Entry(gettext_noop("E-Shelle Canada"), gettext_noop("Explorez les ressources et parcours de préparation à un projet Canada."), "canada_landing"),
        Entry(gettext_noop("Coach immigration Canada"), gettext_noop("Préparez votre projet avec l’assistant du parcours Canada."), "canada_resume:immigration_coach", "account"),
        Entry(gettext_noop("CV Canada"), gettext_noop("Préparez votre profil et générez vos documents de candidature."), "canada_resume:dashboard", "account"),
        Entry(gettext_noop("Simulateur d’entretien Canada"), gettext_noop("Entraînez-vous à répondre aux questions d’entretien du parcours Canada."), "canada_resume:interview_simulation", "account"),
        Entry(gettext_noop("Ausbildung et opportunités Allemagne"), gettext_noop("Explorez les offres et les ressources de candidature en Allemagne."), "germany_opportunities:catalogue"),
        Entry(gettext_noop("Simulateur d’entretien Allemagne"), gettext_noop("Préparez un entretien dans l’espace dédié aux candidatures en Allemagne."), "germany_opportunities:interview_simulator_hub", "account"),
        Entry(gettext_noop("Lebenslauf · CV Allemagne"), gettext_noop("Préparez un CV et une lettre adaptés à votre candidature."), "lebenslauf:dashboard", "account"),
    )),
    Group("projets", gettext_noop("Projets techniques"), gettext_noop("Les outils présents dans le dépôt avec un parcours autonome."), (
        Entry("VideoStory Local AI", gettext_noop("Prépare des scénarios, des scènes, des voix, des sous-titres et des montages dans un studio indépendant."), "/avatar/", "team"),
        Entry("Shellbot", gettext_noop("Assistant WhatsApp autonome pour configurer des parcours par entreprise."), access="local"),
        Entry(gettext_noop("Import de contacts WhatsApp"), gettext_noop("Utilitaire local pour importer des listes de contacts autorisés dans E-Shelle."), access="local"),
        Entry(gettext_noop("Avatar IA"), gettext_noop("Prépare une présentation vidéo à partir d’un texte, d’une voix et d’un avatar de référence."), "/avatar/", "team"),
    )),
)

ACCESS_LABELS = {
    "team": gettext_noop("Accès équipe"),
    "account": gettext_noop("Avec un compte"),
    "business": gettext_noop("Espace prestataire"),
    "local": gettext_noop("Projet local"),
}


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
    goals = agency_goals(request.LANGUAGE_CODE)
    selected_goal = goals.get(request.GET.get("objectif"))
    pilot_results = []
    if not query or (selected_goal and selected_goal["key"] == "appels"):
        from whatsapp_commerce.voice_pilot import public_snapshots

        pilot_results = public_snapshots()
    groups = []
    for group in GROUPS:
        entries = []
        for entry in group.entries:
            name = gettext(entry.name)
            description = gettext(entry.description)
            if terms:
                text = _searchable(f"{name} {description} {entry.name} {entry.description}")
                if not all(term in text for term in terms):
                    continue
            access = ACCESS_LABELS.get(entry.access)
            entries.append({
                "name": name,
                "description": description,
                "url": _entry_url(entry, is_staff),
                "access": gettext(access) if access else "",
                "featured": entry.name == group.featured,
            })
        if entries:
            groups.append({
                "slug": group.slug,
                "title": gettext(group.title),
                "summary": gettext(group.summary),
                "entries": entries,
            })
    return render(request, "business/public_agents.html", {
        "catalogue_groups": groups, "query": query, "result_count": sum(len(group["entries"]) for group in groups),
        "agency_goals": goals.values(), "selected_goal": selected_goal,
        "voice_pilot_results": pilot_results,
    })
