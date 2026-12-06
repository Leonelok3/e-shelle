# Activer un pilote d’appels WhatsApp E-Shelle

L’entreprise connecte son numéro WhatsApp Business Cloud API via Embedded Signup.
E-Shelle reçoit les appels sur le webhook Meta existant `/whatsapp/webhook/`.
Le service vocal établit la connexion WebRTC avec Meta et envoie l’audio à OpenAI
Realtime. Il fonctionne côté serveur.

L’accueil se fait en français, en anglais ou en portugais selon la fiche. L’assistant s’identifie
comme virtuel, peut changer de langue pendant l’appel et laisse l’appelant
l’interrompre. Il utilise les horaires et l’adresse de la fiche et consulte son
catalogue publié pour les questions de prix et d’offres. Si une intervention humaine
est nécessaire, il invite à écrire à l’équipe dans la même conversation WhatsApp.

## Préparer Meta

1. Dans l’application Meta qui reçoit déjà les messages E-Shelle, abonner le webhook
   WhatsApp Business Account au champ `calls`. Conserver son URL et sa vérification
   existantes. Le compte du numéro pilote doit être abonné à cette même application.
2. Choisir un numéro Cloud API connecté dans E-Shelle. Vérifier l’accès avancé
   `whatsapp_business_management` pour la configuration client et l’accès
   `whatsapp_business_messaging` pour traiter les appels. Meta demande actuellement
   une limite de messagerie de 2 000 ou plus pour activer Calling.
3. Vérifier la disponibilité du parcours Graph/WebRTC pour ce numéro. La commande
   d’activation préserve les numéros configurés en SIP.

[Préparer les appels entrants](https://developers.facebook.com/documentation/business-messaging/whatsapp/calling/user-initiated-calls)
· [Vérifier les paramètres du numéro](https://developers.facebook.com/documentation/business-messaging/whatsapp/calling/call-settings)

## Préparer le serveur Ubuntu

Le script [update_whatsapp_voice.sh](../deploy/update_whatsapp_voice.sh) effectue
la sauvegarde, les migrations, la collecte des fichiers statiques et le
redémarrage des services sur le serveur existant. Il prend le SHA complet
d’une version poussée sur la branche `deploy/restaurants-statiques-admin`.

Sur le serveur, le service vocal emploie le même environnement de production
que Django. La clé `OPENAI_API_KEY` doit avoir accès à Realtime.
`WHATSAPP_APP_SECRET` reste le secret du webhook Meta qui signe les événements reçus.
Le jeton du numéro est chargé depuis la connexion créée par Embedded Signup.

Pour une installation manuelle après la mise à jour du code :

```bash
cd /home/eshelle/app
sudo -H -u eshelle .venv/bin/python -m pip install -r requirements-voice.txt
sudo -H -u eshelle .venv/bin/python manage.py migrate
sudo -H -u eshelle .venv/bin/python manage.py run_whatsapp_voice --check
sudo install -m 0644 deploy/eshelle-whatsapp-voice.service /etc/systemd/system/eshelle-whatsapp-voice.service
sudo systemctl daemon-reload
sudo systemctl restart eshelle.service
sudo systemctl enable eshelle-whatsapp-voice.service
sudo systemctl restart eshelle-whatsapp-voice.service
sudo systemctl is-active eshelle-whatsapp-voice.service
```

Le serveur doit pouvoir joindre l’API Meta et OpenAI en HTTPS et le WebSocket
OpenAI en WSS. Vérifier le chemin média WebRTC/ICE côté AWS. Si les candidats
directs ne sont pas joignables, configurer et tester un relais TURN dans le
`.env` du service. Exemple de format à adapter au relais exploité.

```dotenv
WHATSAPP_VOICE_ICE_SERVERS='[{"urls":"turn:relais.example:3478","username":"identifiant","credential":"secret"}]'
```

Le service utilise `gpt-realtime` avec la voix `marin` par défaut. Il traite deux
appels simultanés et limite chaque appel à cinq minutes. `WHATSAPP_VOICE_MODEL`,
`WHATSAPP_VOICE_NAME` et `WHATSAPP_VOICE_CONCURRENCY` permettent d’ajuster le pilote.
Éviter le niveau de journalisation DEBUG sur les bibliothèques audio en production.
L’application ne conserve ni enregistrement audio ni transcription. L’audio est
traité en direct par Meta et OpenAI. E-Shelle garde les états et les erreurs
techniques jusqu’à sept jours pour le diagnostic et la déduplication.
Lorsque l’appelant donne son accord, l’assistant peut transmettre une courte
note de suivi indiquant un besoin et un délai. Elle suit la durée de conservation
du journal des appels. Le devis créé et validé par l’équipe suit la conservation habituelle des devis.

## Activer un seul numéro pilote

1. Dans **Administration → Connexions WhatsApp Business**, ouvrir la connexion
   reliée à la fiche publiée. Dans **Assistant d’appels WhatsApp**, choisir la
   langue d’accueil ou reprendre la langue de la fiche, renseigner les horaires
   et cocher **Répondre aux appels**.
2. Relever l’ID numérique de la connexion Django dans l’URL de l’admin. Cet ID
   identifie la connexion E-Shelle.
3. Contrôler le réglage Meta, puis lancer l’activation seulement pour le pilote.

```bash
cd /home/eshelle/app
read -r -p 'ID de la connexion E-Shelle : ' connection_id
sudo -H -u eshelle .venv/bin/python manage.py run_whatsapp_voice --connection "$connection_id"
sudo -H -u eshelle .venv/bin/python manage.py run_whatsapp_voice --connection "$connection_id" --enable-meta
sudo journalctl -u eshelle-whatsapp-voice.service -f
```

Depuis un autre compte WhatsApp, passer un appel et vérifier l’accueil, une
question en français, en anglais puis en portugais, une interruption en milieu de réponse,
un prix connu, un prix absent, l’invitation à écrire et le raccrochage. Dans
**Mes agents → Appels**, le prestataire peut ouvrir son numéro dans WhatsApp et
vérifier que le dernier appel a été accepté par Meta. Faire un appel par langue.
Après avoir vérifié l’audio et les réponses, choisir la langue sur l’appel terminé
et cliquer sur **Valider le test**. La grille indique les validations des sept
derniers jours. Contrôler le statut final
dans **Administration → Journal des appels WhatsApp** et vérifier que le même
numéro continue de recevoir les messages habituels.

## Suivre les demandes et partager le pilote

- **Aujourd’hui** regroupe les appels en échec ou sans réponse des sept derniers
  jours, les devis ouverts, les rendez-vous à confirmer et les commandes
  confirmées du jour. Pour un appelant déjà connu dont le contact reste autorisé,
  le lien ouvre sa conversation existante. Marquer l’appel comme traité le retire
  de la liste. Aucun rappel automatique n’est déclenché par cette page.
- Une demande de devis issue d’un appel peut préremplir un brouillon pour le
  contact reconnu. Dans **Devis**, les devis envoyés depuis au moins un jour et
  toujours valides proposent une relance à relire. L’envoi direct utilise la
  fenêtre WhatsApp existante et attend l’accord du prestataire.
- **Mes agents → Contrôle qualité** permet de simuler des réponses écrites en
  français, en anglais et en portugais et de les comparer aux faits de la fiche.
- Le prestataire peut autoriser la publication depuis **Mes agents → Appels**.
  Dans **Administration → Connexions WhatsApp Business**, sélectionner la
  connexion, puis **Publier le bilan des appels après accord du prestataire**.
  Au moins un appel test doit avoir été validé. Cette action fige les chiffres
  des sept derniers jours. Les commandes avec paiement vérifié et les rendez-vous
  confirmés mesurent l’activité WhatsApp de la fiche sur cette période.
- Le bilan s’affiche sur **Agents IA → Assistant vocal sur WhatsApp**. Le retrait
  de l’autorisation retire immédiatement le bilan public. La démonstration
  affichée est une mise en situation.

Pour arrêter le pilote, décocher la réponse aux appels sur la connexion. Si
Calling a été activé uniquement pour ce pilote, le désactiver aussi dans Meta
pour retirer l’accès aux appels côté WhatsApp. Pour retirer tout le service,
exécuter `sudo systemctl disable --now eshelle-whatsapp-voice.service`.

[OpenAI Realtime et le flux audio](https://developers.openai.com/api/docs/guides/realtime-conversations)
