#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
BASE=f0d03f1043b0bf98d1c7cc2051f02b9700377ee7
SERVICES=(eshelle.service eshelle-celery.service eshelle-celerybeat.service)
ASSETS=(css/es-home.css css/es-restaurant-offer.css css/social-studio.css
        img/restaurant-parcours-demo.webp video/restaurant-parcours-demo.mp4)
[[ $EUID == 0 && $RELEASE =~ ^[0-9a-f]{40}$ ]]
exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9 || { echo 'Un déploiement E-Shelle est déjà en cours.' >&2; exit 1; }

APP=$(systemctl show "${SERVICES[0]}" -p WorkingDirectory --value)
APP_USER=$(systemctl show "${SERVICES[0]}" -p User --value)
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
if [[ $PREVIOUS != "$BASE" || $(repo rev-parse "$RELEASE^") != "$BASE" ]]; then
    printf 'Version serveur %s. Base attendue %s.\n' "$PREVIOUS" "$BASE" >&2
    exit 1
fi
for service in "${SERVICES[@]}"; do
    [[ $(systemctl show "$service" -p WorkingDirectory --value) == "$APP" ]]
    systemctl is-active --quiet "$service"
done

cd "$APP"
app .venv/bin/python manage.py migrate --check
BACKUP=$(mktemp -d /var/backups/eshelle-social.XXXXXX)
chown "$APP_USER" "$BACKUP"
app .venv/bin/python deploy/backup_studio_database.py "$BACKUP"
for asset in "${ASSETS[@]}"; do
    if [[ -e staticfiles/$asset ]]; then
        install -D -m 0644 "staticfiles/$asset" "$BACKUP/static/$asset"
    fi
done

published=()
temporary=''
publish_static() {
    local source=$1 destination=$2
    mkdir -p -- "${destination%/*}" || return
    temporary=$(mktemp "${destination}.XXXXXX") || return
    install -m 0644 -- "$source" "$temporary" || return
    mv -f -- "$temporary" "$destination" || return
    temporary=''
}

rollback() {
    local status=$? failed=0 asset
    trap - ERR
    set +e
    printf 'Échec du déploiement. Retour au code %s. Sauvegarde %s.\n' "$PREVIOUS" "$BACKUP" >&2
    systemctl stop "${SERVICES[2]}" "${SERVICES[0]}" "${SERVICES[1]}" || failed=1
    if [[ -n $temporary ]]; then rm -f -- "$temporary"; fi
    for asset in "${published[@]}"; do
        if [[ -e $BACKUP/static/$asset ]]; then
            publish_static "$BACKUP/static/$asset" "staticfiles/$asset" || failed=1
        else
            rm -f -- "staticfiles/$asset" || failed=1
        fi
    done
    if repo switch --detach "$PREVIOUS"; then
        systemctl start "${SERVICES[@]}" || failed=1
    else
        failed=1
    fi
    if [[ $failed == 1 ]]; then echo 'Retour incomplet. Vérifiez les services et la sauvegarde.' >&2; fi
    exit "$status"
}
trap rollback ERR
systemctl stop "${SERVICES[2]}" "${SERVICES[0]}" "${SERVICES[1]}"
repo switch --detach "$RELEASE"
app .venv/bin/python manage.py check
app .venv/bin/python manage.py shell -c '
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

expected = {
    ("social_studio", "0001_initial", False),
    ("social_studio", "0002_remove_socialpost_social_single_variant_per_channel_and_more", False),
    ("social_studio", "0003_marketing_opportunities", False),
    ("whatsapp_commerce", "0022_whatsappofferclick_social_post", False),
}
executor = MigrationExecutor(connection)
plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
actual = {(migration.app_label, migration.name, backwards) for migration, backwards in plan}
if not actual <= expected:
    raise SystemExit(f"Migrations inattendues : {sorted(actual - expected)}")
'
# Les tables du Studio Social et le lien WhatsApp nullable sont compatibles avec le code précédent.
app .venv/bin/python manage.py migrate --noinput
app .venv/bin/python manage.py migrate --check
for asset in "${ASSETS[@]}"; do
    published+=("$asset")
    publish_static "static/$asset" "staticfiles/$asset"
done
systemctl start "${SERVICES[@]}"

CURL=(-fsS --compressed --max-time 20 --retry 6 --retry-delay 3 --retry-connrefused)
for path in '' 'restaurant/'; do
    html=$(curl "${CURL[@]}" "https://e-shelle.com/${path}?release=$RELEASE")
    grep -F 'restaurant-parcours-demo.mp4' <<< "$html" >/dev/null
    grep -F 'id="offre-lancement-restaurant"' <<< "$html" >/dev/null
done
marketing=$(curl "${CURL[@]}" -o /dev/null -w '%{http_code}|%{redirect_url}' "https://e-shelle.com/marketing/?release=$RELEASE")
if [[ $marketing != '302|'*'/login/?next='* ]]; then
    printf 'Redirection Studio Social inattendue (%s).\n' "$marketing" >&2
    false
fi
for asset in "${ASSETS[@]}"; do
    curl "${CURL[@]}" "https://e-shelle.com/static/$asset?release=$RELEASE" | cmp -s "static/$asset" -
done
for service in "${SERVICES[@]}"; do systemctl is-active --quiet "$service"; done
trap - ERR
printf 'Version vérifiée %s\nSauvegarde %s\n' "$RELEASE" "$BACKUP"
