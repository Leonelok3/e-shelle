# Exploitation des protections E-Shelle

Le déploiement applique la migration additive accounts 0021. Les comptes activent
le second facteur sur /accounts/securite/ avec leur mot de passe puis le code
de leur application. Conserver les huit codes à usage unique séparément.
Les comptes sans mot de passe utilisable doivent d’abord en définir un.
Les administrateurs inscrits reconfirment leur second facteur après 30 minutes.
Les alertes locales comparent la famille du navigateur et le système. Les sessions
commencent à apparaître après leur première requête authentifiée.

La clé Django sert aussi à dériver les clés de protection TOTP et des codes
de secours. Avant toute nouvelle rotation, prévoir une migration des secrets
avec l’ancienne clé et le renouvellement des codes. Préserver les secrets
d’application et la clé d’archive séparément de la base.

## Surveillance locale et PostgreSQL

Sur le serveur, depuis /home/eshelle/app, lancer une fois en tant que root
`bash deploy/install_local_protection.sh`. Deux minuteurs systemd assurent
la sauvegarde à 02 h 15 UTC et le contrôle toutes les dix minutes. Examiner
les résultats avec `systemctl list-timers eshelle-*` et
`journalctl -u eshelle-monitor -u eshelle-backup --since yesterday`.
Les échecs restent dans le journal local. Aucun courriel ni transfert automatique.

Sept archives PostgreSQL au maximum dans /var/backups/eshelle-daily.
Les fichiers téléversés et la configuration ne sont pas inclus.
La clé /etc/eshelle/backup.key est indispensable à la restauration.
Une panne totale du serveur peut détruire simultanément les copies et les clés.

Pour vérifier une copie sans écraser la base, utiliser un dossier neuf privé
et remplacer ARCHIVE par le fichier .gcm choisi.

```sh
umask 077
work=$(mktemp -d)
/usr/bin/python3 -I /usr/local/sbin/eshelle-archive restore-copy "$ARCHIVE" "$work/database.dump"
pg_restore --list "$work/database.dump" >/dev/null
```

Supprimer la copie déchiffrée après contrôle. Pour une vraie répétition de reprise,
utiliser une base isolée sans accès aux intégrations ni aux envois clients.

Le script transfer_archive.sh est inactif. Après autorisation distincte, prévoir
un compte de dépôt dédié, l’alias eshelle-vault dans /etc/eshelle/backup-ssh.conf,
une clé SSH dédiée et l’empreinte vérifiée dans /etc/eshelle/backup-known-hosts.
Seule la dernière archive chiffrée est prévue pour ce transfert manuel.
Ne jamais joindre la clé de déchiffrement à l’archive.
