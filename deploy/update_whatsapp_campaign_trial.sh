#!/usr/bin/env bash
set -Eeuo pipefail

[[ $EUID == 0 && ${1:-} =~ ^[0-9a-f]{40}$ ]]
release=$1
service=eshelle.service
worker=eshelle-celery.service
assets=(css/es-whatsapp-campaigns.css js/whatsapp-campaign-demo.js)

exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9 || { echo "Un déploiement E-Shelle est déjà en cours." >&2; exit 1; }

app=$(systemctl show "$service" -p WorkingDirectory --value)
app_user=$(systemctl show "$service" -p User --value)
[[ $app == /* && -n $app_user && -d $app/.git && -x $app/.venv/bin/python ]]
cd "$app"
git_user=$(stat -c %U .git)
repo() { sudo -n -H -u "$git_user" git -C "$app" "$@"; }
manage() { sudo -n -H -u "$app_user" .venv/bin/python manage.py "$@"; }

repo merge-base --is-ancestor "$release" FETCH_HEAD
previous=$(repo rev-parse HEAD)
if [[ -n $(repo status --porcelain --untracked-files=no) ]]; then
    repo status --short --untracked-files=no
    exit 1
fi
mapfile -d '' -t changed < <(repo diff-tree --no-commit-id --name-only -r -z "$release")
[[ ${#changed[@]} -gt 0 ]]
apply_release=false
if ! repo diff --quiet "$previous" "$release" -- "${changed[@]}"; then
    if ! repo diff --quiet "$previous" "$release^" -- "${changed[@]}"; then
        echo "Les fichiers concernés ont divergé sur le serveur." >&2
        repo diff --name-status "$previous" "$release^" -- "${changed[@]}"
        exit 1
    fi
    apply_release=true
fi

systemctl is-active --quiet "$service"
services=("$service")
if systemctl is-active --quiet "$worker"; then services+=("$worker"); fi
manage check_whatsapp_delivery --require-official-number
backup=$(mktemp -d /var/backups/eshelle-whatsapp-essai.XXXXXX)
chown "$app_user" "$backup"
sudo -n -H -u "$app_user" .venv/bin/python deploy/backup_studio_database.py "$backup"
for asset in "${assets[@]}"; do
    if [[ -f "staticfiles/$asset" ]]; then
        install -D -m 0644 "staticfiles/$asset" "$backup/static/$asset"
    fi
done

published=()
temporary=
rollback() {
    local error=$?
    trap - ERR
    set +e
    repo cherry-pick --abort 2>/dev/null
    if [[ -n $temporary ]]; then rm -f -- "$temporary"; fi
    for asset in "${published[@]}"; do
        if [[ -f "$backup/static/$asset" ]]; then
            install -D -m 0644 "$backup/static/$asset" "staticfiles/$asset"
        else
            rm -f -- "staticfiles/$asset"
        fi
    done
    if repo switch --detach "$previous"; then
        systemctl restart "${services[@]}"
    fi
    printf 'Déploiement interrompu. Sauvegarde : %s\n' "$backup" >&2
    exit "$error"
}
trap rollback ERR

if $apply_release; then
    repo switch --detach "$previous"
    repo -c user.name="E-Shelle Deploy" -c user.email="eshelle-deploy@users.noreply.github.com" cherry-pick -x "$release"
fi
manage check
manage shell -c '
from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

required = ("WHATSAPP_COMMERCE_ENABLED", "WHATSAPP_PHONE_ID", "WHATSAPP_APP_SECRET",
            "WHATSAPP_TECH_PROVIDER_APP_ID", "WHATSAPP_TECH_PROVIDER_APP_SECRET",
            "WHATSAPP_EMBEDDED_SIGNUP_CONFIG_ID")
missing = [key for key in required if not getattr(settings, key, None)]
if settings.WHATSAPP_DRY_RUN:
    missing.append("WHATSAPP_DRY_RUN=false")
if missing:
    raise SystemExit("Configuration WhatsApp requise : " + ", ".join(missing))

executor = MigrationExecutor(connection)
plan = executor.migration_plan([("whatsapp_commerce", "0030_campaign_inbox_demo")])
allowed = {"0029_campaign_trials", "0030_campaign_inbox_demo"}
unexpected = [(migration.app_label, migration.name) for migration, backwards in plan
              if backwards or migration.app_label != "whatsapp_commerce" or migration.name not in allowed]
if unexpected:
    raise SystemExit(f"Migrations préalables nécessaires : {unexpected}")
'
manage migrate whatsapp_commerce 0030_campaign_inbox_demo --noinput

for asset in "${assets[@]}"; do
    mkdir -p -- "staticfiles/${asset%/*}"
    temporary=$(mktemp "staticfiles/${asset%/*}/.wa-campaign.XXXXXX")
    install -m 0644 "static/$asset" "$temporary"
    published+=("$asset")
    mv -fT -- "$temporary" "staticfiles/$asset"
    temporary=
done

systemctl restart "${services[@]}"
for unit in "${services[@]}"; do systemctl is-active --quiet "$unit"; done

origin=https://e-shelle.com
demo=/whatsapp-commerce/campaigns/demo/
curl_options=(-q --silent --show-error --compressed --retry 5 --retry-delay 2 --max-time 15)
landing=$(curl "${curl_options[@]}" --fail "$origin/campagnes-whatsapp-sms/?release=$release")
grep -F "$demo" <<< "$landing" >/dev/null
for path in "$demo" "${demo}etat/" "${demo}qr.png" /whatsapp-commerce/campaigns/1/essai/; do
    status=$(curl "${curl_options[@]}" -o /dev/null -w '%{http_code}|%{redirect_url}' "$origin$path?release=$release")
    [[ $status == '302|'*'/login/?next='* ]]
done
for asset in "${assets[@]}"; do
    curl "${curl_options[@]}" --fail "$origin/static/$asset?release=$release" | cmp -s "static/$asset" -
done

trap - ERR
printf 'Démo et essai WhatsApp vérifiés sur %s\nSauvegarde : %s\n' "$(repo rev-parse --short HEAD)" "$backup"
