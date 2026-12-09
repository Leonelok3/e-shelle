#!/usr/bin/env bash
set -Eeuo pipefail

[[ $EUID == 0 && ${1:-} =~ ^[0-9a-f]{40}$ ]]
RELEASE=$1
SERVICE=eshelle.service
WORKER=eshelle-celery.service
ASSET=css/whatsapp-opt-in.css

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
[[ -z $(repo status --porcelain --untracked-files=no) ]] || {
    echo "Le serveur contient des modifications de fichiers suivis." >&2
    repo status --short --untracked-files=no
    exit 1
}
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
if systemctl is-active --quiet "$WORKER"; then
    services+=("$WORKER")
fi

manage migrate --check
BACKUP=$(mktemp -d /var/backups/eshelle-campagnes-whatsapp.XXXXXX)
chown "$APP_USER" "$BACKUP"
app .venv/bin/python deploy/backup_studio_database.py "$BACKUP"
if [[ -f staticfiles/$ASSET ]]; then
    cp -p -- "staticfiles/$ASSET" "$BACKUP/whatsapp-opt-in.css"
fi

temporary=
published=false
rollback() {
    local status=$?
    trap - ERR
    set +e
    repo cherry-pick --abort 2>/dev/null
    if [[ -n $temporary ]]; then
        rm -f -- "$temporary"
    fi
    if $published; then
        if [[ -f $BACKUP/whatsapp-opt-in.css ]]; then
            cp -p -- "$BACKUP/whatsapp-opt-in.css" "staticfiles/$ASSET"
        else
            rm -f -- "staticfiles/$ASSET"
        fi
    fi
    if repo switch --detach "$PREVIOUS"; then
        systemctl restart "${services[@]}"
    fi
    echo "Déploiement interrompu. Sauvegarde : $BACKUP" >&2
    exit "$status"
}
trap rollback ERR

if $apply_release; then
    repo switch --detach "$PREVIOUS"
    repo -c user.name="E-Shelle Deploy" -c user.email="eshelle-deploy@users.noreply.github.com" cherry-pick -x "$RELEASE"
fi
manage check
manage shell -c '
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
executor = MigrationExecutor(connection)
plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
actual = {(migration.app_label, migration.name, backwards) for migration, backwards in plan}
allowed = {("whatsapp_commerce", "0028_managed_campaign_requests", False)}
if not actual <= allowed:
    raise SystemExit(f"Migrations inattendues : {sorted(actual - allowed)}")
'
manage migrate whatsapp_commerce 0028_managed_campaign_requests --noinput
manage migrate --check

temporary=$(mktemp staticfiles/css/.whatsapp-opt-in.XXXXXX)
install -m 0644 "static/$ASSET" "$temporary"
mv -fT -- "$temporary" "staticfiles/$ASSET"
temporary=
published=true

systemctl restart "${services[@]}"
for service in "${services[@]}"; do
    systemctl is-active --quiet "$service"
done

curl_options=(--silent --show-error --retry 5 --retry-delay 2 --max-time 15)
landing=$(curl "${curl_options[@]}" --fail --compressed "https://e-shelle.com/campagnes-whatsapp-sms/?release=$RELEASE")
grep -F '/whatsapp-commerce/campaigns/' <<< "$landing" >/dev/null
curl "${curl_options[@]}" --fail --compressed "https://e-shelle.com/static/$ASSET?release=$RELEASE" +    | cmp -s "static/$ASSET" -
campaigns=$(curl "${curl_options[@]}" -o /dev/null -w '%{http_code}|%{redirect_url}' +    "https://e-shelle.com/whatsapp-commerce/campaigns/?release=$RELEASE")
[[ $campaigns == '302|'*'/login/?next='* ]]

opt_in=$(curl "${curl_options[@]}" -o /dev/null -w '%{http_code}' +    "https://e-shelle.com/whatsapp/inscription/?release=$RELEASE")
case "$opt_in" in
    200) printf 'Formulaire WhatsApp accessible.\n' ;;
    404)
        manage shell -c '
from whatsapp_agent.public_opt_in import opt_in_number
if opt_in_number():
    raise SystemExit("Formulaire indisponible malgré une configuration active.")
'
        printf 'Pour activer les formulaires, configurez WHATSAPP_MARKETING_OPT_IN_NUMBER.\n'
        ;;
    *) echo "Statut inattendu pour le formulaire WhatsApp : $opt_in" >&2; false ;;
esac

trap - ERR
printf 'Déploiement vérifié sur %s\nSauvegarde : %s\n' "$(repo rev-parse --short HEAD)" "$BACKUP"
