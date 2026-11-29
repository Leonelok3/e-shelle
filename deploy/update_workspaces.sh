#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
BASE=8322e6afd760420934c81f4a97562b4920d230c9
SERVICE=eshelle.service
CSS=css/es-workspace.css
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
if [[ $PREVIOUS != "$BASE" || $(repo rev-parse "$RELEASE^") != "$BASE" ]]; then
    printf 'Arrêt. Version serveur : %s. Base requise : %s.\n' "$PREVIOUS" "$BASE" >&2
    exit 1
fi
systemctl is-active --quiet "$SERVICE"

cd "$APP"
[[ -d staticfiles/css ]]
BACKUP=$(mktemp -d /var/backups/eshelle-workspaces.XXXXXX)
if [[ -e staticfiles/$CSS ]]; then cp -p -- "staticfiles/$CSS" "$BACKUP/es-workspace.css"; fi
css_tmp=""
css_published=0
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
    if [[ $css_published == 1 ]]; then
        if [[ -e $BACKUP/es-workspace.css ]]; then
            publish_css "$BACKUP/es-workspace.css" || recovery_failed=1
        else
            rm -f -- "staticfiles/$CSS" || recovery_failed=1
        fi
    fi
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
css_published=1
systemctl restart "$SERVICE"

curl_options=(-fsS --compressed --max-time 15 --retry 6 --retry-delay 2 --retry-connrefused)
home=$(curl "${curl_options[@]}" "https://e-shelle.com/?release=$RELEASE") || false
grep -F 'id="solutions-title"' <<< "$home" >/dev/null
for route in 'dashboard/' 'dashboard/?espace=administration' 'business/dashboard/' 'business/partner/dashboard/'; do
    response=$(curl "${curl_options[@]}" -o /dev/null -w '%{http_code}|%{redirect_url}' "https://e-shelle.com/$route")
    if [[ $response != '302|'*'/login/?next='* ]]; then
        printf 'Protection inattendue pour %s (%s).\n' "$route" "$response" >&2
        false
    fi
done
curl "${curl_options[@]}" "https://e-shelle.com/static/$CSS?v=1&release=$RELEASE" | cmp -s "static/$CSS" -
systemctl is-active --quiet "$SERVICE"
trap - ERR
printf 'Tableau de bord vérifié : %s\nCopie CSS : %s\n' "$RELEASE" "$BACKUP"
