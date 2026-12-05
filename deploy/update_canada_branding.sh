#!/usr/bin/env bash
set -Eeuo pipefail
umask 022

release=${1:?Précisez le SHA complet de la version.}
[[ $EUID == 0 && $release =~ ^[0-9a-f]{40}$ ]]
service=eshelle.service
branch=deploy/restaurants-statiques-admin

exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9 || { echo 'Un déploiement est déjà en cours.' >&2; exit 1; }
app_dir=$(systemctl show "$service" -p WorkingDirectory --value)
app_user=$(systemctl show "$service" -p User --value)
[[ $app_dir == /* && -n $app_user && -x $app_dir/.venv/bin/python && -d $app_dir/.git ]]
cd "$app_dir"
git_user=$(stat -c %U .git)
repo() { sudo -H -u "$git_user" git "$@"; }
app() { sudo -H -u "$app_user" "$@"; }
manage() { app .venv/bin/python manage.py "$@"; }

[[ -z $(repo status --porcelain --untracked-files=no) ]] || {
    echo 'Le VPS contient des fichiers suivis modifiés.' >&2
    exit 1
}
repo fetch origin "refs/heads/$branch"
repo merge-base --is-ancestor "$release" FETCH_HEAD
previous=$(repo rev-parse HEAD)
repo merge-base --is-ancestor "$previous" "$release"
systemctl is-active --quiet "$service"

mkdir -p /home/eshelle/backups/canada
backup=$(mktemp -d /home/eshelle/backups/canada/release.XXXXXXXX)
chown "$app_user" "$backup"
printf '%s\n' "$previous" >"$backup/release-commit.txt"
app .venv/bin/python deploy/backup_studio_database.py "$backup"

repo switch --detach "$release"
if ! manage check; then
    repo switch --detach "$previous"
    exit 1
fi
trap 'printf "Déploiement interrompu. Sauvegarde vérifiée dans %s\n" "$backup" >&2' ERR

manage migrate --noinput
manage migrate --check
manage import_immigration97_french --rebrand-audio
manage collectstatic --noinput
for asset in css/admin-guide.css css/eshelle.css css/es-home.css css/es-provider-directory.css css/canada-navigation.css css/eshelle-canada.css js/eshelle-canada-drafts.js js/business-location.js js/business-profile-translation.js img/logo.png; do
    if ! cmp -s -- "static/$asset" "staticfiles/$asset"; then
        install -D -m 0644 -o "$app_user" -- "static/$asset" "staticfiles/$asset"
    fi
done
for old_logo in staticfiles/img/immigration97-logo.png staticfiles/img/immigration97-logo.*.png; do
    if [[ -f $old_logo ]]; then
        mv -- "$old_logo" "$backup/"
    fi
done
systemctl restart "$service"
curl --fail --silent --show-error --retry 8 --retry-delay 2 --retry-max-time 65 \
    --retry-all-errors --max-time 15 --output /dev/null "https://e-shelle.com/canada/?release=$release"
app .venv/bin/python deploy/check_canada_branding.py "$release"
systemctl is-active --quiet "$service"
trap - ERR
printf 'Version déployée : %s\nSauvegarde : %s\n' "$release" "$backup"
