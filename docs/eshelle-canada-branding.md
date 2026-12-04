# E-Shelle Canada

L’adresse publique est https://e-shelle.com/canada/. Les pages TCF et TEF sous /prep/ font partie du même espace. Le logo et le favicon sont partagés avec le portail E-Shelle.

L’ancien domaine redirige les liens publics vers e-shelle.com en conservant les paramètres. Les retours de paiement et les webhooks déjà configurés restent servis avec leur adresse d’origine. Le compte Google partagé E-Shelle prend en charge les nouvelles connexions sur e-shelle.com. Le certificat de l’ancien domaine doit rester valide tant que ses liens et ses callbacks sont utilisés.

La migration renomme les offres existantes et la fiche de Douala. Les références des pass déjà vendus restent compatibles. Le déploiement remet les audios publics sous leur nouvelle adresse sans recréer les exercices.

Le script deploy/update_canada_branding.sh prend le SHA de la version à déployer. Il vérifie la branche, sauvegarde la base, applique la migration, publie les ressources et contrôle les pages publiques ainsi que l’accès au guide administrateur.

Le profil du numéro +237 693 649 944 se gère dans WhatsApp Business. Le nom, la photo et l’écran de consentement d’un éventuel projet Google externe se gèrent dans les consoles de leurs fournisseurs.
