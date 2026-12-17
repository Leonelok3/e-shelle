#!/usr/bin/env bash
set -Eeuo pipefail

release=${1:?Indiquez le commit source ? 40 caract?res.}
[[ $EUID == 0 && $release =~ ^[0-9a-f]{40}$ ]]
launch_release=36dd65e972f38a88dfa32f7d206d6a9c06ec8f32
service=eshelle.service
expected_base=49a16d895a19dafbe6f70e56d9579f3b5c730362
lock=/run/lock/eshelle-business-deploy.lock
exec 9>>"$lock"
if ! flock -w 60 9; then
    printf '%s\n' 'Le verrou de déploiement E-Shelle est occupé après 60 secondes.' >&2
    if command -v lslocks >/dev/null; then
        lslocks --noheadings --notruncate -o PID,COMMAND,TYPE,MODE,PATH |
            awk -v lock="$lock" '$NF == lock' >&2 || true
    fi
    exit 1
fi

app=$(systemctl show "$service" -p WorkingDirectory --value)
app_user=$(systemctl show "$service" -p User --value)
[[ $app == /* && -n $app_user && -e $app/.git && -x $app/.venv/bin/python ]] ||
    { echo 'Configuration du service E-Shelle introuvable.' >&2; exit 1; }
cd "$app"
git_user=$(stat -c %U .git)
repo() { sudo -n -H -u "$git_user" git --no-pager -C "$app" "$@"; }
app_python() { sudo -n -H -u "$app_user" "$app/.venv/bin/python" "$@"; }

base=$(repo rev-parse HEAD)
[[ -z $(repo status --porcelain --untracked-files=no) ]] ||
    { echo 'Des fichiers suivis ont été modifiés sur le VPS. Déploiement arrêté.' >&2; exit 1; }
printf 'Version VPS avant déploiement %s\nVersion source %s\n' "$base" "$release"

services=("$service")
for unit in eshelle-celery.service eshelle-celerybeat.service eshelle-whatsapp-voice.service; do
    if systemctl is-active --quiet "$unit" && [[ $(systemctl show "$unit" -p WorkingDirectory --value) == "$app" ]]; then
        services+=("$unit")
    fi
done

work=$(mktemp -d)
chmod 0755 "$work"
stage="$work/stage"
publish_assets=()
active=0
success=0
static_root=''
cleanup() {
    local status=$?
    trap - EXIT
    set +e
    if (( active && !success )); then
        echo 'Déploiement interrompu. Restauration de la version précédente.' >&2
        repo switch --detach "$base"
        for asset in "${publish_assets[@]}"; do
            if [[ -f "$work/backup/$asset" ]]; then
                cp -p -- "$work/backup/$asset" "$static_root/$asset"
            else
                rm -f -- "$static_root/$asset"
            fi
        done
        systemctl restart "${services[@]}"
    fi
    if [[ -e "$stage/.git" ]]; then
        repo worktree remove --force -- "$stage" >/dev/null 2>&1
    fi
    rm -rf -- "$work"
    exit "$status"
}
trap cleanup EXIT

GIT_TERMINAL_PROMPT=0 repo -c credential.interactive=never fetch --no-tags origin refs/heads/deploy/eshelle-36dd65e9
[[ $(repo rev-parse FETCH_HEAD) == "$release" && $release != "$launch_release" ]] &&
    repo merge-base --is-ancestor "$launch_release" "$release" || {
    echo 'La branche ne pointe pas vers la version attendue.' >&2
    exit 1
}

has_release() {
    repo merge-base --is-ancestor "$1" "$base" ||
        [[ -n $(repo log "$base" -1 --format=%H --fixed-strings --grep="(cherry picked from commit $1)") ]]
}

initial_deploy=0
followups=$(repo rev-list --first-parent --reverse "$launch_release..$release")
mapfile -t followup_commits <<< "$followups"
if has_release "$release"; then
    printf 'E-SHELLE DÉJÀ EN PRODUCTION\nCommit source %s\nCommit VPS %s\n' "$release" "$base"
    exit 0
elif has_release "$launch_release"; then
    changes=()
    for change in "${followup_commits[@]}"; do
        if has_release "$change"; then
            changes=()
        else
            changes+=("$change")
        fi
    done
elif [[ $base == "$expected_base" ]]; then
    initial_deploy=1
    changes=(884a4d42 a9c7ba54 3504b59e ff43cbfa e6ee8553 "$launch_release" "${followup_commits[@]}")
else
    printf 'Version VPS inconnue %s. Déploiement arrêté.\n' "$base" >&2
    exit 1
fi

install -d -m 0755 -o "$git_user" "$stage"
repo worktree add --detach "$stage" "$base"
staged() { sudo -n -H -u "$git_user" git --no-pager -C "$stage" "$@"; }

test_path=whatsapp_commerce/test_follow_ups.py
operations_commit=cf7315efef607d7fa735ef491888390725529247
previous_test=$(staged rev-parse "${operations_commit}^:$test_path")
actual_test=$(staged rev-parse "HEAD:$test_path")
if (( initial_deploy )) && [[ $actual_test == "$previous_test" ]]; then
    staged restore --source="$operations_commit" --staged --worktree -- "$test_path"
    staged -c user.name='E-Shelle Deploy' -c user.email='eshelle-deploy@users.noreply.github.com' \
        commit -m 'Aligne les tests de suivi WhatsApp sur les pages Automatisations'
fi

for change in "${changes[@]}"; do
    if ! staged -c user.name='E-Shelle Deploy' -c user.email='eshelle-deploy@users.noreply.github.com' cherry-pick -x "$change"; then
        printf 'Conflit pendant la préparation de %s. Le site en cours reste actif.\n' "$change" >&2
        staged diff --name-only --diff-filter=U >&2
        staged diff --cc -- "$test_path" >&2
        exit 1
    fi
done
staged diff --check "$base"..HEAD
candidate=$(staged rev-parse HEAD)

printf 'Contrôle de la version candidate %s\n' "$candidate"
(
    cd "$stage"
    app_python manage.py check --settings=edu_cm.settings_test
)

static_root=$(app_python manage.py shell --verbosity 0 -c 'from django.conf import settings; print(settings.STATIC_ROOT)')
[[ $static_root == /* && -d $static_root ]]
assets=(css/es-home-redesign.css css/whatsapp-opt-in.css js/eshelle.js css/es-whatsapp-inbox.css js/whatsapp-campaign-contacts.js)
destination_assets=()
if [[ -f "$stage/templates/destinations/sales_base.html" ]]; then
    destination_assets=(css/destination-sales.css js/destination-sales.js img/destination-canada-hero.webp img/destination-germany-hero.webp)
    assets+=("${destination_assets[@]}")
fi
if [[ -f "$stage/static/js/whatsapp-business-call.js" ]]; then
    assets+=(js/whatsapp-business-call.js)
fi
if (( initial_deploy )); then
    assets+=(
        css/es-adgen.css
        css/es-admin-brand.css
        css/es-brand-accent.css
        css/es-digital.css
        css/es-estate-sales.css
        css/es-home.css
        css/es-hospitality.css
        css/es-morning-news.css
        css/es-page-demo.css
        css/es-pharma-parcours.css
        css/es-provider-directory.css
        css/es-restaurant-directory.css
        css/es-video-sales.css
        css/es-whatsapp-campaigns.css
        css/es-whatsapp-dashboard.css
        css/es-whatsapp-operations.css
        css/es-workspace.css
        css/eshelle-canada.css
        css/eshelle-premium.css
        css/eshelle.css
        css/message-campaigns.css
        css/social-studio.css
        img/es-hospitality-hero.jpg
        img/es-pharma-officine.jpg
    )
fi
for asset in "${assets[@]}"; do
    [[ -f "$stage/static/$asset" ]]
    if ! cmp -s -- "$stage/static/$asset" "$static_root/$asset"; then
        publish_assets+=("$asset")
        if [[ -f "$static_root/$asset" ]]; then
            mkdir -p -- "$work/backup/$(dirname "$asset")"
            cp -p -- "$static_root/$asset" "$work/backup/$asset"
        fi
    fi
done

[[ $(repo rev-parse HEAD) == "$base" && -z $(repo status --porcelain --untracked-files=no) ]] ||
    { echo 'Le dépôt a changé pendant la préparation. Déploiement arrêté.' >&2; exit 1; }
if (( initial_deploy )); then
    backup=$(mktemp -d /var/backups/eshelle-production.XXXXXX)
    chown "$app_user" "$backup"
    app_python deploy/backup_studio_database.py "$backup" 9>&-
    printf 'Sauvegarde de la base %s\n' "$backup"
fi
active=1
systemctl stop "${services[@]}"
repo switch --detach "$candidate"
app_python manage.py check --deploy --fail-level WARNING
if (( initial_deploy )); then
    app_python manage.py shell --verbosity 0 -c '
from django.db import connections
from django.db.migrations.executor import MigrationExecutor
targets = [
    ("business", "0051_hospitality"),
    ("pharma", "0003_demandes_disponibilite"),
    ("whatsapp_commerce", "0031_businesswhatsappreplyjob_follow_up_channel"),
]
executor = MigrationExecutor(connections["default"])
plan = executor.migration_plan(targets)
unexpected = [(migration.app_label, migration.name) for migration, backwards in plan
              if backwards or (migration.app_label, migration.name) not in targets]
if unexpected:
    raise SystemExit(f"Migrations supplémentaires à vérifier : {unexpected}")
'
    app_python manage.py migrate business 0051_hospitality --noinput
    app_python manage.py migrate pharma 0003_demandes_disponibilite --noinput
    app_python manage.py migrate whatsapp_commerce 0031_businesswhatsappreplyjob_follow_up_channel --noinput
fi
apply_release_migration() {
    local label=$1 name=$2
    if [[ ! -f "$label/migrations/$name.py" ]]; then
        return
    fi
    app_python manage.py shell --verbosity 0 -c "
from django.core.management import call_command
from django.db import connections
from django.db.migrations.executor import MigrationExecutor

target = ('$label', '$name')
executor = MigrationExecutor(connections['default'])
if target in executor.loader.applied_migrations:
    raise SystemExit(0)
plan = executor.migration_plan([target])
unexpected = [(migration.app_label, migration.name) for migration, backwards in plan
              if backwards or (migration.app_label, migration.name) != target]
if unexpected:
    raise SystemExit(f'Migrations supplémentaires à vérifier : {unexpected}')
call_command('migrate', *target, interactive=False, verbosity=1)
"
}
activity_migration=0052_provider_activity_sectors
apply_release_migration business "$activity_migration"
apply_release_migration whatsapp_commerce 0032_inbox_attachments_and_calls
apply_release_migration whatsapp_commerce 0033_agent_training
apply_release_migration whatsapp_commerce 0034_agent_insights
apply_release_migration whatsapp_commerce 0035_sales_workspace
apply_release_migration whatsapp_commerce 0036_service_inquiry
apply_release_migration accounts 0021_account_security
apply_release_migration business 0053_chariow
apply_release_migration whatsapp_commerce 0037_voice_languages
apply_release_migration business 0054_chariow_product
for asset in "${publish_assets[@]}"; do
    install -D -m 0644 -o "$app_user" -- "static/$asset" "$static_root/$asset"
done

systemctl restart "${services[@]}"
curl_options=(--fail --silent --show-error --compressed --retry 4 --retry-all-errors --retry-delay 2 --max-time 15)
curl "${curl_options[@]}" --header 'Accept-Language: en-US,en;q=0.9' \
    -D "$work/headers" "https://e-shelle.com/?release=$candidate" -o "$work/home.html"
grep -Eiq '^content-language:[[:space:]]*fr([[:space:]]|$)' "$work/headers"
if grep -Fq 'name="language" value="en"' "$work/home.html"; then
    echo 'Le sélecteur anglais est encore affiché.' >&2
    exit 1
fi
if grep -Fq 'id="es-home-hero-media-slides"' "$work/home.html"; then
    echo 'Le carrousel secondaire est encore affiché.' >&2
    exit 1
fi
for marker in 'E-Shelle, entreprise certifiée Meta Tech Provider' '1841260056892991' 'data-wa-opt-in-popup' 'Hôtels et meublés</a>' 'Pharmacie</a>'; do
    if ! grep -Fq "$marker" "$work/home.html"; then
        printf 'Élément attendu absent de la page d’accueil %s\n' "$marker" >&2
        exit 1
    fi
done
for asset in css/es-home-redesign.css css/whatsapp-opt-in.css js/eshelle.js css/es-whatsapp-inbox.css "${destination_assets[@]}"; do
    digest=$(sha256sum "static/$asset")
    curl "${curl_options[@]}" "https://e-shelle.com/static/$asset?v=${digest:0:12}" -o "$work/smoke-asset"
    cmp -- "$work/smoke-asset" "static/$asset"
done
if [[ -f static/js/whatsapp-business-call.js ]]; then
    curl "${curl_options[@]}" "https://e-shelle.com/static/js/whatsapp-business-call.js?release=$candidate" -o "$work/smoke-asset"
    cmp -- "$work/smoke-asset" static/js/whatsapp-business-call.js
fi
for path in /agents-ia/ /chat/ /agro/assistant-ia/ /business/hebergement/ /pharma/offre/; do
    curl "${curl_options[@]}" "https://e-shelle.com$path?release=$candidate" -o /dev/null
done
if [[ -f "business/migrations/$activity_migration.py" ]]; then
    for path in /hebergement/prestataires/ /salons/prestataires/ /auto-ecole/prestataires/ /immobilier/prestataires/; do
        curl "${curl_options[@]}" "https://e-shelle.com$path?release=$candidate" -o /dev/null
    done
fi
curl "${curl_options[@]}" "https://e-shelle.com/allemagne/?release=$candidate" -o "$work/germany.html"
if ! grep -Fq 'https://wa.me/237693649944?text=Immigration%20Allemagne' "$work/germany.html"; then
    echo 'Le lien WhatsApp Immigration97 est absent de l’espace Allemagne.' >&2
    exit 1
fi
for unit in "${services[@]}"; do
    systemctl is-active --quiet "$unit"
done

success=1
printf 'E-SHELLE EN FRANÇAIS EN PRODUCTION\nCommit source %s\nCommit VPS %s\n' "$release" "$candidate"
