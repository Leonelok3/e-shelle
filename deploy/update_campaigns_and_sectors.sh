#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
BASE=4da7db25a6e3bf411bc45af5e437165d840ed59e
SERVICE=eshelle.service
ASSETS=(css/es-whatsapp-campaigns.css js/eshelle.js)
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
app .venv/bin/python manage.py migrate --check
BACKUP=$(mktemp -d /var/backups/eshelle-campaign-layout.XXXXXX)
mkdir -p "$BACKUP/css" "$BACKUP/js"
for asset in "${ASSETS[@]}"; do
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
app .venv/bin/python manage.py migrate --check
mkdir -p staticfiles/css staticfiles/js
for asset in "${ASSETS[@]}"; do
    publish_asset "static/$asset" "staticfiles/$asset"
    published+=("$asset")
done
systemctl restart "$SERVICE"

CURL=(-fsS --compressed --max-time 15 --retry 6 --retry-delay 3 --retry-connrefused)
home=$(curl "${CURL[@]}" -H 'Accept-Language: fr' "https://e-shelle.com/?release=$RELEASE")
grep -F '<summary class="nav-link es-sector-toggle">' <<< "$home" >/dev/null
grep -F 'href="/marketing/" class="nav-link"' <<< "$home" >/dev/null
for asset in "${ASSETS[@]}"; do
    curl "${CURL[@]}" "https://e-shelle.com/static/$asset?release=$RELEASE" | cmp -s "static/$asset" -
done
access=$(curl "${CURL[@]}" -o /dev/null -w '%{http_code} %{redirect_url}' "https://e-shelle.com/whatsapp-commerce/campaigns/")
[[ $access == '302 https://e-shelle.com/accounts/login/'* ]]
systemctl is-active --quiet "$SERVICE"
trap - ERR
printf 'Menu Secteurs, fichiers Campagnes et accès vérifiés : %s\n' "$RELEASE"
