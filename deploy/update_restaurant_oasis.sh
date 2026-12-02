#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
BASE=49b3e6aef90ccdb6d2c09214c78af4205810e294
SERVICE=eshelle.service
[[ $EUID == 0 && $RELEASE =~ ^[0-9a-f]{40}$ ]]
exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9 || { echo 'Un déploiement E-Shelle est déjà en cours.' >&2; exit 1; }

APP=$(systemctl show "$SERVICE" -p WorkingDirectory --value)
APP_USER=$(systemctl show "$SERVICE" -p User --value)
[[ $APP == /* && -n $APP_USER && -x $APP/.venv/bin/python && -d $APP/.git ]]
GIT_USER=$(stat -c %U "$APP/.git")
repo() { sudo -n -H -u "$GIT_USER" git -C "$APP" "$@"; }
app() { sudo -n -H -u "$APP_USER" "$@"; }

PREVIOUS=$(repo rev-parse HEAD)
if [[ $(repo rev-parse "$RELEASE^") != "$BASE" || ( $PREVIOUS != "$BASE" && $PREVIOUS != "$RELEASE" ) ]]; then
    printf 'Version serveur %s. Base attendue %s.\n' "$PREVIOUS" "$BASE" >&2
    exit 1
fi
if [[ -n $(repo status --porcelain --untracked-files=no) ]]; then
    echo 'Modifications suivies sur le serveur.' >&2
    exit 1
fi

rollback() {
    local status=$?
    trap - ERR
    if [[ $PREVIOUS != "$RELEASE" ]]; then
        if repo switch --detach "$PREVIOUS" && systemctl restart "$SERVICE"; then
            printf 'Version précédente rétablie : %s\n' "$PREVIOUS" >&2
        else
            echo 'Retour à la version précédente incomplet, vérifiez le service.' >&2
        fi
    fi
    exit "$status"
}

cd "$APP"
trap rollback ERR
if [[ $PREVIOUS != "$RELEASE" ]]; then
    repo switch --detach "$RELEASE"
fi
app .venv/bin/python manage.py check
app .venv/bin/python manage.py migrate --check
systemctl restart "$SERVICE"

CURL=(-fsS --compressed --max-time 15 --retry 6 --retry-delay 2 --retry-connrefused)
ORIGIN=https://e-shelle.com
slug=oasis-lounge-bafoussam-bafoussam
restaurant=$(curl "${CURL[@]}" -H 'Accept-Language: fr' "$ORIGIN/restaurant/?release=$RELEASE")
video=$(curl "${CURL[@]}" -H 'Accept-Language: fr' "$ORIGIN/video-publicitaire/?release=$RELEASE")
grep -F 'Ton menu en ligne. Tes clients sur WhatsApp.' <<< "$restaurant" >/dev/null
grep -F 'id="annuaire"' <<< "$restaurant" >/dev/null
grep -F 'id="demo-menu-restaurant"' <<< "$restaurant" >/dev/null
grep -F "href=\"/b/$slug/catalogue/\"" <<< "$restaurant" >/dev/null
for html in "$restaurant" "$video"; do
    grep -F 'id="oasis-lounge-video"' <<< "$html" >/dev/null
    grep -F 'video/oasis-lounge/spot-vertical.mp4' <<< "$html" >/dev/null
    for offer in 10 11 12; do
        grep -F "href=\"/whatsapp-commerce/offres/$slug/$offer/\"" <<< "$html" >/dev/null
    done
done

ASSETS=(
    css/es-video-sales.css
    img/oasis-lounge/spot.webp
    img/oasis-lounge/menu.webp
    img/oasis-lounge/milkshake.webp
    img/oasis-lounge/anniversaire.webp
    video/oasis-lounge/spot-vertical.mp4
)
for asset in "${ASSETS[@]}"; do
    curl "${CURL[@]}" "$ORIGIN/static/$asset?release=$RELEASE" | cmp -s "static/$asset" -
done
systemctl is-active --quiet "$SERVICE"
trap - ERR
printf 'Page Restaurants et vitrine Oasis Lounge vérifiées en production : %s\n' "$RELEASE"
