#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
BASE=b9907a68bfefafde38cbd912dae8454242a2bd42
SERVICE=eshelle.service
ASSETS=(
    css/es-video-sales.css
    img/oasis-lounge/spot.webp
    img/oasis-lounge/menu.webp
    img/oasis-lounge/milkshake.webp
    img/oasis-lounge/anniversaire.webp
    video/oasis-lounge/spot-vertical.mp4
)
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
BACKUP=$(mktemp -d /var/backups/eshelle-oasis-video.XXXXXX)
for asset in "${ASSETS[@]}"; do
    if [[ -e staticfiles/$asset ]]; then
        install -D -m 0644 -- "staticfiles/$asset" "$BACKUP/$asset"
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
install -d -m 0755 staticfiles/css staticfiles/img/oasis-lounge staticfiles/video/oasis-lounge
for asset in "${ASSETS[@]}"; do
    publish_asset "static/$asset" "staticfiles/$asset"
    published+=("$asset")
done
systemctl restart "$SERVICE"

CURL=(-fsS --compressed --max-time 15 --retry 6 --retry-delay 3 --retry-connrefused)
slug=oasis-lounge-bafoussam-bafoussam
smoke_language() {
    local language=$1 marker=$2 html
    html=$(curl "${CURL[@]}" -H "Accept-Language: $language" "https://e-shelle.com/video-publicitaire/?release=$RELEASE&lang=$language") || return
    grep -F "<html lang=\"$language\"" <<< "$html" >/dev/null &&
        grep -F "$marker" <<< "$html" >/dev/null &&
        grep -F 'es-video-sales.css?v=studio-oasis' <<< "$html" >/dev/null &&
        grep -F 'id="oasis-lounge-video"' <<< "$html" >/dev/null &&
        grep -F 'video/oasis-lounge/spot-vertical.mp4' <<< "$html" >/dev/null &&
        grep -F "href=\"/b/$slug/\"" <<< "$html" >/dev/null &&
        grep -F "href=\"/whatsapp-commerce/offres/$slug/10/\"" <<< "$html" >/dev/null &&
        grep -F "href=\"/whatsapp-commerce/offres/$slug/11/\"" <<< "$html" >/dev/null &&
        grep -F "href=\"/whatsapp-commerce/offres/$slug/12/\"" <<< "$html" >/dev/null
}
smoke_language fr 'Voir le spot d’Oasis Lounge'
smoke_language en 'Watch the Oasis Lounge spot'
for asset in "${ASSETS[@]}"; do
    curl "${CURL[@]}" "https://e-shelle.com/static/$asset?release=$RELEASE" | cmp -s "static/$asset" -
done
systemctl is-active --quiet "$SERVICE"
trap - ERR
printf 'Vitrine Oasis Lounge et médias vérifiés en production : %s\n' "$RELEASE"
