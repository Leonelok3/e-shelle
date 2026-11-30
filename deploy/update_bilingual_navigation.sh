#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
BASE=356ef109a3bb1a06a5c9304b0a09d0d53e00040d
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
rollback() {
    local status=$?
    trap - ERR
    printf 'Déploiement interrompu. Version à restaurer %s.\n' "$PREVIOUS" >&2
    if ! repo switch --detach "$PREVIOUS" || ! systemctl restart "$SERVICE"; then
        echo 'Vérifiez la version et l’état des services sur le serveur.' >&2
    fi
    exit "$status"
}

trap rollback ERR
if [[ $PREVIOUS != "$RELEASE" ]]; then
    repo switch --detach "$RELEASE"
fi
app .venv/bin/python manage.py check
app .venv/bin/python manage.py migrate --check
systemctl restart "$SERVICE"

CURL=(-fsS --compressed --max-time 15 --retry 6 --retry-delay 3 --retry-connrefused)
smoke_language() {
    local path=$1 language=$2 marker=$3 html
    html=$(curl "${CURL[@]}" -H "Accept-Language: $language" "https://e-shelle.com/${path}?release=$RELEASE&lang=$language")
    if ! grep -F -- "<html lang=\"$language\"" <<< "$html" >/dev/null ||
       ! grep -F -- "$marker" <<< "$html" >/dev/null; then
        printf 'Traduction %s introuvable sur /%s.\n' "$language" "$path" >&2
        return 1
    fi
}
smoke_language 'agents-ia/' fr 'Vendeur WhatsApp et vocal'
smoke_language 'agents-ia/' en 'WhatsApp Sales and Voice Agent'
smoke_language 'immobilier/agences/' fr 'De la première question à la visite confirmée'
smoke_language 'immobilier/agences/' en 'From the first enquiry to a confirmed viewing'
systemctl is-active --quiet "$SERVICE"
trap - ERR
printf 'Version bilingue vérifiée %s\n' "$RELEASE"
