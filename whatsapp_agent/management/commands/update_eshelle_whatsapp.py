from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import F, Value
from django.db.models.functions import Replace

from core.branding import ESHELLE_WHATSAPP_NUMBER


PUBLIC_CONTACT_FIELDS = {
    "dashboard.ParametrePlateforme": ("telephone", "whatsapp"),
    "business.BusinessProfile": ("phone", "whatsapp"),
    "resto.Restaurant": ("phone", "whatsapp"),
    "agro.ActeurAgro": ("telephone", "telephone2", "whatsapp"),
    "annonces_cam.ProfilVendeur": ("telephone", "whatsapp"),
    "annonces_cam.Annonce": ("telephone_contact", "whatsapp_contact"),
    "artisans.ProfilArtisan": ("telephone", "whatsapp"),
    "auto_cameroun.ProfilAuto": ("telephone",),
    "immobilier_cameroun.ProfilImmo": ("telephone", "whatsapp"),
    "gaz.DepotGaz": ("telephone", "whatsapp"),
    "pharma.Pharmacie": ("telephone", "whatsapp"),
    "pressing.Pressing": ("telephone", "whatsapp"),
    "jobs.OffreJob": ("telephone", "whatsapp"),
    "sante.ProduitSante": ("telephone", "whatsapp"),
    "transport_core.Trajet": ("telephone", "whatsapp"),
    "ocd_live.Opportunity": ("whatsapp_contact",),
}

LEGACY_NUMBER = "237680625082"
LOCAL_NUMBER = LEGACY_NUMBER[3:]
# Keep the stored shape, as some public templates expect digits only.
PREVIOUS_VALUES = {
    f"{prefix}{local}": f"{prefix}{replacement}"
    for prefix in ("", "+237", "237", "00237", "+237 ", "237 ", "00237 ")
    for local, replacement in (
        (LOCAL_NUMBER, ESHELLE_WHATSAPP_NUMBER[3:]),
        ("680 625 082", "687 156 257"),
        ("680 62 50 82", "687 156 257"),
    )
}


class Command(BaseCommand):
    help = "Remplace l’ancien numéro E-Shelle dans les coordonnées publiques enregistrées."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Écrit les mises à jour. Sans ce paramètre, affiche le nombre de corrections.")

    @transaction.atomic
    def handle(self, *args, **options):
        apply = options["apply"]
        count = 0
        for model_name, fields in PUBLIC_CONTACT_FIELDS.items():
            model = apps.get_model(model_name)
            for field in fields:
                candidates = model.objects.filter(**{f"{field}__in": PREVIOUS_VALUES})
                values = set(candidates.values_list(field, flat=True))
                for value in values:
                    rows = candidates.filter(**{field: value})
                    count += rows.update(**{field: PREVIOUS_VALUES[value]}) if apply else rows.count()

        settings_model = apps.get_model("dashboard.ParametrePlateforme")
        old_links = settings_model.objects.filter(lien_whatsapp__contains=LEGACY_NUMBER)
        count += (
            old_links.update(lien_whatsapp=Replace(F("lien_whatsapp"), Value(LEGACY_NUMBER), Value(ESHELLE_WHATSAPP_NUMBER)))
            if apply else old_links.count()
        )
        label = "Coordonnées mises à jour" if apply else "Coordonnées à mettre à jour"
        self.stdout.write(f"{label} : {count}")
