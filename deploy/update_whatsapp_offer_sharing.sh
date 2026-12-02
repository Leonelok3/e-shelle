#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=${1:?Commit requis}
BASE=abb40c6a54b58a5a0d633003496e650530d1cbd5
SERVICE=eshelle.service
[[ $EUID == 0 && $RELEASE =~ ^[0-9a-f]{40}$ ]]
exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9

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
from urllib.parse import quote

from django.db.models import F
from django.template.loader import render_to_string
from django.test import RequestFactory
from django.utils.translation import override

from business.models import BusinessProfile
from whatsapp_commerce.offer_views import _report_rows

business = BusinessProfile.publicly_visible().get(public_slug="oasis-lounge-bafoussam-bafoussam")
request = RequestFactory().get("/", secure=True, HTTP_HOST="e-shelle.com")
with override("fr"):
    offers = business.catalog_items.filter(pk=11, is_active=True).annotate(shareable=F("is_active"))
    page = _report_rows(request, business, offers)
    offer = page[0]
    message = offer.share_message
    html = render_to_string("whatsapp_commerce/offer_report_rows.html", {"page": page})
    assert message.startswith(offer.display_title + "\n") and message.endswith(offer.share_url)
    assert f'https://wa.me/?text={quote(message, safe="")}' in html
    assert f'id="offer-message-{offer.pk}"' in html
    print("Message produit et lien WhatsApp vérifiés.")
PYTHON

systemctl restart "$SERVICE"
CURL=(-fsS --compressed --max-time 15 --retry 6 --retry-delay 3 --retry-connrefused)
html=$(curl "${CURL[@]}" "https://e-shelle.com/whatsapp-commerce/offres/oasis-lounge-bafoussam-bafoussam/11/?release=$RELEASE")
grep -F 'id="offer-title"' <<< "$html" >/dev/null
systemctl is-active --quiet "$SERVICE"
trap - ERR
printf 'Partage WhatsApp vérifié en production : %s\n' "$RELEASE"
