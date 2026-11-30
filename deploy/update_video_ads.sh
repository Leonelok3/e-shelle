#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
BASE=13a61a79aa2b28a5301f2c472a4de10c4b4dcb19
SERVICE=eshelle.service
MIGRATION=0043_homeadslide_show_in_video_ads
CSS=css/es-video-sales.css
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
BACKUP=$(mktemp -d /var/backups/eshelle-video-ads.XXXXXX)
chown "$APP_USER" "$BACKUP"
app .venv/bin/python deploy/backup_studio_database.py "$BACKUP"
if [[ -e staticfiles/$CSS ]]; then
    cp -p -- "staticfiles/$CSS" "$BACKUP/es-video-sales.css"
fi

css_tmp=""
css_published=false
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
    if "$css_published"; then
        if [[ -f $BACKUP/es-video-sales.css ]]; then
            publish_css "$BACKUP/es-video-sales.css" || recovery_failed=1
        else
            rm -f -- "staticfiles/$CSS" || recovery_failed=1
        fi
    fi
    if [[ -n $css_tmp ]]; then rm -f -- "$css_tmp"; fi
    if ! repo switch --detach "$PREVIOUS" || ! systemctl restart "$SERVICE"; then recovery_failed=1; fi
    if [[ $recovery_failed == 1 ]]; then
        echo 'Restauration partielle. Vérifiez le service et la sauvegarde.' >&2
    fi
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
plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
planned = {(migration.app_label, migration.name, backwards) for migration, backwards in plan}
if planned and planned != {("business", "0043_homeadslide_show_in_video_ads", False)}:
    raise SystemExit(f"Plan de migrations inattendu : {sorted(planned)}.")
'
# La valeur par défaut en base permet de restaurer le code précédent en conservant la colonne.
app .venv/bin/python manage.py migrate business "$MIGRATION" --noinput
app .venv/bin/python manage.py migrate --check
mkdir -p staticfiles/css
publish_css "static/$CSS"
css_published=true
systemctl restart "$SERVICE"

CURL=(-fsS --compressed --max-time 15 --retry 6 --retry-delay 3 --retry-connrefused)
smoke_language() {
    local language=$1 marker=$2 html
    html=$(curl "${CURL[@]}" -H "Accept-Language: $language" "https://e-shelle.com/video-publicitaire/?release=$RELEASE&lang=$language") || return
    grep -F "<html lang=\"$language\"" <<< "$html" >/dev/null &&
        grep -F "$marker" <<< "$html" >/dev/null
}
smoke_language fr 'Choisissez votre rythme de publication'
smoke_language en 'Choose how often to publish'
curl "${CURL[@]}" "https://e-shelle.com/static/$CSS?release=$RELEASE" | cmp -s "static/$CSS" -
curl "${CURL[@]}" "https://e-shelle.com/?release=$RELEASE" -o /dev/null
systemctl is-active --quiet "$SERVICE"
trap - ERR
printf 'Version Vidéo publicitaire vérifiée : %s\nSauvegarde : %s\n' "$RELEASE" "$BACKUP"
