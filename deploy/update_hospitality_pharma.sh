#!/usr/bin/env bash
# Run as root on the currently active E-Shelle production server.
set -Eeuo pipefail

RELEASE=${1:?Indiquez le SHA à 40 caractères de la version.}
WEB=eshelle.service
[[ $EUID == 0 && $RELEASE =~ ^[0-9a-f]{40}$ ]]
exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9 || { echo 'Un déploiement E-Shelle est déjà en cours.' >&2; exit 1; }

APP=$(systemctl show "$WEB" -p WorkingDirectory --value)
APP_USER=$(systemctl show "$WEB" -p User --value)
[[ $APP == /* && -n $APP_USER && -x $APP/.venv/bin/python && -d $APP/.git ]]
GIT_USER=$(stat -c %U "$APP/.git")
repo() { sudo -n -H -u "$GIT_USER" git -C "$APP" "$@"; }
manage() { sudo -n -H -u "$APP_USER" "$APP/.venv/bin/python" "$APP/manage.py" "$@"; }

systemctl is-active --quiet "$WEB"
run_services=("$WEB")
for service in eshelle-celery.service eshelle-celerybeat.service eshelle-whatsapp-voice.service; do
    if systemctl is-active --quiet "$service"; then
        [[ $(systemctl show "$service" -p WorkingDirectory --value) == "$APP" ]]
        run_services+=("$service")
    fi
done

if [[ -n $(repo status --porcelain --untracked-files=no) ]]; then
    echo 'Le dépôt de production contient des modifications locales.' >&2
    exit 1
fi

repo cat-file -e "$RELEASE^{commit}"
PREVIOUS=$(repo rev-parse HEAD)
if ! repo merge-base --is-ancestor "$PREVIOUS" "$RELEASE"; then
    printf 'Les historiques divergent. Version serveur %s, version demandée %s.\n' "$PREVIOUS" "$RELEASE" >&2
    exit 1
fi
if ! repo diff --quiet "$PREVIOUS" "$RELEASE" -- requirements.txt requirements-voice.txt; then
    echo 'Cette mise à jour nécessite une vérification des dépendances Python.' >&2
    exit 1
fi

cd "$APP"
manage check
BACKUP=$(mktemp -d /var/backups/eshelle-hospitality-pharma.XXXXXX)
chown "$APP_USER" "$BACKUP"
sudo -n -H -u "$APP_USER" "$APP/.venv/bin/python" "$APP/deploy/backup_studio_database.py" "$BACKUP"

release_interrupted() {
    local status=$?
    trap - ERR
    printf 'Déploiement interrompu. Version précédente : %s. Sauvegarde : %s.\n' "$PREVIOUS" "$BACKUP" >&2
    if repo switch --detach "$PREVIOUS"; then
        manage collectstatic --noinput || true
        systemctl restart "${run_services[@]}" || true
    fi
    exit "$status"
}
trap release_interrupted ERR

systemctl stop "${run_services[@]}"
repo switch --detach "$RELEASE"
manage check --deploy
manage shell -c '
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

executor = MigrationExecutor(connection)
allowed = {("business", "0051_hospitality"), ("pharma", "0003_demandes_disponibilite")}
plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
other = [(migration.app_label, migration.name) for migration, backwards in plan
         if backwards or (migration.app_label, migration.name) not in allowed]
if other:
    raise SystemExit(f"Plan de migrations inattendu : {other}")
'
# Both release migrations only add tables and fields, so the previous code can resume after a failure.
manage migrate --noinput
manage migrate --check
manage collectstatic --noinput
systemctl start "${run_services[@]}"

curl_args=(--fail --silent --show-error --compressed --max-time 15 --retry 6 --retry-delay 2 --retry-connrefused)
for service in "${run_services[@]}"; do
    systemctl is-active --quiet "$service"
done
hotel=$(curl "${curl_args[@]}" "https://e-shelle.com/business/hebergement/?release=$RELEASE")
pharma=$(curl "${curl_args[@]}" "https://e-shelle.com/pharma/offre/?release=$RELEASE")
grep -F 'Demander une démonstration' <<< "$hotel" >/dev/null
grep -F 'Inscrire mon officine' <<< "$pharma" >/dev/null
curl "${curl_args[@]}" "https://e-shelle.com/static/img/es-hospitality-hero.jpg" -o /dev/null
curl "${curl_args[@]}" "https://e-shelle.com/static/img/es-pharma-officine.jpg" -o /dev/null

trap - ERR
printf 'Version vérifiée : %s\nSauvegarde vérifiée : %s\n' "$RELEASE" "$BACKUP"
