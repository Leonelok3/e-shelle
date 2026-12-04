#!/usr/bin/env bash
set -euo pipefail

service=eshelle.service
app_dir=$(systemctl show "$service" -p WorkingDirectory --value)
app_user=$(systemctl show "$service" -p User --value)
: "${app_dir:?Répertoire du service introuvable}"
: "${app_user:?Utilisateur du service introuvable}"
cd "$app_dir"

assets=(
    css/preparation_tests.css
    css/canada-navigation.css
    css/eshelle-canada.css
    css/tcf-daily.css
    js/tcf-daily.js
    js/preparation_tests.js
    js/eshelle-canada-drafts.js
    img/logo.png
)
for asset in "${assets[@]}"; do
    [[ -s "static/$asset" ]] || { printf 'Fichier source absent ou vide : %s\n' "$asset" >&2; exit 1; }
done
for asset in "${assets[@]}"; do
    target="staticfiles/$asset"
    if ! cmp -s "static/$asset" "$target" || [[ ! -r "$target" ]]; then
        install -D -m 0644 -o "$app_user" -- "static/$asset" "$target"
    else
        chmod 0644 -- "$target"
    fi
done

origin=${1:-https://e-shelle.com}
check_id=$(date +%s)
for asset in "${assets[@]}"; do
    if ! curl --fail --silent --show-error --compressed --max-time 15 --retry 2 --retry-delay 1 \
        "${origin%/}/static/$asset?canada-static=$check_id" | cmp -s -- "static/$asset" -; then
        printf 'Fichier absent ou différent à l’adresse publique : %s\n' "$asset" >&2
        exit 1
    fi
    printf 'Vérifié : %s\n' "$asset"
done
