#!/usr/bin/env bash
set -Eeuo pipefail
umask 022

release=${1:?Précisez le SHA complet de la version.}
[[ "$release" =~ ^[0-9a-f]{40}$ ]]
[[ "$EUID" -eq 0 ]]
service=eshelle.service
branch=deploy/restaurants-statiques-admin

exec 9>/run/lock/eshelle-business-deploy.lock
flock -n 9 || { echo "Un déploiement est déjà en cours." >&2; exit 1; }
cd "$(systemctl show "$service" -p WorkingDirectory --value)"
app_user=$(systemctl show "$service" -p User --value)
git_user=$(stat -c %U .git)
repo() { sudo -H -u "$git_user" git "$@"; }
app() { sudo -H -u "$app_user" "$@"; }
manage() { app .venv/bin/python manage.py "$@"; }

[[ -z "$(repo status --porcelain --untracked-files=no)" ]] || {
    echo "Le serveur contient des fichiers suivis modifiés." >&2
    exit 1
}
repo fetch origin "refs/heads/$branch"
repo merge-base --is-ancestor "$release" FETCH_HEAD
previous=$(repo rev-parse HEAD)
repo merge-base --is-ancestor "$previous" "$release"
systemctl is-active --quiet "$service"

mkdir -p /home/eshelle/backups
backup=$(mktemp -d /home/eshelle/backups/immigration97-release.XXXXXXXX)
chown "$app_user" "$backup"
printf '%s\n' "$previous" >"$backup/release-commit.txt"
app .venv/bin/python deploy/backup_studio_database.py "$backup"

scratch=$(mktemp -d)
trap 'rm -f -- "$scratch/tcf.html" "$scratch/challenge.html" "$scratch/pass.html" "$scratch/jobs.html" "$scratch/audio.mp3"; rmdir -- "$scratch"' EXIT

rollback() {
    local status=$?
    trap - ERR
    printf 'Déploiement interrompu. Sauvegarde disponible dans %s\n' "$backup" >&2
    if [[ "$(repo rev-parse HEAD)" != "$previous" ]]; then
        if repo switch --detach "$previous"; then
            manage collectstatic --noinput || echo "Restauration des statiques incomplète." >&2
            if systemctl restart "$service"; then
                printf 'Code précédent rétabli (%s). Les ajouts en base sont conservés.\n' "$previous" >&2
            fi
        fi
    fi
    exit "$status"
}
trap rollback ERR

repo switch --detach "$release"
manage check
manage migrate --noinput
manage migrate --check
manage import_immigration97_french --apply
if ! manage check_tcf_daily; then
    manage prepare_tcf_daily_audio
    manage check_tcf_daily
fi
manage collectstatic --noinput
bash deploy/restore_immigration97_static.sh
app .venv/bin/python scripts/check_staticfiles.py
systemctl restart "$service"

curl_args=(--fail --silent --show-error --compressed --max-time 15
    --retry 8 --retry-delay 2 --retry-max-time 65 --retry-all-errors)
curl "${curl_args[@]}" -H 'Accept-Language: fr' "https://e-shelle.com/prep/fr/tcf/?release=$release" -o "$scratch/tcf.html"
grep -Fq 'Examens blancs par niveau' "$scratch/tcf.html"
grep -Fq '/prep/fr/tcf/objectif-jour-j/' "$scratch/tcf.html"
curl "${curl_args[@]}" "https://e-shelle.com/prep/fr/tcf/objectif-jour-j/?release=$release" -o "$scratch/challenge.html"
grep -Fq 'data-tcf-challenge' "$scratch/challenge.html"
curl "${curl_args[@]}" -H 'Accept-Language: fr' "https://e-shelle.com/canada/pass/?release=$release" -o "$scratch/pass.html"
grep -Fq 'Pass Immigration97' "$scratch/pass.html"
curl "${curl_args[@]}" "https://e-shelle.com/jobs/canada/?mode=canada&release=$release" -o "$scratch/jobs.html"
grep -Fq 'id="jobs-authorization"' "$scratch/jobs.html"
pdf_status=$(curl "${curl_args[@]}" -o /dev/null -w '%{http_code}' \
    "https://e-shelle.com/prep/fr/tcf/objectif-jour-j/bilan.pdf?release=$release")
[[ "$pdf_status" == 302 ]] || { echo "Le bilan PDF doit demander une connexion (HTTP $pdf_status)." >&2; false; }
for audio in preparation_tests/curriculum_audio/*.mp3; do
    curl "${curl_args[@]}" "https://e-shelle.com/media/assets/immigration97-fr/${audio##*/}?release=$release" -o "$scratch/audio.mp3"
    cmp -- "$audio" "$scratch/audio.mp3"
    printf 'Audio vérifié : %s\n' "${audio##*/}"
done
systemctl is-active --quiet "$service"
trap - ERR
printf 'Version déployée %s\nSauvegarde %s\n' "$release" "$backup"

if grep -Fq 'Le paiement par carte en dollars canadiens est momentanément indisponible.' "$scratch/pass.html"; then
    echo "Pass CAD publié. L’encaissement par carte attend la configuration Stripe."
fi
if ! app timeout 150 .venv/bin/python manage.py fetch_canada_jobs --local-only --pages 1; then
    echo "Actualisation des offres locales interrompue. Le catalogue et le lien Job Bank restent disponibles." >&2
fi
