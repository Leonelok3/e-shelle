#!/usr/bin/env bash
set -Eeuo pipefail
umask 022

release=${1:?Précisez le SHA complet de la version.}
branch=feature/homepage-redesign
service=eshelle.service
[[ $EUID == 0 && $release =~ ^[0-9a-f]{40}$ ]]

exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9 || { echo 'Un déploiement E-Shelle est déjà en cours.' >&2; exit 1; }

app_dir=$(systemctl show "$service" -p WorkingDirectory --value)
app_user=$(systemctl show "$service" -p User --value)
[[ $app_dir == /* && -n $app_user && -x $app_dir/.venv/bin/python && -d $app_dir/.git ]]
cd "$app_dir"
git_user=$(stat -c %U .git)
repo() { sudo -n -H -u "$git_user" git "$@"; }
app() { sudo -n -H -u "$app_user" "$@"; }
manage() { app .venv/bin/python manage.py "$@"; }

[[ -z $(repo status --porcelain --untracked-files=no) ]] || {
    echo 'Fichiers suivis modifiés sur le serveur. Déploiement arrêté.' >&2
    repo status --short --untracked-files=no >&2
    exit 1
}
repo fetch origin "refs/heads/$branch"
repo merge-base --is-ancestor "$release" FETCH_HEAD
previous=$(repo rev-parse HEAD)
if ! repo merge-base --is-ancestor "$previous" "$release"; then
    local_commits=$(repo cherry "$release" "$previous")
    if [[ $local_commits == +* || $local_commits == *$'\n+'* ]]; then
        printf 'La production contient des commits absents de la version cible. Version serveur : %s\n%s\n' "$previous" "$local_commits" >&2
        exit 1
    fi
fi

systemctl is-active --quiet "$service"
units=("$service")
for unit in eshelle-celery.service eshelle-celerybeat.service; do
    if systemctl is-active --quiet "$unit"; then
        [[ $(systemctl show "$unit" -p WorkingDirectory --value) == "$app_dir" ]]
        units+=("$unit")
    fi
done

assets=()
while IFS= read -r -d '' asset; do
    assets+=("${asset#static/}")
done < <(repo diff --name-only --diff-filter=AMT -z "$previous" "$release" -- static)
for asset in css/es-home.css css/es-home-redesign.css css/german-exam-catalogue.css css/germany-travel-project.css css/message-campaigns.css; do
    if [[ " ${assets[*]} " != *" $asset "* ]]; then
        assets+=("$asset")
    fi
done

backup=$(mktemp -d /var/backups/eshelle-home-learning-njangi.XXXXXX)
chmod 0711 "$backup"
install -d -m 0700 -o "$app_user" "$backup/database"
printf '%s\n' "$previous" >"$backup/previous-commit.txt"
for asset in "${assets[@]}"; do
    if [[ -f staticfiles/$asset ]]; then
        install -D -m 0600 -- "staticfiles/$asset" "$backup/static/$asset"
    fi
done

published=()
temporary_asset=""
rollback() {
    local status=$? asset recovery_failed=0
    trap - ERR
    set +e
    if [[ -n $temporary_asset ]]; then rm -f -- "$temporary_asset"; fi
    for asset in "${published[@]}"; do
        if [[ -f $backup/static/$asset ]]; then
            install -D -m 0644 -- "$backup/static/$asset" "staticfiles/$asset" || recovery_failed=1
        else
            rm -f -- "staticfiles/$asset" || recovery_failed=1
        fi
    done
    repo switch --detach "$previous" || recovery_failed=1
    systemctl restart "${units[@]}" || recovery_failed=1
    printf 'Déploiement interrompu. Code précédent : %s. Sauvegarde : %s\n' "$previous" "$backup" >&2
    if [[ $recovery_failed == 1 ]]; then echo 'Vérifier le redémarrage et les fichiers statiques.' >&2; fi
    exit "$status"
}

trap rollback ERR
systemctl stop "${units[@]}"
app .venv/bin/python deploy/backup_studio_database.py "$backup/database"
repo switch --detach "$release"
manage check
manage migrate accounts 0020_deutschspace_eur_price --noinput
manage migrate GermanPrepApp 0014_additional_exam_catalogue --noinput
manage migrate germany_opportunities 0007_germany_application --noinput

for asset in "${assets[@]}"; do
    [[ -f static/$asset ]]
    target=staticfiles/$asset
    mkdir -p -- "$(dirname "$target")"
    temporary_asset=$(mktemp "$target.XXXXXX")
    install -m 0644 -- "static/$asset" "$temporary_asset"
    mv -fT -- "$temporary_asset" "$target"
    published+=("$asset")
    temporary_asset=""
done

systemctl start "${units[@]}"
for unit in "${units[@]}"; do systemctl is-active --quiet "$unit"; done

origin=https://e-shelle.com
curl_args=(-fsS --compressed --max-time 15 --retry 6 --retry-delay 2 --retry-connrefused)
check_page() {
    local path=$1 expected=$2 content
    content=$(curl "${curl_args[@]}" -H 'Accept-Language: fr' "$origin$path?release=$release")
    grep -F -- "$expected" <<< "$content" >/dev/null
}
check_page / 'data-cta="journey-6"'
check_page /allemagne/mon-projet/ 'Mon projet Allemagne'
check_page /allemagne/opportunites/premium/ '9 €'
check_page /canada/pass/ '$ CA'
check_page /njangi/premium/ '7 €'
check_page /campagnes-whatsapp-sms/ 'message-campaigns.css'
check_page /immobilier/agences/ 'es-estate-sales.css'
for asset in "${assets[@]}"; do
    curl "${curl_args[@]}" "$origin/static/$asset?release=$release" | cmp -s -- "static/$asset" -
done

trap - ERR
printf 'Production vérifiée : %s\nSauvegarde : %s\n' "$release" "$backup"
