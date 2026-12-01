#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
BASE=c35beb49082063b02520b8444eb00465697d219a
WEB=eshelle.service
[[ $EUID == 0 && $RELEASE =~ ^[0-9a-f]{40}$ ]]
exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9 || { echo 'Un déploiement E-Shelle est déjà en cours.' >&2; exit 1; }

APP=$(systemctl show "$WEB" -p WorkingDirectory --value)
APP_USER=$(systemctl show "$WEB" -p User --value)
[[ $APP == /* && -n $APP_USER && -x $APP/.venv/bin/python && -d $APP/.git ]]
GIT_USER=$(stat -c %U "$APP/.git")
repo() { sudo -n -H -u "$GIT_USER" git -C "$APP" "$@"; }
manage() { sudo -n -H -u "$APP_USER" .venv/bin/python manage.py "$@"; }

STATUS=$(repo status --porcelain --untracked-files=no)
if [[ -n $STATUS ]]; then
    printf 'Modifications suivies sur le serveur.\n%s\n' "$STATUS" >&2
    exit 1
fi

PREVIOUS=$(repo rev-parse HEAD)
if [[ $(repo rev-parse "$RELEASE^") != "$BASE" || ( $PREVIOUS != "$BASE" && $PREVIOUS != "$RELEASE" ) ]]; then
    printf 'Version serveur %s. Version de départ attendue %s.\n' "$PREVIOUS" "$BASE" >&2
    exit 1
fi

rollback() {
    local status=$?
    trap - ERR
    if repo switch --detach "$PREVIOUS" && systemctl restart "$WEB"; then
        printf 'Déploiement interrompu. Version précédente rétablie : %s\n' "$PREVIOUS" >&2
    else
        printf 'Déploiement interrompu. Vérifiez le retour à la version %s et le service %s.\n' "$PREVIOUS" "$WEB" >&2
    fi
    exit "$status"
}

CURL=(-fsS --compressed --max-time 15 --retry 6 --retry-delay 3 --retry-connrefused)
verify_landing() {
    local language=$1 adgen=$2 films=$3 html
    html=$(curl "${CURL[@]}" -H "Accept-Language: $language" "https://e-shelle.com/video-publicitaire/?release=$RELEASE") || return
    if ! grep -Fq "class=\"ev-btn ev-btn-light\" href=\"/pub/\">$adgen</a>" <<< "$html" ||
       ! grep -Fq "class=\"ev-btn ev-btn-light\" href=\"/pub/films/\">$films</a>" <<< "$html"; then
        printf 'Boutons AdGen ou Films et séries introuvables sur la vitrine (%s).\n' "$language" >&2
        return 1
    fi
}

cd "$APP"
systemctl is-active --quiet "$WEB"
trap rollback ERR
if [[ $PREVIOUS != "$RELEASE" ]]; then
    repo switch --detach "$RELEASE"
fi
manage check
manage migrate --check
systemctl daemon-reload
systemctl restart "$WEB"

verify_landing fr 'Ouvrir AdGen' 'Films et séries'
verify_landing en 'Open AdGen' 'Films and series'
for page in pub/ pub/films/; do
    redirect=$(curl "${CURL[@]}" -o /dev/null -w '%{http_code}|%{redirect_url}' "https://e-shelle.com/$page")
    [[ $redirect == "302|https://e-shelle.com/accounts/login/?next=$page" ]]
done
systemctl is-active --quiet "$WEB"
trap - ERR
printf 'Liens AdGen et Films et séries vérifiés : %s\n' "$RELEASE"
