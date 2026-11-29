#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
BASE=ac6c16f2d5f1ee86a2c3ef3ba53686f5d773ff21
SERVICE=eshelle.service
ASSETS=(css/es-home.css js/eshelle.js img/restaurant-demo.jpeg img/immobilier-agences.webp)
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
BACKUP=$(mktemp -d /var/backups/eshelle-agents.XXXXXX)
for asset in "${ASSETS[@]}"; do
    [[ -d staticfiles/${asset%/*} ]]
    if [[ -e staticfiles/$asset ]]; then
        mkdir -p -- "$BACKUP/${asset%/*}"
        cp -p -- "staticfiles/$asset" "$BACKUP/$asset"
    fi
done

published=()
temp_file=""
publish() {
    local source=$1 target=$2
    temp_file=$(mktemp "${target}.XXXXXX") || return
    install -m 0644 -- "$source" "$temp_file" || return
    mv -f -- "$temp_file" "$target" || return
    temp_file=""
}
rollback() {
    local status=$?
    local recovery_failed=0 asset
    trap - ERR
    set +e
    printf 'Vérification échouée. Restauration de %s. Copie des médias statiques : %s\n' "$PREVIOUS" "$BACKUP" >&2
    if [[ -n $temp_file ]]; then rm -f -- "$temp_file"; fi
    for asset in "${published[@]}"; do
        if [[ -e $BACKUP/$asset ]]; then
            if ! publish "$BACKUP/$asset" "staticfiles/$asset"; then
                recovery_failed=1
                if [[ -n $temp_file ]]; then rm -f -- "$temp_file"; fi
            fi
        else
            rm -f -- "staticfiles/$asset" || recovery_failed=1
        fi
    done
    if ! repo switch --detach "$PREVIOUS" || ! systemctl restart "$SERVICE"; then recovery_failed=1; fi
    if [[ $recovery_failed == 1 ]]; then echo 'Restauration partielle. Vérifie le service et les fichiers sauvegardés.' >&2; fi
    exit "$status"
}
repo switch --detach "$RELEASE"
trap rollback ERR
app .venv/bin/python manage.py check
app .venv/bin/python manage.py migrate --check
for asset in "${ASSETS[@]}"; do
    published+=("$asset")
    publish "static/$asset" "staticfiles/$asset"
done
systemctl restart "$SERVICE"

curl_options=(-fsS --compressed --max-time 15 --retry 6 --retry-delay 3 --retry-connrefused)
home=$(curl "${curl_options[@]}" "https://e-shelle.com/?release=$RELEASE") || false
grep -F 'class="navbar es-main-navbar"' <<< "$home" >/dev/null
grep -F 'href="/agents-ia/"' <<< "$home" >/dev/null
grep -F 'data-hero-slides' <<< "$home" >/dev/null
catalogue=$(curl "${curl_options[@]}" "https://e-shelle.com/agents-ia/?release=$RELEASE") || false
grep -F 'class="es-agents-search"' <<< "$catalogue" >/dev/null
grep -F '83 agents, logiciels et outils' <<< "$catalogue" >/dev/null
for asset in "${ASSETS[@]}"; do
    curl "${curl_options[@]}" "https://e-shelle.com/static/$asset?release=$RELEASE" | cmp -s "static/$asset" -
done
systemctl is-active --quiet "$SERVICE"
trap - ERR
printf 'Version catalogue vérifiée : %s\nCopie des médias statiques : %s\n' "$RELEASE" "$BACKUP"
