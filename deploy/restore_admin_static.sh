#!/usr/bin/env bash
set -euo pipefail

APP=$(systemctl show eshelle.service --property=WorkingDirectory --value)
APP_USER=$(systemctl show eshelle.service --property=User --value)
: "${APP:?Répertoire du service introuvable}"
: "${APP_USER:?Utilisateur du service introuvable}"

cd "$APP"
SOURCE=$(sudo -u "$APP_USER" "$APP/.venv/bin/python" -c \
    'from pathlib import Path; import django; print(Path(django.__file__).parent / "contrib/admin/static/admin")')
TARGET="$APP/staticfiles/admin"
[[ -s "$SOURCE/css/base.css" && -s "$SOURCE/js/theme.js" && -d "$APP/staticfiles" ]]

install -d -m 0755 -o "$APP_USER" -- "$TARGET"
cd "$SOURCE"
find css img js -type d -print0 | while IFS= read -r -d '' directory; do
    install -d -m 0755 -o "$APP_USER" -- "$TARGET/$directory"
done
find css img js -type f -print0 | while IFS= read -r -d '' asset; do
    install -m 0644 -o "$APP_USER" -- "$asset" "$TARGET/$asset"
done

ORIGIN=${1:-https://e-shelle.com}
for asset in css/base.css css/changelists.css css/login.css js/nav_sidebar.js js/theme.js img/icon-yes.svg; do
    curl -fsS --compressed --max-time 15 "${ORIGIN%/}/static/admin/$asset?admin-repair=$(date +%s)" \
        | cmp -s -- "$SOURCE/$asset" - || {
            printf 'Fichier absent ou différent sur le site : %s\n' "$asset" >&2
            exit 1
        }
done
echo "Fichiers statiques de l’administration vérifiés."
