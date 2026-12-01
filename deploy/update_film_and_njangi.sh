#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
BASE=ddec0511c380e1a1dcd72174d4387218e2b4591e
WEB=eshelle.service
WORKER=eshelle-film-worker.service
SERVICES=("$WEB" eshelle-celery.service eshelle-celerybeat.service)
UNIT=/etc/systemd/system/$WORKER
ASSET=njangi/css/assistants.css
[[ $EUID == 0 && $RELEASE =~ ^[0-9a-f]{40}$ ]]
exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9
systemctl daemon-reload

APP=$(systemctl show "$WEB" -p WorkingDirectory --value)
APP_USER=$(systemctl show "$WEB" -p User --value)
# Le worker fourni utilise le même répertoire et le même compte que Gunicorn.
[[ $APP == /home/eshelle/app && $APP_USER == eshelle && -x $APP/.venv/bin/celery ]]
GIT_USER=$(stat -c %U "$APP/.git")
repo() { sudo -n -H -u "$GIT_USER" git -C "$APP" "$@"; }
app() { sudo -n -H -u "$APP_USER" "$@"; }
manage() { app .venv/bin/python manage.py "$@"; }
cd "$APP"

PREVIOUS=$(repo rev-parse HEAD)
if ! repo merge-base --is-ancestor "$BASE" "$RELEASE" ||
        [[ $BASE == "$RELEASE" || ( $PREVIOUS != "$BASE" && $PREVIOUS != "$RELEASE" ) ]]; then
    printf 'Version serveur inattendue %s\n' "$PREVIOUS" >&2
    exit 1
fi
[[ -z $(repo status --porcelain --untracked-files=no) ]]
if ! app sh -c 'command -v ffmpeg >/dev/null && command -v ffprobe >/dev/null'; then
    echo 'Installez ffmpeg avant le déploiement (sudo apt-get update && sudo apt-get install -y ffmpeg).' >&2
    exit 1
fi
for service in "${SERVICES[@]}"; do systemctl is-active --quiet "$service"; done
if [[ $PREVIOUS == "$BASE" ]]; then
    manage migrate --check
    [[ ! -e $UNIT && ! -L $UNIT ]]
fi

BACKUP=$(mktemp -d /var/backups/eshelle-film-njangi.XXXXXX)
chown "$APP_USER" "$BACKUP"
app .venv/bin/python deploy/backup_studio_database.py "$BACKUP"
if [[ -f staticfiles/$ASSET ]]; then cp -p "staticfiles/$ASSET" "$BACKUP/assistants.css"; fi

rollback() {
    local status=$? failed=0
    trap - ERR
    set +e
    systemctl stop "${SERVICES[2]}" "${SERVICES[0]}" "${SERVICES[1]}" || failed=1
    if [[ $PREVIOUS == "$BASE" && -f $UNIT ]]; then
        systemctl disable --now "$WORKER" || failed=1
        rm -f -- "$UNIT" || failed=1
        systemctl daemon-reload || failed=1
    fi
    if [[ -f $BACKUP/assistants.css ]]; then
        install -D -m 0644 "$BACKUP/assistants.css" "staticfiles/$ASSET" || failed=1
    else
        rm -f -- "staticfiles/$ASSET" || failed=1
    fi
    if repo switch --detach "$PREVIOUS"; then
        systemctl start "${SERVICES[@]}" || failed=1
    else
        failed=1
    fi
    printf 'Échec de la publication. Version précédente %s. Sauvegarde %s. Restauration incomplète %s.\n' "$PREVIOUS" "$BACKUP" "$failed" >&2
    exit "$status"
}
trap rollback ERR
systemctl stop "${SERVICES[2]}" "${SERVICES[0]}" "${SERVICES[1]}"
repo switch --detach "$RELEASE"
manage check
manage migrate --noinput
manage migrate --check
install -D -m 0644 "njangi/static/$ASSET" "staticfiles/$ASSET"
if [[ ! -e $UNIT ]]; then
    install -m 0644 "deploy/$WORKER" "$UNIT"
else
    cmp -s "deploy/$WORKER" "$UNIT"
fi
systemctl daemon-reload
systemctl enable --now "$WORKER"
systemctl start "${SERVICES[@]}"

CURL=(-fsS --compressed --max-time 15 --retry 6 --retry-delay 3 --retry-connrefused)
for page in video-publicitaire/ njangi/; do
    curl "${CURL[@]}" -o /dev/null "https://e-shelle.com/$page?release=$RELEASE"
done
for page in pub/films/ njangi/mon-espace/releves/; do
    redirect=$(curl "${CURL[@]}" -o /dev/null -w '%{http_code}|%{redirect_url}' "https://e-shelle.com/$page")
    [[ $redirect == '302|'*'next='*"$page"* ]]
done
curl "${CURL[@]}" "https://e-shelle.com/static/$ASSET?release=$RELEASE" | cmp -s "njangi/static/$ASSET" -
manage shell -c '
import time

from django.conf import settings
from edu_cm.celery import app

for attempt in range(5):
    workers = app.control.inspect(timeout=3).active_queues() or {}
    if any(name.startswith("adgen-film@") and any(queue["name"] == settings.ADGEN_FILM_QUEUE for queue in queues)
           for name, queues in workers.items()):
        break
    time.sleep(2)
else:
    raise SystemExit("Le worker du Studio Film ne consomme pas la file configurée.")
'
for service in "${SERVICES[@]}" "$WORKER"; do systemctl is-active --quiet "$service"; done
trap - ERR
printf 'Studio Film et Njangi vérifiés %s\nSauvegarde %s\n' "$RELEASE" "$BACKUP"
