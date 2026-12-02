#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
BASE=49e031b922a97d12965db4369fcde6b84661fe20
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
from django.core.paginator import Paginator
from django.template.loader import render_to_string
from django.urls import reverse

from business.models import BusinessProfile

profile = BusinessProfile.objects.get(public_slug="oasis-lounge-bafoussam-bafoussam")
context = {
    "page": Paginator([profile], 18).page(1), "LANGUAGE_CODE": "fr",
    "workspace_active": "prestataire",
}
page = render_to_string("business/provider_profiles.html", context)
assert 'id="provider-profiles-title">Mes fiches' in page
assert f"espace=prestataire&amp;business={profile.pk}" in page
assert reverse("business:catalog_manage", args=[profile.pk]) in page
nav = render_to_string("business/provider_nav.html", {"business": profile, "LANGUAGE_CODE": "fr"})
assert "espace=prestataire&amp;vue=fiches" in nav
print("Liste Mes fiches et liens de gestion vérifiés.")
PYTHON

systemctl restart "$SERVICE"
CURL=(-fsS --compressed --max-time 15 --retry 6 --retry-delay 2 --retry-connrefused)
login_status=$(curl "${CURL[@]}" --output /dev/null --write-out '%{http_code}' \
    "https://e-shelle.com/dashboard/?espace=prestataire&vue=fiches&release=$RELEASE")
[[ $login_status == 302 ]]
profile=$(curl "${CURL[@]}" "https://e-shelle.com/b/oasis-lounge-bafoussam-bafoussam/?release=$RELEASE")
grep -F 'Oasis Lounge Bafoussam' <<< "$profile" >/dev/null
if grep -F 'vue=fiches' <<< "$profile" >/dev/null; then
    echo 'Le lien privé Mes fiches apparaît sur la version publique.' >&2
    false
fi
systemctl is-active --quiet "$SERVICE"
trap - ERR
printf 'Mes fiches vérifié en production : %s\n' "$RELEASE"
