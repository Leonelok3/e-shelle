#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
BASE=aba3687070c6449b023af21db42a84f43bfc2094
SERVICE=eshelle.service
CSS=css/es-home.css
[[ $EUID == 0 && $RELEASE =~ ^[0-9a-f]{40}$ ]]
exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9 || { echo 'Un déploiement E-Shelle est déjà en cours.' >&2; exit 1; }

APP=$(systemctl show "$SERVICE" -p WorkingDirectory --value)
APP_USER=$(systemctl show "$SERVICE" -p User --value)
: "${APP:?Répertoire introuvable}" "${APP_USER:?Utilisateur du service introuvable}"
GIT_USER=$(stat -c %U "$APP/.git")
repo() { sudo -n -H -u "$GIT_USER" git -C "$APP" "$@"; }
app() { sudo -n -H -u "$APP_USER" "$@"; }

STATUS=$(repo status --porcelain --untracked-files=no)
if [[ -n $STATUS ]]; then
    printf 'Arrêt. Modifications suivies sur le serveur.\n%s\n' "$STATUS" >&2
    exit 1
fi
PREVIOUS=$(repo rev-parse HEAD)
if [[ $PREVIOUS != "$BASE" || $(repo rev-parse "$RELEASE^") != "$BASE" ]]; then
    printf 'Arrêt. Version serveur : %s. Base requise : %s.\n' "$PREVIOUS" "$BASE" >&2
    exit 1
fi
systemctl is-active --quiet "$SERVICE"

cd "$APP"
BACKUP=$(mktemp -d /var/backups/eshelle-demos.XXXXXX)
chown "$APP_USER" "$BACKUP"
cp -p -- "staticfiles/$CSS" "$BACKUP/es-home.css"
app .venv/bin/python deploy/backup_studio_database.py "$BACKUP"

css_tmp=""
publish_css() {
    css_tmp=$(mktemp "staticfiles/$CSS.XXXXXX") || return
    install -m 0644 -- "$1" "$css_tmp" || return
    mv -f -- "$css_tmp" "staticfiles/$CSS" || return
    css_tmp=""
}
rollback() {
    local status=$? recovery_failed=0
    trap - ERR
    set +e
    printf 'Déploiement interrompu. Restauration de %s. Sauvegarde : %s\n' "$PREVIOUS" "$BACKUP" >&2
    if [[ -n $css_tmp ]]; then rm -f -- "$css_tmp"; fi
    publish_css "$BACKUP/es-home.css" || recovery_failed=1
    if [[ -n $css_tmp ]]; then rm -f -- "$css_tmp"; fi
    if ! repo switch --detach "$PREVIOUS" || ! systemctl restart "$SERVICE"; then recovery_failed=1; fi
    if [[ $recovery_failed == 1 ]]; then echo 'Restauration partielle. Vérifie le service et la sauvegarde.' >&2; fi
    exit "$status"
}
repo switch --detach "$RELEASE"
trap rollback ERR
app .venv/bin/python manage.py check
app .venv/bin/python manage.py shell -c '
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
executor = MigrationExecutor(connection)
plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
planned = {(migration.app_label, migration.name, backwards) for migration, backwards in plan}
if planned and planned != {("business", "0042_restaurant_demo_videos", False)}:
    raise SystemExit(f"Plan de migrations inattendu : {sorted(planned)}.")
'
# La valeur par défaut en base permet de revenir au code précédent sans effacer la colonne.
app .venv/bin/python manage.py migrate business 0042_restaurant_demo_videos --noinput
app .venv/bin/python manage.py migrate --check
publish_css "static/$CSS"
systemctl restart "$SERVICE"

curl_options=(-fsS --compressed --max-time 15 --retry 6 --retry-delay 3 --retry-connrefused)
home=$(curl "${curl_options[@]}" "https://e-shelle.com/?release=$RELEASE") || false
grep -F 'es-home.css?v=restaurant-demos' <<< "$home" >/dev/null
grep -F 'id="restaurant-offers-title"' <<< "$home" >/dev/null
curl "${curl_options[@]}" "https://e-shelle.com/static/$CSS?v=restaurant-demos&release=$RELEASE" | cmp -s "static/$CSS" -
systemctl is-active --quiet "$SERVICE"
trap - ERR
printf 'Version démonstrations vérifiée : %s\nSauvegarde : %s\n' "$RELEASE" "$BACKUP"
