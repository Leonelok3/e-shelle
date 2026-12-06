#!/usr/bin/env bash
set -Eeuo pipefail
umask 022

release=${1:?Précisez le SHA complet de la version.}
[[ $EUID == 0 && $release =~ ^[0-9a-f]{40}$ ]]
branch=deploy/restaurants-statiques-admin
service=eshelle.service
voice=eshelle-whatsapp-voice.service
units=("$service" eshelle-celery.service eshelle-celerybeat.service)

exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9 || { echo 'Un déploiement E-Shelle est déjà en cours.' >&2; exit 1; }
app_dir=$(systemctl show "$service" -p WorkingDirectory --value)
app_user=$(systemctl show "$service" -p User --value)
[[ $app_dir == /* && -n $app_user && -x $app_dir/.venv/bin/python && -d $app_dir/.git ]]
cd "$app_dir"
git_user=$(stat -c %U .git)
repo() { sudo -H -u "$git_user" git "$@"; }
app() { sudo -H -u "$app_user" "$@"; }
manage() { app .venv/bin/python manage.py "$@"; }

[[ -z $(repo status --porcelain --untracked-files=no) ]] || {
    echo 'Des fichiers suivis ont été modifiés sur le serveur.' >&2
    exit 1
}
repo fetch origin "refs/heads/$branch"
if ! repo cat-file -e "$release^{commit}" 2>/dev/null || ! repo merge-base --is-ancestor "$release" FETCH_HEAD; then
    echo "Version introuvable sur origin/$branch. Poussez le commit avant de relancer." >&2
    exit 1
fi
previous=$(repo rev-parse HEAD)
repo merge-base --is-ancestor "$previous" "$release" || {
    echo 'La version demandée ne descend pas de la version déployée.' >&2
    exit 1
}
systemctl is-active --quiet "$service"
for unit in "${units[@]}"; do
    [[ $(systemctl show "$unit" -p LoadState --value) == loaded ]]
    [[ $(systemctl show "$unit" -p WorkingDirectory --value) == "$app_dir" ]]
done
for unit in simplo.service tchaslucpay.service; do
    if systemctl is-active --quiet "$unit" && [[ $(systemctl show "$unit" -p WorkingDirectory --value) == "$app_dir" ]]; then
        units+=("$unit")
    fi
done

mkdir -p /home/eshelle/backups/releases
backup=$(mktemp -d /home/eshelle/backups/releases/release.XXXXXXXX)
chown "$app_user" "$backup"
printf '%s\n' "$previous" > "$backup/release-commit.txt"
app .venv/bin/python deploy/backup_studio_database.py "$backup"

repo switch --detach "$release"
if ! app .venv/bin/python -m pip install --disable-pip-version-check -r requirements-voice.txt ||
   ! manage check || ! manage run_whatsapp_voice --check; then
    repo switch --detach "$previous"
    echo 'Préparation interrompue avant les migrations.' >&2
    exit 1
fi

page=$(mktemp)
trap 'rm -f -- "$page"' EXIT
trap 'printf "Déploiement interrompu. Sauvegarde vérifiée dans %s\n" "$backup" >&2' ERR
manage migrate --noinput
manage migrate --check
manage collectstatic --noinput
for asset in css/es-home.css css/es-whatsapp-activation.css css/es-provider-directory.css css/es-morning-news.css js/business-location.js js/es-voice-demo.js; do
    if ! cmp -s -- "static/$asset" "staticfiles/$asset"; then
        install -D -m 0644 -o "$app_user" -- "static/$asset" "staticfiles/$asset"
    fi
done

install -m 0644 deploy/eshelle-whatsapp-voice.service "/etc/systemd/system/$voice"
systemctl daemon-reload
systemctl restart "${units[@]}"
systemctl enable "$voice"
systemctl restart "$voice"

fetch_public() {
    curl --fail --silent --show-error --compressed --retry 5 --retry-delay 2 --retry-all-errors \
        --max-time 15 --output "$page" "https://e-shelle.com/$1?release=$release"
}
fetch_public 'agents-ia/'
grep -Fq 'id="appels-whatsapp"' "$page"
fetch_public 'business/recherche-assistee/'
grep -Fq 'id="discovery-filters"' "$page"
for asset in js/es-voice-demo.js js/business-location.js css/es-whatsapp-activation.css; do
    fetch_public "static/$asset"
    cmp -- "static/$asset" "$page"
done
for unit in "${units[@]}" "$voice"; do
    systemctl is-active --quiet "$unit"
done
[[ $(repo rev-parse HEAD) == "$release" ]]
printf 'Version déployée : %s\nSauvegarde : %s\n' "$release" "$backup"
