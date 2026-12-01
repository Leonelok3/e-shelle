#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
BASE=cceabe46edb3778667b0f5699c5fbe9d1aa4ed2d
WEB=eshelle.service
[[ $EUID == 0 && $RELEASE =~ ^[0-9a-f]{40}$ ]]
exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9 || { echo 'Un déploiement E-Shelle est déjà en cours.' >&2; exit 1; }

APP=$(systemctl show "$WEB" -p WorkingDirectory --value)
[[ $APP == /* && -d $APP/.git ]]
GIT_USER=$(stat -c %U "$APP/.git")
repo() { sudo -n -H -u "$GIT_USER" git -C "$APP" "$@"; }

STATUS=$(repo status --porcelain --untracked-files=no)
if [[ -n $STATUS ]]; then
    printf 'Modifications suivies sur le VPS.\n%s\n' "$STATUS" >&2
    exit 1
fi
PREVIOUS=$(repo rev-parse HEAD)
if [[ $(repo rev-parse "$RELEASE^") != "$BASE" || ( $PREVIOUS != "$BASE" && $PREVIOUS != "$RELEASE" ) ]]; then
    printf 'Version serveur inattendue %s. Base attendue %s.\n' "$PREVIOUS" "$BASE" >&2
    exit 1
fi
systemctl is-active --quiet "$WEB"

rollback() {
    local status=$1
    if (( BASH_SUBSHELL > 0 )); then return "$status"; fi
    trap - ERR INT TERM
    if repo switch --detach "$PREVIOUS" && systemctl restart "$WEB"; then
        printf 'Contrôle échoué. Version précédente rétablie %s.\n' "$PREVIOUS" >&2
    else
        printf 'Contrôle échoué. Vérifiez le retour à la version %s.\n' "$PREVIOUS" >&2
    fi
    exit "$status"
}

trap 'rollback "$?"' ERR
trap 'rollback 130' INT
trap 'rollback 143' TERM
if [[ $PREVIOUS != "$RELEASE" ]]; then
    repo switch --detach "$RELEASE"
fi
systemctl restart "$WEB"

for route in '' 'video-publicitaire/'; do
    html=$(curl -fsS --compressed --max-time 12 --retry 8 --retry-delay 2 --retry-max-time 30 \
        --retry-connrefused "https://e-shelle.com/${route}?release=$RELEASE")
    if [[ $html != *$'#main-navbar.es-main-navbar {\n      overflow: visible;'* ||
          $html != *'#main-navbar.es-main-navbar { overflow: hidden; }'* ]]; then
        printf 'Style de navigation introuvable sur /%s.\n' "$route" >&2
        rollback 1
    fi
done
systemctl is-active --quiet "$WEB"
trap - ERR INT TERM
printf 'Menus Secteurs et Studio vidéo vérifiés en production %s\n' "$RELEASE"
