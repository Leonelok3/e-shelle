#!/usr/bin/env bash
set -Eeuo pipefail

[[ $EUID == 0 && ${1:-} =~ ^[0-9a-f]{40}$ ]]
RELEASE=$1
SERVICE=eshelle.service
WORKER=eshelle-celery.service
GUIDE=docs/Guide_Officiel_OCD_Live_E-Shelle.pdf

exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9 || { echo "Un déploiement E-Shelle est déjà en cours." >&2; exit 1; }

APP=$(systemctl show "$SERVICE" -p WorkingDirectory --value)
APP_USER=$(systemctl show "$SERVICE" -p User --value)
[[ $APP == /* && -n $APP_USER && -x $APP/.venv/bin/python && -d $APP/.git ]]
cd "$APP"
GIT_USER=$(stat -c %U .git)
repo() { sudo -n -H -u "$GIT_USER" git -C "$APP" "$@"; }
app() { sudo -n -H -u "$APP_USER" "$@"; }
manage() { app .venv/bin/python manage.py "$@"; }

repo merge-base --is-ancestor "$RELEASE" FETCH_HEAD
PREVIOUS=$(repo rev-parse HEAD)
if [[ -n $(repo status --porcelain --untracked-files=no) ]]; then
    repo status --short --untracked-files=no
    exit 1
fi
mapfile -d '' -t changed < <(repo diff-tree --no-commit-id --name-only -r -z "$RELEASE")
[[ ${#changed[@]} -gt 0 ]]
apply_release=false
if ! repo diff --quiet "$PREVIOUS" "$RELEASE" -- "${changed[@]}"; then
    if ! repo diff --quiet "$PREVIOUS" "$RELEASE^" -- "${changed[@]}"; then
        echo "Certains fichiers de cette version diffèrent sur le serveur." >&2
        repo diff --name-status "$PREVIOUS" "$RELEASE^" -- "${changed[@]}"
        exit 1
    fi
    apply_release=true
fi

systemctl is-active --quiet "$SERVICE"
services=("$SERVICE")
if systemctl is-active --quiet "$WORKER"; then services+=("$WORKER"); fi

manage migrate --check
BACKUP=$(mktemp -d /var/backups/eshelle-numero-whatsapp.XXXXXX)
chown "$APP_USER" "$BACKUP"
app .venv/bin/python deploy/backup_studio_database.py "$BACKUP"
if [[ -f staticfiles/$GUIDE ]]; then
    cp -p -- "staticfiles/$GUIDE" "$BACKUP/guide.pdf"
fi
guide_updated=false
temporary=

rollback() {
    local status=$?
    trap - ERR
    set +e
    repo cherry-pick --abort 2>/dev/null
    if [[ -n $temporary ]]; then rm -f -- "$temporary"; fi
    if $guide_updated; then
        if [[ -f $BACKUP/guide.pdf ]]; then
            cp -p -- "$BACKUP/guide.pdf" "staticfiles/$GUIDE"
        else
            rm -f -- "staticfiles/$GUIDE"
        fi
    fi
    if repo switch --detach "$PREVIOUS"; then
        systemctl restart "${services[@]}"
    fi
    printf 'Déploiement interrompu. Sauvegarde : %s\n' "$BACKUP" >&2
    exit "$status"
}
trap rollback ERR

if $apply_release; then
    repo switch --detach "$PREVIOUS"
    repo -c user.name="E-Shelle Deploy" -c user.email="eshelle-deploy@users.noreply.github.com" cherry-pick -x "$RELEASE"
fi
manage check
manage check_whatsapp_delivery --require-official-number
manage shell -c '
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
executor = MigrationExecutor(connection)
planned = executor.migration_plan(executor.loader.graph.leaf_nodes())
actual = {(migration.app_label, migration.name, backwards) for migration, backwards in planned}
allowed = {
    ("dashboard", "0006_alter_parametreplateforme_telephone_and_more", False),
    ("gaz", "0004_alter_depotgaz_whatsapp", False),
    ("jobs", "0011_alter_offrejob_whatsapp", False),
    ("ocd_live", "0006_alter_opportunity_whatsapp_contact", False),
    ("pharma", "0002_alter_pharmacie_whatsapp", False),
    ("pressing", "0002_alter_pressing_whatsapp", False),
    ("transport_core", "0002_alter_trajet_whatsapp", False),
}
if not actual <= allowed:
    raise SystemExit(f"Migrations inattendues : {sorted(actual - allowed)}")
'
manage migrate --noinput
manage migrate --check

mkdir -p -- "staticfiles/${GUIDE%/*}"
temporary=$(mktemp staticfiles/docs/.ocd-live-guide.XXXXXX)
install -m 0644 "static/$GUIDE" "$temporary"
mv -fT -- "$temporary" "staticfiles/$GUIDE"
temporary=
guide_updated=true

systemctl restart "${services[@]}"
for service in "${services[@]}"; do systemctl is-active --quiet "$service"; done

curl_options=(-q --silent --show-error --fail --compressed --retry 5 --retry-delay 2 --max-time 15)
for url in 'services/contact/' 'campagnes-whatsapp-sms/' 'whatsapp/inscription/'; do
    html=$(curl "${curl_options[@]}" "https://e-shelle.com/$url?release=$RELEASE")
    grep -F '237687156257' <<< "$html" >/dev/null
done
curl "${curl_options[@]}" "https://e-shelle.com/static/$GUIDE?release=$RELEASE" | cmp -s "static/$GUIDE" -
manage update_eshelle_whatsapp --apply

trap - ERR
printf 'Nouveau numéro vérifié sur %s\nSauvegarde : %s\n' "$(repo rev-parse --short HEAD)" "$BACKUP"
