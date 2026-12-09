# E‑Shelle Creator Studio 2027

Le Studio est accessible à `/marketing/creator/`. Un compte E‑Shelle peut candidater. L’approbation administrative ouvre gratuitement l’écriture, l’export et le suivi manuel, avec un quota mensuel de génération par compte.

Les membres connectés retrouvent le lien dans le menu Studio vidéo du site, leur tableau de bord, le Studio Social et le menu Autres outils d’AdGen. L’équipe habilitée accède aux candidatures et aux quotas depuis le tableau de bord d’administration.

## Parcours livré

| Écran | Actions |
| --- | --- |
| Accueil | Candidater, consulter son statut et le quota consommé, retrouver ses séries |
| Profil de marque | Enregistrer, modifier ou effacer niche, audience, langue, style, exemples, exclusions, réseau et format |
| Nouvelle série | Choisir le réseau, le mode de tournage et le temps disponible. Préparer trois contenus reliés et les placer dans un calendrier proposé de sept jours |
| Écriture et tournage | Éditer accroche, objectif, script parlé, légende, CTA et découpage. Régénérer l’accroche ou les scènes en conservant les autres champs saisis |
| Export et résultats | Valider, télécharger un Markdown modifiable ou copier légende et CTA en brouillon Studio Social. Saisir vues, rétention, clics ou demandes |
| Kit partenaire | Activer un lien vers les offres prestataires, copier des exemples FR/EN avec la mention d’affiliation et consulter l’activité par période |

Le commutateur FR/EN pilote l’interface via le mécanisme de langue du site. Le profil détermine la langue des contenus et la série conserve ce choix. Le coach compare des résultats de la même série, du même format et de la même fenêtre de mesure. Il propose une hypothèse unique, réutilisable sur une nouvelle série lorsque le réseau, le format, l’audience et la langue correspondent.

## Architecture et réutilisations

| Existant | Intégration |
| --- | --- |
| `accounts` et admin Django | Même utilisateur et même session. L’état de candidature ou d’approbation dépend de `CreatorMembership`. Les objets créatifs sont filtrés par propriétaire côté serveur |
| `social_studio` et `adgen` | Le brief réutilise `EditorialBrief`, le réseau réutilise `Channel` et l’export vers Studio Social réutilise `SocialPost` en état brouillon. Le calendrier proposé vit dans la série. Le calendrier Studio Social utilise les dates de publication et de planification effectives. Les campagnes et crédits vidéo AdGen conservent leurs usages |
| `ai_engine.services.openai_adapter` | Réutilise le modèle texte et la configuration OpenAI du site. Sorties JSON validées avant sauvegarde. Jusqu’à 3 000 jetons de sortie par tentative, 30 secondes côté client et zéro retry automatique. Chaque tentative réservée, y compris un échec IA, consomme une unité |
| `billing.AffiliateProfile`, `Referral` et `Commission` | Le lien réutilise le code, la session et l’attribution unique. Les références du kit sont classées `creator_studio`. La commission conserve la base, le taux et la version des règles. Un rapprochement relie la transaction existante au paiement CamPay |
| Fichiers | Le Markdown UTF‑8 est produit à la demande, après validation et contrôle du propriétaire. Aucun fichier média n’est requis |

### Sources de paiement

| Parcours | Source en place | Commission du pilote |
| --- | --- | --- |
| Abonnement prestataire CamPay, premier paiement ou renouvellement | `payments.campay.reconcile_transaction` vérifie référence, devise, montant et succès auprès du prestataire. `business.services.activate_provider_whatsapp_payment` matérialise ensuite l’encaissement dans `billing.Transaction` | Seul parcours raccordé au pilote. Production et XAF. L’identifiant de paiement, la référence opérateur et la transaction du registre sont uniques dans le rapprochement |
| Paiement prestataire manuel | Confirmation staff de `PaymentRequest` ou validation d’un code d’activation associé à un paiement manuel, puis écriture Billing | Contrat historique pour les attributions ordinaires |
| Business Key | `BusinessKeyPaymentRequest.confirm`, validation et conditions existantes | Contrat historique pour les attributions ordinaires |
| Premium par code ou recharge de démonstration | `billing.views.redeem` ou `reload_wallet`. Un statut Billing « COMPLETED » ne prouve pas un encaissement | Hors pilote |
| CamPay pour commandes, formations, annonces et autres plans d’application | `payments.Transaction` et, selon le flux, `accounts.PaymentHistory` | Hors pilote |

Le rapprochement d’encaissement n’est effectué qu’au premier traitement. Activer ensuite une politique ne recrédite pas un paiement déjà traité. Les taux historiques restent utilisés pour les parrainages historiques. Les compensations sont ajoutées à côté de la commission initiale et le tableau partenaire affiche le net associé à la période d’origine.

### Fichiers du pilote

- `social_studio/creator_views.py`, `creator_forms.py`, `creator_workflow.py` et `creator_ai.py` portent le parcours, l’accès, le quota, la validation JSON et le coach.
- `social_studio/templates/social_studio/creator/` et `static/css/creator-studio.css` portent l’interface. `social_studio/urls.py` ajoute les routes.
- `social_studio/creator_partner.py`, `creator_affiliation.py` et la commande de rapprochement portent le kit et la commission. Les points de jonction sont `billing/views_affiliate.py`, `billing/affiliates.py` et `business/services.py`.
- `social_studio/models.py` étend les briefs et brouillons avec les données privées du pilote. `billing/models/core.py` ajoute le marqueur des profils créés par le kit. `social_studio/admin.py` expose l’approbation et l’audit.

## Activation et retour arrière

1. Appliquer les migrations `billing/0010_affiliateprofile_creator_only.py` et `social_studio/0004_creatorcontent_creatormembership_creatorbrand_and_more.py` avec la commande habituelle `python manage.py migrate`.
2. Mettre `CREATOR_STUDIO_ENABLED=1` dans l’environnement du pilote. Dans l’admin Django, ouvrir **Creator memberships**, approuver les comptes choisis et régler leur `monthly_quota`. Le quota proposé est de 20 tentatives par mois civil du site. Les comptes en attente ou suspendus restent hors du parcours de création. Le service OpenAI texte déjà configuré est requis pour générer.
3. Garder `CREATOR_STUDIO_COMMISSION_POLICY = None` pour le pilote créatif. Le kit et son suivi restent facultatifs.
4. Pour couper les commissions, remettre la politique à `None` puis recharger les processus Django. Pour fermer le Studio, retirer `CREATOR_STUDIO_ENABLED` ou le mettre à `0`. Laisser les migrations appliquées pour conserver les séries, le suivi et les écritures. Les brouillons explicitement copiés restent exploitables dans Studio Social.

### Décisions commerciales avant ouverture des commissions

La politique s’établit dans le module de settings du déploiement. Le code exige toutes les clés suivantes et refuse une configuration incomplète. Il n’existe aucun taux de secours.

| Clé | Décision |
| --- | --- |
| `enabled`, `version`, `effective_at` | Accord explicite, identifiant de la politique et horodatage ISO 8601 avec fuseau. L’inscription attribuée et le paiement doivent dater de cette politique ou d’après |
| `rate` | Fraction décimale explicite au centième, compatible avec le registre existant |
| `plans`, `days` | Codes de plans `ProviderPlan` autorisés et durée en jours après l’attribution |
| `base`, `fees`, `taxes` | La variante implémentée accepte `gross_collected`, `included`, `included`. Elle applique un arrondi commercial au franc XAF. Toute autre assiette exige un calcul et des justificatifs adaptés |
| `payout_threshold` | Seuil positif en XAF, enregistré avec l’écriture. Aucun versement automatique |

CamPay est interrogé pour les états en attente, succès et échec. Le checkout ne contient pas de source automatisée vérifiée pour remboursements et litiges. Après rapprochement financier indépendant, un opérateur staff disposant de `social_studio.add_creatorcommissionadjustment` peut enregistrer une annulation, un remboursement partiel ou complet, ou une perte de litige confirmée.

```sh
python manage.py reconcile_creator_commission COMMISSION_ID --staff-id STAFF_ID --reference REFERENCE_FINANCE --kind refund --amount-xaf MONTANT
```

La référence sert à rejouer une notification sans doubler l’ajustement. Utiliser un identifiant de dossier interne ou de prestataire, sans nom ni coordonnées. Les ajustements n’altèrent ni le montant ni le taux d’origine. L’ouverture des commissions reste liée à la validation du rapprochement des réclamations, du traitement des litiges ouverts/résolus et des contrôles de versement. Le pilote ne rémunère pas le recrutement de créateurs.

## Vérification locale

```sh
python manage.py check --settings=edu_cm.settings_test
python manage.py makemigrations billing social_studio --check --dry-run --settings=edu_cm.settings_test
python manage.py test social_studio.test_creator_studio social_studio.test_creator_affiliation social_studio.tests billing payments business.test_partner_sales business.test_admin_activation --settings=edu_cm.settings_test --noinput
```

Les tests utilisent des réponses IA et CamPay simulées. Le test de capture concurrente et de quota requiert une base de test PostgreSQL. Avec SQLite, ce test est ignoré par Django.

Les deux migrations ont été appliquées sur une base de test SQLite. La suite a passé 45 tests sur SQLite, avec le test concurrent ignoré sur ce moteur. Le contrôle des migrations n’a relevé aucun changement manquant dans `billing` ou `social_studio`. Les cinq tests d’affiliation ont passé sur PostgreSQL 17 local, y compris deux traitements simultanés du même paiement et la réservation concurrente du dernier crédit de génération.

Le parcours profil → série → script → validation → export → résultats a aussi été exécuté dans Chromium à 390 px avec des données fictives. Le passage de l’interface de l’anglais au français a conservé le contenu en anglais. La qualité des sorties du modèle en production et le rapprochement des remboursements du prestataire restent à vérifier pendant le pilote.

La publication multiréseaux, l’import d’analytics officiels et la génération vidéo sont réservés à la phase 2.
