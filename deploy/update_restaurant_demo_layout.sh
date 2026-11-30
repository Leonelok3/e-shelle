#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
BASE=292293ca5d7e58d3d6cd5fae5c919516b752b9a5
SERVICE=eshelle.service
CSS=css/es-restaurant-offer.css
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
BACKUP=$(mktemp -d /var/backups/eshelle-restaurant-layout.XXXXXX)
if [[ -e staticfiles/$CSS ]]; then
    cp -p -- "staticfiles/$CSS" "$BACKUP/previous.css"
fi
css_tmp=""
css_published=false
publish_css() {
    css_tmp=$(mktemp "staticfiles/$CSS.XXXXXX") || return
    install -m 0644 -- "$1" "$css_tmp" || return
    mv -f -- "$css_tmp" "staticfiles/$CSS" || return
    css_tmp=""
}
rollback() {
    local status=$? recovery_failed=0
    trap - ERR
    set +e
    if "$css_published"; then
        if [[ -f $BACKUP/previous.css ]]; then
            publish_css "$BACKUP/previous.css" || recovery_failed=1
        else
            rm -f -- "staticfiles/$CSS" || recovery_failed=1
        fi
    fi
    if [[ -n $css_tmp ]]; then rm -f -- "$css_tmp"; fi
    if ! repo switch --detach "$PREVIOUS" || ! systemctl restart "$SERVICE"; then recovery_failed=1; fi
    printf 'Déploiement interrompu. Version précédente : %s. Sauvegarde CSS : %s\n' "$PREVIOUS" "$BACKUP" >&2
    if [[ $recovery_failed == 1 ]]; then echo 'Vérifiez la restauration du service et du CSS.' >&2; fi
    exit "$status"
}
trap rollback ERR
if [[ $PREVIOUS != "$RELEASE" ]]; then
    repo switch --detach "$RELEASE"
fi
app .venv/bin/python manage.py check
app .venv/bin/python manage.py migrate --check
mkdir -p staticfiles/css
publish_css "static/$CSS"
css_published=true
systemctl restart "$SERVICE"

CURL=(-fsS --compressed --max-time 15 --retry 6 --retry-delay 3 --retry-connrefused)
HOME_HTML=$(curl "${CURL[@]}" "https://e-shelle.com/?release=$RELEASE")
grep -F 'es-restaurant-demo-player-featured" id="demo-menu-accueil"' <<< "$HOME_HTML" >/dev/null
grep -F 'es-restaurant-offer.css?v=demo-presentation' <<< "$HOME_HTML" >/dev/null
curl "${CURL[@]}" "https://e-shelle.com/static/$CSS?v=demo-presentation&release=$RELEASE" | cmp -s "static/$CSS" -
curl "${CURL[@]}" "https://e-shelle.com/static/video/restaurant-parcours-demo.mp4" -o /dev/null
systemctl is-active --quiet "$SERVICE"
trap - ERR
printf 'Grande vidéo restaurant vérifiée : %s\n' "$RELEASE"
