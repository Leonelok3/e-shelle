#!/usr/bin/env bash
set -Eeuo pipefail
RELEASE=${1:?Commit requis}
BASE=afd58538fcae097893f1d878c149396b53323e62
SERVICE=eshelle.service
[[ $EUID == 0 && $RELEASE =~ ^[0-9a-f]{40}$ ]]
exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9 || { echo 'Un déploiement E-Shelle est déjà en cours.' >&2; exit 1; }
exec 8>/run/lock/eshelle-studio-deploy.lock
flock -n 8 || { echo 'Un déploiement AdGen est déjà en cours.' >&2; exit 1; }

APP=$(systemctl show "$SERVICE" -p WorkingDirectory --value)
APP_USER=$(systemctl show "$SERVICE" -p User --value)
: "${APP:?Répertoire introuvable}" "${APP_USER:?Utilisateur introuvable}"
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
app .venv/bin/python manage.py check
[[ -d staticfiles/css && -f staticfiles/css/es-home.css ]]
BACKUP=$(mktemp -d /var/backups/eshelle-home.XXXXXX)
chown "$APP_USER" "$BACKUP"
cp -- staticfiles/css/es-home.css "$BACKUP/es-home.css"
app .venv/bin/python deploy/backup_studio_database.py "$BACKUP"

migration_started=0
css_tmp=""
on_error() {
    local status=$?
    trap - ERR
    if [[ -n $css_tmp ]]; then rm -f -- "$css_tmp"; fi
    printf 'Déploiement interrompu. Sauvegarde : %s\n' "$BACKUP" >&2
    if [[ $migration_started == 0 ]]; then
        if [[ $(repo rev-parse HEAD) == "$PREVIOUS" ]] || repo switch --detach "$PREVIOUS"; then
            systemctl start "$SERVICE" || true
        fi
    else
        echo 'Le code et la base de la nouvelle version sont conservés pour le diagnostic.' >&2
        systemctl --no-pager --lines=0 status "$SERVICE" >&2 || true
    fi
    exit "$status"
}
trap on_error ERR

systemctl stop "$SERVICE"
repo switch --detach "$RELEASE"
app .venv/bin/python manage.py check
app .venv/bin/python manage.py shell -c '
from django.db import connections
from django.db.migrations.executor import MigrationExecutor
executor = MigrationExecutor(connections["default"])
plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
planned = {(migration.app_label, migration.name, backwards) for migration, backwards in plan}
if planned != {("business", "0041_home_ad_slide_header", False)}:
    raise SystemExit(f"Plan de migrations inattendu : {sorted(planned)}.")
'

migration_started=1
app .venv/bin/python manage.py migrate business 0041 --noinput
app .venv/bin/python manage.py migrate --check
css_tmp=$(mktemp staticfiles/css/es-home.css.XXXXXX)
install -m 0644 static/css/es-home.css "$css_tmp"
mv -f -- "$css_tmp" staticfiles/css/es-home.css
css_tmp=""
systemctl start "$SERVICE"

curl_options=(-fsS --compressed --max-time 15 --retry 6 --retry-delay 3 --retry-connrefused)
home=$(curl "${curl_options[@]}" "https://e-shelle.com/?release=$RELEASE") || false
grep -F 'class="es-home-header-link" href="/agents-ia/"' <<< "$home" >/dev/null
grep -F 'es-home.css?v=hero-media' <<< "$home" >/dev/null
agents=$(curl "${curl_options[@]}" "https://e-shelle.com/agents-ia/?release=$RELEASE") || false
grep -F 'id="agents-title"' <<< "$agents" >/dev/null
curl "${curl_options[@]}" "https://e-shelle.com/static/css/es-home.css?v=hero-media&release=$RELEASE" | cmp -s static/css/es-home.css -
systemctl is-active --quiet "$SERVICE"
trap - ERR
printf 'Version accueil vérifiée : %s\nSauvegarde : %s\n' "$RELEASE" "$BACKUP"
