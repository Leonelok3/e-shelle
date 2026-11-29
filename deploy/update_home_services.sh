#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
BASE=4c6443c3663d1a29a90e77e4365c959e276ab756
DEMOS=7e5e405225a3a6821e8f62ca077e918ef2765d1e
SERVICE=eshelle.service
CSS=css/es-home.css
[[ $EUID == 0 && $RELEASE =~ ^[0-9a-f]{40}$ ]]
exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9 || { echo 'Un déploiement E-Shelle est déjà en cours.' >&2; exit 1; }

APP=$(systemctl show "$SERVICE" -p WorkingDirectory --value)
APP_USER=$(systemctl show "$SERVICE" -p User --value)
: "${APP:?Répertoire introuvable}" "${APP_USER:?Utilisateur du service introuvable}"
GIT_USER=$(stat -c %U "$APP/.git")
repo() { sudo -n -H -u "$GIT_USER" git -C "$APP" "$@"; }
app() { sudo -n -H -u "$APP_USER" "$@"; }

STATUS=$(repo status --porcelain --untracked-files=no)
if [[ -n $STATUS ]]; then
    printf 'Arrêt. Modifications suivies sur le serveur.\n%s\n' "$STATUS" >&2
    exit 1
fi
PREVIOUS=$(repo rev-parse HEAD)
if [[ ( $PREVIOUS != "$BASE" && $PREVIOUS != "$DEMOS" ) || $(repo rev-parse "$RELEASE^") != "$BASE" ]]; then
    printf 'Arrêt. Version serveur : %s. Versions compatibles : %s ou %s.\n' "$PREVIOUS" "$BASE" "$DEMOS" >&2
    exit 1
fi
systemctl is-active --quiet "$SERVICE"

cd "$APP"
BACKUP=$(mktemp -d /var/backups/eshelle-home-services.XXXXXX)
cp -p -- "staticfiles/$CSS" "$BACKUP/es-home.css"

css_tmp=""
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
    printf 'Déploiement interrompu. Restauration de %s. Copie CSS : %s\n' "$PREVIOUS" "$BACKUP" >&2
    if [[ -n $css_tmp ]]; then rm -f -- "$css_tmp"; fi
    publish_css "$BACKUP/es-home.css" || recovery_failed=1
    if [[ -n $css_tmp ]]; then rm -f -- "$css_tmp"; fi
    if ! repo switch --detach "$PREVIOUS" || ! systemctl restart "$SERVICE"; then recovery_failed=1; fi
    if [[ $recovery_failed == 1 ]]; then echo 'Restauration partielle. Vérifie le service et la copie CSS.' >&2; fi
    exit "$status"
}
repo switch --detach "$RELEASE"
trap rollback ERR
app .venv/bin/python manage.py check
app .venv/bin/python manage.py migrate --check
publish_css "static/$CSS"
systemctl restart "$SERVICE"

curl_options=(-fsS --compressed --max-time 15 --retry 6 --retry-delay 2 --retry-connrefused)
home=$(curl "${curl_options[@]}" "https://e-shelle.com/?release=$RELEASE") || false
for marker in 'es-home.css?v=services-entreprises' 'id="solutions-title"' 'id="metiers-title"' 'id="demos-restaurant"'; do
    grep -F "$marker" <<< "$home" >/dev/null
done
curl "${curl_options[@]}" "https://e-shelle.com/static/$CSS?v=services-entreprises&release=$RELEASE" | cmp -s "static/$CSS" -
systemctl is-active --quiet "$SERVICE"
trap - ERR
printf 'Accueil entreprises vérifié : %s\nCopie CSS : %s\n' "$RELEASE" "$BACKUP"
