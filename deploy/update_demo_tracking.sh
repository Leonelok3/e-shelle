#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
BASE=0d5c66d9b7f7703b00ba082c2b458db30ac9c8c6
SERVICE=eshelle.service
INTERFACE=(css/es-page-demo.css js/es-page-demo.js)
VIDEOS=(video/restaurant-parcours-demo.mp4 video/mapex-parcours-demo.mp4 video/immobilier-parcours-demo.mp4)
[[ $EUID == 0 && $RELEASE =~ ^[0-9a-f]{40}$ ]]
exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9 || { echo 'Un déploiement E-Shelle est déjà en cours.' >&2; exit 1; }

APP=$(systemctl show "$SERVICE" -p WorkingDirectory --value)
APP_USER=$(systemctl show "$SERVICE" -p User --value)
[[ $APP == /* && -n $APP_USER && -x $APP/.venv/bin/python && -d $APP/.git ]]
GIT_USER=$(stat -c %U "$APP/.git")
repo() { sudo -n -H -u "$GIT_USER" git -C "$APP" "$@"; }
app() { sudo -n -H -u "$APP_USER" "$@"; }

STATUS=$(repo status --porcelain --untracked-files=no)
if [[ -n $STATUS ]]; then
    printf 'Modifications suivies sur le serveur.\n%s\n' "$STATUS" >&2
    exit 1
fi
PREVIOUS=$(repo rev-parse HEAD)
if [[ $(repo rev-parse "$RELEASE^") != "$BASE" || ( $PREVIOUS != "$BASE" && $PREVIOUS != "$RELEASE" ) ]]; then
    printf 'Version serveur %s. Base attendue %s.\n' "$PREVIOUS" "$BASE" >&2
    exit 1
fi

cd "$APP"
BACKUP=$(mktemp -d /var/backups/eshelle-demo-tracking.XXXXXX)
chown "$APP_USER" "$BACKUP"
app .venv/bin/python deploy/backup_studio_database.py "$BACKUP"
mkdir -p "$BACKUP/css" "$BACKUP/js"
for asset in "${INTERFACE[@]}"; do
    if [[ -e staticfiles/$asset ]]; then
        cp -p -- "staticfiles/$asset" "$BACKUP/$asset"
    fi
done

asset_tmp=""
published=()
publish_asset() {
    local source=$1 target=$2
    asset_tmp=$(mktemp "$target.XXXXXX") || return
    install -m 0644 -- "$source" "$asset_tmp" || return
    mv -f -- "$asset_tmp" "$target" || return
    asset_tmp=""
}
rollback() {
    local status=$? asset recovery_failed=0
    trap - ERR
    set +e
    if [[ -n $asset_tmp ]]; then rm -f -- "$asset_tmp"; fi
    for asset in "${published[@]}"; do
        if [[ -f $BACKUP/$asset ]]; then
            publish_asset "$BACKUP/$asset" "staticfiles/$asset" || recovery_failed=1
            if [[ -n $asset_tmp ]]; then rm -f -- "$asset_tmp"; fi
        else
            rm -f -- "staticfiles/$asset" || recovery_failed=1
        fi
    done
    if ! repo switch --detach "$PREVIOUS" || ! systemctl restart "$SERVICE"; then recovery_failed=1; fi
    printf 'Déploiement interrompu. Version précédente : %s. Sauvegarde : %s\n' "$PREVIOUS" "$BACKUP" >&2
    if [[ $recovery_failed == 1 ]]; then echo 'Vérifiez le service et les fichiers statiques.' >&2; fi
    exit "$status"
}

trap rollback ERR
if [[ $PREVIOUS != "$RELEASE" ]]; then
    repo switch --detach "$RELEASE"
fi
app .venv/bin/python manage.py check
app .venv/bin/python manage.py shell -c '
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
executor = MigrationExecutor(connection)
allowed = {("business", "0045_page_demo_tracking", False), ("business", "0046_starter_pilot_demos", False)}
pending = {(migration.app_label, migration.name, backwards) for migration, backwards in executor.migration_plan(executor.loader.graph.leaf_nodes())}
if not pending <= allowed:
    raise SystemExit(f"Plan de migrations inattendu : {sorted(pending)}.")
'
mkdir -p staticfiles/css staticfiles/js staticfiles/video
# Les exemples doivent rester disponibles si les fiches créées par la migration sont conservées.
for asset in "${VIDEOS[@]}"; do
    publish_asset "static/$asset" "staticfiles/$asset"
done
app .venv/bin/python manage.py migrate business 0046_starter_pilot_demos --noinput
app .venv/bin/python manage.py migrate --check
for asset in "${INTERFACE[@]}"; do
    publish_asset "static/$asset" "staticfiles/$asset"
    published+=("$asset")
done
systemctl restart "$SERVICE"

CURL=(-fsS --compressed --max-time 15 --retry 6 --retry-delay 3 --retry-connrefused)
for asset in "${INTERFACE[@]}" "${VIDEOS[@]}"; do
    curl "${CURL[@]}" "https://e-shelle.com/static/$asset?release=$RELEASE" | cmp -s "static/$asset" -
done
for route in '' restaurant/ centres-de-soutien/ immobilier/agences/; do
    html=$(curl "${CURL[@]}" "https://e-shelle.com/$route?release=$RELEASE")
    grep -F 'es-page-demo.css?v=demo-actions' <<< "$html" >/dev/null
    if grep -F 'class="es-page-demo-action"' <<< "$html" >/dev/null; then
        printf 'Démo publique avec bouton : /%s\n' "$route"
    else
        printf 'Vérifie la publication de la vidéo dans l’admin pour /%s.\n' "$route"
    fi
done
systemctl is-active --quiet "$SERVICE"
trap - ERR
printf 'Fichiers vidéo et pages vérifiés : %s\nSauvegarde : %s\n' "$RELEASE" "$BACKUP"
