#!/usr/bin/env bash
set -Eeuo pipefail

[[ $EUID == 0 && ${1:-} =~ ^[0-9a-f]{40}$ ]]
release=$1
service=eshelle.service
site=https://e-shelle.com
asset=css/whatsapp-opt-in.css

exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9 || { echo "Un déploiement E-Shelle est déjà en cours." >&2; exit 1; }

app=$(systemctl show "$service" -p WorkingDirectory --value)
app_user=$(systemctl show "$service" -p User --value)
[[ $app == /* && -n $app_user && -x $app/.venv/bin/python && -d $app/.git ]]
cd "$app"
git_user=$(stat -c %U .git)
repo() { sudo -n -H -u "$git_user" git -C "$app" "$@"; }
manage() { sudo -n -H -u "$app_user" .venv/bin/python manage.py "$@"; }

repo merge-base --is-ancestor "$release" FETCH_HEAD
previous=$(repo rev-parse HEAD)
if [[ -n $(repo status --porcelain --untracked-files=no) ]]; then
    repo status --short --untracked-files=no
    exit 1
fi
mapfile -d '' -t changed < <(repo diff-tree --no-commit-id --name-only -r -z "$release")
[[ ${#changed[@]} -gt 0 ]]
systemctl is-active --quiet "$service"

backup=$(mktemp -d /var/backups/eshelle-whatsapp-opt-in.XXXXXX)
if [[ -f staticfiles/$asset ]]; then
    cp -p -- "staticfiles/$asset" "$backup/whatsapp-opt-in.css"
fi
tmp=
published=false
rollback() {
    local status=$?
    trap - ERR
    set +e
    repo cherry-pick --abort 2>/dev/null
    if [[ -n $tmp ]]; then rm -f -- "$tmp"; fi
    if $published; then
        if [[ -f $backup/whatsapp-opt-in.css ]]; then
            cp -p -- "$backup/whatsapp-opt-in.css" "staticfiles/$asset"
        else
            rm -f -- "staticfiles/$asset"
        fi
    fi
    if repo switch --detach "$previous"; then
        systemctl restart "$service"
    fi
    printf 'Déploiement interrompu. Sauvegarde : %s\n' "$backup" >&2
    exit "$status"
}
trap rollback ERR

if ! repo diff --quiet "$previous" "$release" -- "${changed[@]}"; then
    repo switch --detach "$previous"
    repo -c user.name="E-Shelle Deploy" -c user.email="eshelle-deploy@users.noreply.github.com" cherry-pick -x "$release"
fi
manage check
manage check_whatsapp_delivery --require-official-number

mkdir -p staticfiles/css
tmp=$(mktemp staticfiles/css/.whatsapp-opt-in.XXXXXX)
install -m 0644 "static/$asset" "$tmp"
mv -fT -- "$tmp" "staticfiles/$asset"
tmp=
published=true
systemctl restart "$service"
systemctl is-active --quiet "$service"

curl -q --fail --silent --show-error --compressed --retry 3 --retry-all-errors --max-time 15 \
    "$site/static/$asset?release=$release" | cmp -s "static/$asset" -

sudo -n -H -u "$app_user" .venv/bin/python - "$site" "$release" <<'PY'
import re
import sys
from html import unescape
from urllib.parse import parse_qs, urlsplit

import requests

site, release = sys.argv[1:]
pages = {
    "/": "accueil", "/formations/": "formations", "/boutique/": "boutique",
    "/campagnes-whatsapp-sms/": "campagnes", "/tarifs/": "tarifs",
    "/restaurant/": "restaurant", "/boutique-en-ligne/": "boutique-en-ligne",
    "/immobilier/agences/": "immobilier", "/agents-ia/": "agents-ia",
}
with requests.Session() as browser:
    browser.headers.update({"Accept-Language": "fr"})
    for path, source in pages.items():
        page = browser.get(site + path, params={"release": release}, timeout=15)
        page.raise_for_status()
        if f'data-whatsapp-opt-in="{source}"' not in page.text:
            raise SystemExit(f"Appel à l’action absent sur {path}")

    url = site + "/whatsapp/inscription/"
    form = browser.get(url, params={"source": "immobilier", "release": release}, timeout=15)
    form.raise_for_status()
    token = re.search(r'name="csrfmiddlewaretoken" value="([A-Za-z0-9]+)"', form.text)
    if not token:
        raise SystemExit("Jeton du formulaire introuvable.")
    preview = browser.post(url, headers={"Referer": form.url}, data={
        "csrfmiddlewaretoken": token[1], "source": "immobilier",
        "phone": "+12025550100", "consent": "on",
    }, timeout=15)
    preview.raise_for_status()
    link = re.search(r'href="(https://wa\.me/237687156257\?text=[^"]+)"', preview.text)
    if not link:
        raise SystemExit("Lien de confirmation du numéro officiel introuvable.")
    message = parse_qs(urlsplit(unescape(link[1])).query)["text"][0]
    if not re.search(r"\nCode E-Shelle : [A-Za-z0-9_-]{24}\Z", message):
        raise SystemExit("Le message de consentement ne contient pas le code court attendu.")
    print("Neuf appels à l’action et message de consentement court vérifiés en production.")
PY

trap - ERR
printf 'Version déployée : %s\n' "$(repo rev-parse --short HEAD)"
