#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
BASE=15afa35dac46ed11859232add68ad9dd0283d79a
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

PREVIOUS=$(repo rev-parse HEAD)
if [[ $(repo rev-parse "$RELEASE^") != "$BASE" || ( $PREVIOUS != "$BASE" && $PREVIOUS != "$RELEASE" ) ]]; then
    printf 'Version serveur %s. Base attendue %s.\n' "$PREVIOUS" "$BASE" >&2
    exit 1
fi
if [[ -n $(repo status --porcelain --untracked-files=no) ]]; then
    echo 'Modifications suivies sur le serveur.' >&2
    exit 1
fi

rollback() {
    local status=$?
    trap - ERR
    if [[ $PREVIOUS != "$RELEASE" ]]; then
        if repo switch --detach "$PREVIOUS" && systemctl restart "$SERVICE"; then
            printf 'Version précédente rétablie : %s\n' "$PREVIOUS" >&2
        else
            echo 'Retour à la version précédente incomplet, vérifiez le service.' >&2
        fi
    fi
    exit "$status"
}

cd "$APP"
trap rollback ERR
if [[ $PREVIOUS != "$RELEASE" ]]; then
    repo switch --detach "$RELEASE"
fi
app .venv/bin/python manage.py check
app .venv/bin/python manage.py migrate --check
app .venv/bin/python manage.py shell --no-imports <<'PYTHON'
from types import SimpleNamespace

from django.template.loader import get_template, render_to_string
from django.urls import reverse

for template in (
    "business/dashboard.html",
    "business/catalog_manage.html",
    "business/business_edit.html",
    "whatsapp_commerce/offer_report.html",
):
    get_template(template)

nav = render_to_string("business/provider_nav.html", {
    "business": SimpleNamespace(pk=55), "provider_tab": "catalogue", "LANGUAGE_CODE": "fr",
})
assert "?espace=prestataire&amp;business=55" in nav
assert reverse("whatsapp_commerce:offer_report", args=[55]) in nav
assert 'aria-current="page"' in nav
print("Navigation du parcours prestataire vérifiée.")
PYTHON

systemctl restart "$SERVICE"
CURL=(-fsS --compressed --max-time 15 --retry 6 --retry-delay 2 --retry-connrefused -H 'Accept-Language: fr')
slug=oasis-lounge-bafoussam-bafoussam
profile=$(curl "${CURL[@]}" "https://e-shelle.com/b/$slug/?release=$RELEASE")
catalogue=$(curl "${CURL[@]}" "https://e-shelle.com/b/$slug/catalogue/?release=$RELEASE")
offer=$(curl "${CURL[@]}" "https://e-shelle.com/whatsapp-commerce/offres/$slug/11/?release=$RELEASE")
grep -F "href=\"/b/$slug/catalogue/\"" <<< "$profile" >/dev/null
grep -F 'class="es-public-offer-card"' <<< "$catalogue" >/dev/null
grep -F "href=\"/whatsapp-commerce/offres/$slug/11/\"" <<< "$catalogue" >/dev/null
grep -F 'es-offer-layout' <<< "$offer" >/dev/null
grep -F 'id="offer-title"' <<< "$offer" >/dev/null
systemctl is-active --quiet "$SERVICE"
trap - ERR
printf 'Parcours prestataire et catalogue Oasis Lounge vérifiés en production : %s\n' "$RELEASE"
