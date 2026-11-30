from urllib.parse import urljoin

from django.conf import settings
from django.db import migrations


def add_pilot_demos(apps, schema_editor):
    slides = apps.get_model("business", "HomeAdSlide").objects.using(schema_editor.connection.alias)
    static_base = urljoin(settings.SITE_URL.rstrip("/") + "/", settings.STATIC_URL.rstrip("/") + "/")
    for page, filename, title, title_en, subtitle, subtitle_en in (
        (
            "home", "restaurant-parcours-demo.mp4",
            "Du menu à WhatsApp en 30 secondes", "From menu to WhatsApp in 30 seconds",
            "Fiche et prix d’exemple", "Sample listing and prices",
        ),
        (
            "restaurant_landing", "restaurant-parcours-demo.mp4",
            "Du menu à WhatsApp en 30 secondes", "From menu to WhatsApp in 30 seconds",
            "Fiche et prix d’exemple", "Sample listing and prices",
        ),
        (
            "education_landing", "mapex-parcours-demo.mp4",
            "Groupe Mapex, des programmes à la demande d’inscription", "Groupe Mapex, from course listings to enrolment enquiries",
            "Présentation des programmes. Le centre confirme les horaires et les places.",
            "Overview of the programmes. The centre confirms schedules and availability.",
        ),
        (
            "offres_agences", "immobilier-parcours-demo.mp4",
            "De la recherche d’un bien à la visite", "From property search to a viewing",
            "Scénario illustratif avec des biens et des créneaux d’exemple.",
            "Illustrative scenario with sample properties and viewing times.",
        ),
    ):
        slides.get_or_create(
            featured_page=page,
            defaults={
                "media_type": "video",
                "title": title,
                "title_en": title_en,
                "subtitle": subtitle,
                "subtitle_en": subtitle_en,
                "video_url": urljoin(static_base, f"video/{filename}"),
                "is_active": True,
            },
        )


class Migration(migrations.Migration):
    dependencies = [("business", "0045_page_demo_tracking")]
    operations = [migrations.RunPython(add_pilot_demos, migrations.RunPython.noop)]
