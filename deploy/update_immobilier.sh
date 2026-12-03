#!/usr/bin/env bash
set -Eeuo pipefail
umask 022

release=${1:?Précisez le SHA complet de la version.}
service=eshelle.service
branch=deploy/restaurants-statiques-admin
origin=https://e-shelle.com
[[ $EUID == 0 && $release =~ ^[0-9a-f]{40}$ ]]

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
    echo 'Le VPS contient des fichiers suivis modifiés.' >&2
    exit 1
}
repo fetch origin "refs/heads/$branch"
repo merge-base --is-ancestor "$release" FETCH_HEAD
previous=$(repo rev-parse HEAD)
repo merge-base --is-ancestor "$previous" "$release"

assets=(immobilier_cameroun/css/immobilier.css immobilier_cameroun/js/immobilier.js)
publish_assets() {
    local asset source target
    for asset in "${assets[@]}"; do
        source="immobilier_cameroun/static/$asset"
        target="staticfiles/$asset"
        [[ -s $source ]] || return 1
        if ! cmp -s -- "$source" "$target" || [[ $(stat -c %a "$target") != 644 ]]; then
            install -D -m 0644 -o "$app_user" -- "$source" "$target" || return 1
        fi
    done
}

scratch=$(mktemp -d)
trap 'rm -f -- "$scratch/page.html" "$scratch/asset"; rmdir -- "$scratch"' EXIT
rollback() {
    local status=$?
    trap - ERR
    if [[ $(repo rev-parse HEAD) != "$previous" ]] && repo switch --detach "$previous"; then
        manage collectstatic --noinput || echo 'Collecte des statiques incomplète au retour arrière.' >&2
        publish_assets || echo 'Restauration des statiques Immobilier incomplète.' >&2
        if systemctl restart "$service"; then
            printf 'Version précédente rétablie : %s\n' "$previous" >&2
        fi
    fi
    exit "$status"
}
trap rollback ERR

if [[ $previous != "$release" ]]; then
    repo switch --detach "$release"
fi
manage check
manage migrate --check || {
    echo 'Des migrations sont en attente. Appliquez d’abord la version qui les introduit.' >&2
    false
}
manage collectstatic --noinput
publish_assets
app .venv/bin/python scripts/check_staticfiles.py
systemctl restart "$service"

curl_args=(--fail --silent --show-error --compressed --max-time 15
    --retry 8 --retry-delay 2 --retry-max-time 65 --retry-all-errors)
curl "${curl_args[@]}" "$origin/immobilier/?release=$release" -o "$scratch/page.html"
grep -Fq 'class="immo-results-layout"' "$scratch/page.html"
for asset in "${assets[@]}"; do
    curl "${curl_args[@]}" "$origin/static/$asset?release=$release" -o "$scratch/asset"
    cmp -- "immobilier_cameroun/static/$asset" "$scratch/asset"
    printf 'Fichier public vérifié : %s\n' "$asset"
done
login_status=$(curl "${curl_args[@]}" -o /dev/null -w '%{http_code}' \
    "$origin/immobilier/mon-compte/publier/?release=$release")
[[ $login_status == 302 ]] || { printf 'HTTP %s inattendu sur la page privée de publication.\n' "$login_status" >&2; false; }
curl "${curl_args[@]}" -H 'Accept-Language: fr' \
    "$origin/pressing/prestataires/?release=$release" -o "$scratch/page.html"
grep -Fq 'Annuaire des prestataires · Pressing' "$scratch/page.html"
curl "${curl_args[@]}" "$origin/resto/restaurants/?release=$release" -o /dev/null
curl "${curl_args[@]}" "$origin/restaurants/?release=$release" -o /dev/null
printf 'Annuaires par métier vérifiés.\n'
systemctl is-active --quiet "$service"
trap - ERR
printf 'Version Immobilier déployée : %s\n' "$release"
