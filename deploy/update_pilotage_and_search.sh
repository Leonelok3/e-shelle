#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
FILM_BASE=c35beb49082063b02520b8444eb00465697d219a
LINKS_BASE=7e4a2dd2a66be7f2a772d044727ff274ddbd6fa1
WEB=eshelle.service
CELERY=eshelle-celery.service
BEAT=eshelle-celerybeat.service
ORIGIN=https://e-shelle.com
ASSETS=(e_shelle_ai/css/chat.css e_shelle_ai/js/chat.js img/agents-ia-whatsapp-cover.png)

[[ $EUID == 0 && $RELEASE =~ ^[0-9a-f]{40}$ ]]
exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9 || { echo 'Un déploiement E-Shelle est déjà en cours.' >&2; exit 1; }

APP=$(systemctl show "$WEB" -p WorkingDirectory --value)
APP_USER=$(systemctl show "$WEB" -p User --value)
[[ $APP == /* && -n $APP_USER && -x $APP/.venv/bin/python && -d $APP/.git && -d $APP/staticfiles ]]
GIT_USER=$(stat -c %U "$APP/.git")
repo() { sudo -n -H -u "$GIT_USER" git -C "$APP" "$@"; }
manage() { timeout 90s sudo -n -H -u "$APP_USER" .venv/bin/python manage.py "$@"; }

status=$(repo status --porcelain --untracked-files=no)
if [[ -n $status ]]; then
    printf 'Modifications suivies sur le VPS.\n%s\n' "$status" >&2
    exit 1
fi
previous=$(repo rev-parse HEAD)
if [[ $(repo rev-parse "$RELEASE^") != "$LINKS_BASE" ||
      ( $previous != "$FILM_BASE" && $previous != "$LINKS_BASE" && $previous != "$RELEASE" ) ]]; then
    printf 'Version serveur inattendue %s. Bases prises en charge %s et %s.\n' "$previous" "$FILM_BASE" "$LINKS_BASE" >&2
    exit 1
fi
migrations=$(repo diff --name-only "$previous" "$RELEASE" -- ':(glob)**/migrations/*.py')
if [[ -n $migrations ]]; then
    printf 'Un déploiement avec migrations est nécessaire.\n%s\n' "$migrations" >&2
    exit 1
fi
for service in "$WEB" "$CELERY" "$BEAT"; do
    if ! systemctl is-active --quiet "$service" ||
       [[ $(systemctl show "$service" -p WorkingDirectory --value) != "$APP" ]]; then
        printf 'Service indisponible ou répertoire inattendu pour %s.\n' "$service" >&2
        exit 1
    fi
done

cd "$APP"
backup=$(mktemp -d /var/backups/eshelle-pme-search.XXXXXX)
for asset in "${ASSETS[@]}"; do
    mkdir -p "$backup/$(dirname "$asset")" "staticfiles/$(dirname "$asset")"
    if [[ -f staticfiles/$asset ]]; then
        cp -p -- "staticfiles/$asset" "$backup/$asset"
    fi
done

asset_tmp=""
published=()
web_restarted=0
celery_restarted=0
stage="Bascule du dépôt"

publish_asset() {
    local source=$1 target=$2
    asset_tmp=$(mktemp -- "$target.XXXXXX") || return
    install -m 0644 -- "$source" "$asset_tmp" || return
    mv -f -- "$asset_tmp" "$target" || return
    asset_tmp=""
}

rollback() {
    local status=$1 asset failed=0
    if (( BASH_SUBSHELL > 0 )); then return "$status"; fi
    trap - ERR INT TERM
    set +e

    printf 'Déploiement interrompu pendant « %s » (code %s).\n' "$stage" "$status" >&2
    if [[ -n $asset_tmp ]]; then rm -f -- "$asset_tmp"; fi
    for asset in "${published[@]}"; do
        if [[ -f $backup/$asset ]]; then
            publish_asset "$backup/$asset" "staticfiles/$asset" || failed=1
            if [[ -n $asset_tmp ]]; then rm -f -- "$asset_tmp"; fi
        else
            rm -f -- "staticfiles/$asset" || failed=1
        fi
    done
    if repo switch --detach "$previous"; then
        if (( web_restarted )); then systemctl restart "$WEB" || failed=1; fi
        if (( celery_restarted )); then systemctl restart "$CELERY" "$BEAT" || failed=1; fi
    else
        failed=1
    fi
    if (( failed )); then
        printf 'Retour incomplet. Version attendue %s. Sauvegarde %s.\n' "$previous" "$backup" >&2
    else
        printf 'Version précédente rétablie %s. Sauvegarde %s.\n' "$previous" "$backup" >&2
    fi
    exit "$status"
}

trap 'rollback "$?"' ERR
trap 'rollback 130' INT
trap 'rollback 143' TERM
if [[ $previous != "$RELEASE" ]]; then
    repo switch --detach "$RELEASE"
fi

stage="Contrôle Django et inventaire public"
printf '%s\n' "$stage"
manage check
manage sync_search_catalogue

stage="Publication des fichiers statiques"
printf '%s\n' "$stage"
for asset in "${ASSETS[@]}"; do
    published+=("$asset")
    publish_asset "static/$asset" "staticfiles/$asset"
done

stage="Redémarrage du site et contrôle des pages publiques"
printf '%s\n' "$stage"
systemctl daemon-reload
web_restarted=1
systemctl restart "$WEB"
CURL=(-fsS --compressed --max-time 12 --retry 8 --retry-delay 2 --retry-connrefused --retry-max-time 30)
landing=$(curl "${CURL[@]}" -H 'Accept-Language: fr' "$ORIGIN/video-publicitaire/?release=$RELEASE")
for route in /pub/ /pub/films/; do
    grep -Fq "class=\"ev-btn ev-btn-light\" href=\"$route\"" <<< "$landing"
done
directory=$(curl "${CURL[@]}" "$ORIGIN/business/prestataires/?release=$RELEASE")
grep -Fq '<main class="es-provider-directory">' <<< "$directory"
for sitemap in sitemap.xml sitemap-produits.xml; do
    curl "${CURL[@]}" "$ORIGIN/$sitemap?release=$RELEASE" -o "$backup/$sitemap"
done
/usr/bin/python3 - "$backup" <<'CHECK_XML'
import sys
from pathlib import Path
from xml.etree import ElementTree

ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
for filename, element in (("sitemap.xml", "urlset"), ("sitemap-produits.xml", "sitemapindex")):
    root = ElementTree.parse(Path(sys.argv[1]) / filename).getroot()
    if root.tag != ns + element:
        raise SystemExit(f"Format inattendu pour {filename}")
CHECK_XML
for route in /ai/ /business/pilotage/1/; do
    status=$(curl "${CURL[@]}" -o /dev/null -w '%{http_code}|%{redirect_url}' "$ORIGIN$route")
    [[ $status == "302|$ORIGIN/accounts/login/?next=$route" ]]
done
for asset in "${ASSETS[@]}"; do
    curl "${CURL[@]}" "$ORIGIN/static/$asset?release=$RELEASE" | cmp -s "static/$asset" -
done

stage="Redémarrage du worker et du planificateur"
printf '%s\n' "$stage"
celery_restarted=1
systemctl restart "$CELERY"
systemctl restart "$BEAT"
for service in "$WEB" "$CELERY" "$BEAT"; do systemctl is-active --quiet "$service"; done

trap - ERR INT TERM
printf 'E-Shelle en production, version vérifiée %s\n' "$RELEASE"
printf 'Sauvegarde des fichiers statiques %s\n' "$backup"
