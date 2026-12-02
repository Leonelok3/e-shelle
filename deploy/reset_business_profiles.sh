#!/usr/bin/env bash
sudo bash <<'ESHELLE_BUSINESS_RESET'
set -euo pipefail

APP=$(systemctl show eshelle.service -p WorkingDirectory --value)
APP_USER=$(systemctl show eshelle.service -p User --value)
cd "${APP:?Répertoire du service E-Shelle introuvable}"
: "${APP_USER:?Utilisateur du service E-Shelle introuvable}"

BACKUP=$(mktemp -d /var/backups/eshelle-business-reset.XXXXXX)
chown "$APP_USER" "$BACKUP"
printf 'Dossier de sauvegarde : %s\n' "$BACKUP"

sudo -H -u "$APP_USER" env ESHELLE_RESET_BACKUP="$BACKUP" \
    .venv/bin/python manage.py shell --no-imports <<'PYTHON'
import os
from collections import Counter
from pathlib import Path

from django.db import connection, transaction
from django.db.models.deletion import Collector, ProtectedError

from boutique.models import LigneCommande
from business.models import BusinessCatalogItem, BusinessProfile
from deploy.backup_studio_database import backup
from whatsapp_commerce.models import WhatsAppDraftOrder

if connection.vendor != "postgresql":
    raise SystemExit("Cette purge est prévue pour la base PostgreSQL de production.")


def collect_scoped(queryset):
    collector = Collector(using=queryset.db, origin=queryset)
    try:
        collector.collect(queryset)
    except ProtectedError as error:
        protected = Counter(obj._meta.label for obj in error.protected_objects)
        details = ", ".join(f"{label}: {total}" for label, total in sorted(protected.items()))
        raise SystemExit(f"Suppression annulée, enregistrements protégés : {details}") from None

    scope = {"business", "whatsapp_commerce"}
    external = Counter({
        model._meta.label: len(objects)
        for model, objects in collector.data.items()
        if model._meta.app_label not in scope and objects
    })
    fast_external = [query for query in collector.fast_deletes if query.model._meta.app_label not in scope]
    if fast_external:
        tables = ", ".join(
            connection.ops.quote_name(table)
            for table in sorted({query.model._meta.db_table for query in fast_external})
        )
        # Keep these querysets empty until Django executes its cascade.
        with connection.cursor() as cursor:
            cursor.execute(f"LOCK TABLE {tables} IN SHARE ROW EXCLUSIVE MODE")
        for query in fast_external:
            total = query.count()
            if total:
                external[query.model._meta.label] += total
    if external:
        details = ", ".join(f"{label}: {total}" for label, total in sorted(external.items()))
        raise SystemExit(f"Suppression annulée, enregistrements externes existants : {details}")
    return collector


with transaction.atomic():
    tables = ", ".join(
        connection.ops.quote_name(model._meta.db_table)
        for model in (BusinessProfile, BusinessCatalogItem, WhatsAppDraftOrder, LigneCommande)
    )
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout = '10s'")
        cursor.execute(f"LOCK TABLE {tables} IN SHARE ROW EXCLUSIVE MODE")

    profiles = BusinessProfile.objects.all()
    count = profiles.count()
    if not count:
        raise SystemExit("La base contient déjà 0 fiche Business.")

    items = BusinessCatalogItem.objects.filter(business__in=profiles)
    drafts = WhatsAppDraftOrder.objects.filter(catalog_item__in=items)
    draft_deletion = collect_scoped(drafts)

    backup(Path(os.environ["ESHELLE_RESET_BACKUP"]))
    detached = LigneCommande.objects.filter(business_catalog_item__in=items).update(business_catalog_item=None)
    _, deleted_drafts = draft_deletion.delete()
    _, deleted_profiles = collect_scoped(profiles).delete()
    if deleted_profiles.get(BusinessProfile._meta.label, 0) != count or BusinessProfile.objects.exists():
        raise RuntimeError("Le décompte attendu n’est pas atteint, transaction annulée.")

print(f"{count} fiches Business supprimées. Il reste 0 fiche Business.")
print(f"{detached} lignes de commande boutique conservées, sans lien avec l’ancien catalogue.")
deleted = Counter(deleted_drafts) + Counter(deleted_profiles)
for model, total in sorted(deleted.items()):
    print(f"  {model}: {total}")
PYTHON
ESHELLE_BUSINESS_RESET
