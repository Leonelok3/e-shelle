#!/usr/bin/env bash
set -Eeuo pipefail

[[ $EUID == 0 && ${1:-} =~ ^[0-9a-f]{40}$ ]]
release=$1
service=eshelle.service
asset=whatsapp_agent/meta_selector.js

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

backup=$(mktemp -d /var/backups/eshelle-whatsapp-campaign-flow.XXXXXX)
if [[ -f staticfiles/$asset ]]; then
    cp -p -- "staticfiles/$asset" "$backup/meta_selector.js"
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
        if [[ -f $backup/meta_selector.js ]]; then
            cp -p -- "$backup/meta_selector.js" "staticfiles/$asset"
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
manage shell --verbosity 0 <<'PY'
import json
from types import SimpleNamespace

from django.template.loader import get_template
from django.test import RequestFactory
from django.urls import reverse
from whatsapp_agent.models import ContactWhatsApp
from whatsapp_agent.views import api_official_campaign_contacts

request = RequestFactory().get(reverse("whatsapp_agent:wa_api_official_campaign_contacts"))
request.user = SimpleNamespace(is_active=True, is_staff=True)
response = api_official_campaign_contacts(request)
data = json.loads(response.content)
eligible = ContactWhatsApp.objects.filter(consent_marketing=True, desinscrit=False)
if response.status_code != 200 or data["total"] != eligible.count():
    raise SystemExit("Le compteur des destinataires autorisés ne correspond pas à la base.")
for path in (
    "whatsapp_agent/creer_campagne.html", "whatsapp_agent/_official_campaign_audience.html",
    "whatsapp_agent/_official_campaign_audience_script.html",
    "whatsapp_commerce/business_campaigns.html",
):
    get_template(path)
print("Sélection des destinataires consentants vérifiée.")
PY

mkdir -p staticfiles/whatsapp_agent
chmod o+rx staticfiles/whatsapp_agent
tmp=$(mktemp staticfiles/whatsapp_agent/.meta-selector.XXXXXX)
install -m 0644 "whatsapp_agent/static/$asset" "$tmp"
mv -fT -- "$tmp" "staticfiles/$asset"
tmp=
published=true
systemctl restart "$service"
systemctl is-active --quiet "$service"

curl -q --fail --silent --show-error --compressed --retry 3 --retry-all-errors --max-time 12 \
    "https://e-shelle.com/static/$asset?release=$release" | cmp -s "whatsapp_agent/static/$asset" -
curl -q --fail --silent --show-error --retry 3 --retry-all-errors --max-time 12 \
    "https://e-shelle.com/health/whatsapp?release=$release" >/dev/null

trap - ERR
printf 'Version déployée : %s. Sélecteur Meta disponible.\n' "$(repo rev-parse --short HEAD)"
