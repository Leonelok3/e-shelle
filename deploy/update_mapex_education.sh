#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
BASE=59ec7bf03b35c5cffbaf3dc017added6ac04f6a7
SERVICES=(eshelle.service eshelle-celery.service eshelle-celerybeat.service)
[[ $EUID == 0 && $RELEASE =~ ^[0-9a-f]{40}$ ]]
exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9 || { echo 'Un déploiement E-Shelle est déjà en cours.' >&2; exit 1; }

APP=$(systemctl show "${SERVICES[0]}" -p WorkingDirectory --value)
APP_USER=$(systemctl show "${SERVICES[0]}" -p User --value)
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
for service in "${SERVICES[@]}"; do
    [[ $(systemctl show "$service" -p WorkingDirectory --value) == "$APP" ]]
done

cd "$APP"
app .venv/bin/python manage.py migrate --check
rollback() {
    local status=$?
    trap - ERR
    printf 'Déploiement interrompu. Version à restaurer %s.\n' "$PREVIOUS" >&2
    if ! repo switch --detach "$PREVIOUS" || ! systemctl restart "${SERVICES[@]}"; then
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
systemctl restart "${SERVICES[@]}"

CURL=(-fsS --compressed --max-time 15 --retry 6 --retry-delay 3 --retry-connrefused)
education=$(curl "${CURL[@]}" "https://e-shelle.com/centres-de-soutien/?release=$RELEASE")
grep -F 'id="mapex-programmes"' <<< "$education" >/dev/null
grep -F -- '--mapex-pink:' <<< "$education" >/dev/null
grep -F '10 000 XAF / mois' <<< "$education" >/dev/null
for path in '' 'edu/'; do
    html=$(curl "${CURL[@]}" "https://e-shelle.com/${path}?release=$RELEASE")
    grep -F '/centres-de-soutien/' <<< "$html" >/dev/null
done
for service in "${SERVICES[@]}"; do systemctl is-active --quiet "$service"; done
trap - ERR
printf 'Version Mapex vérifiée %s\n' "$RELEASE"
