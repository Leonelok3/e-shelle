import re

from django.db import migrations, models


def rename_canada_content(apps, schema_editor):
    db = schema_editor.connection.alias
    plans = apps.get_model("accounts", "AppPlan").objects.using(db)
    profiles = apps.get_model("business", "BusinessProfile").objects.using(db)
    brand = re.compile(r"\bimmigration97\b", re.IGNORECASE)
    domain = re.compile(r"\b(?:www\.)?immigration97\.com\b", re.IGNORECASE)

    def replace(value):
        return brand.sub("E-Shelle Canada", domain.sub("e-shelle.com", value)) if value else value

    plans.filter(app_key="prep", slug="immigration97-cad-30").update(slug="eshelle-canada-cad-30")
    for plan in plans.filter(app_key="prep").iterator():
        updates = {
            field: replace(getattr(plan, field))
            for field in ("name", "name_en", "description", "description_en")
        }
        for field in ("features", "features_en"):
            features = getattr(plan, field)
            if isinstance(features, list):
                updates[field] = [replace(value) if isinstance(value, str) else value for value in features]
        changes = {key: value for key, value in updates.items() if value != getattr(plan, key)}
        if changes:
            plans.filter(pk=plan.pk).update(**changes)

    profile = profiles.filter(public_slug="immigration97-douala").first()
    if profile is not None:
        profiles.filter(pk=profile.pk).update(
            public_slug="e-shelle-canada-douala",
            name="E-Shelle Canada",
            name_en=replace(profile.name_en),
            logo="",
            description=replace(profile.description),
            description_en=replace(profile.description_en),
            promo_headline=replace(profile.promo_headline),
            promo_headline_en=replace(profile.promo_headline_en),
            promo_offer=replace(profile.promo_offer),
            promo_offer_en=replace(profile.promo_offer_en),
            promo_url=domain.sub("e-shelle.com", profile.promo_url),
        )


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0018_alter_paymenthistory_method"),
        ("business", "0046_starter_pilot_demos"),
    ]
    operations = [
        migrations.AlterField(
            model_name="appplan",
            name="app_key",
            field=models.CharField(
                choices=[
                    ("adgen", "AdGen — Publicités IA"),
                    ("resto", "E-Shelle Resto"),
                    ("rencontres", "E-Shelle Love"),
                    ("njangi", "Njangi Digital"),
                    ("edu", "EduCam Pro"),
                    ("allemand", "E-Shelle Allemand (Ausbildung & Goethe)"),
                    ("prep", "E-Shelle Canada · Préparation TEF/TCF"),
                    ("formations", "Formations"),
                    ("boutique", "Boutique"),
                    ("agro", "E-Shelle Agro"),
                    ("gaz", "E-Shelle Gaz"),
                    ("auto", "Auto"),
                    ("autoecole", "Auto-école"),
                    ("ocd_live", "OCD Live — Les Opportunités C'est Dehors"),
                ],
                db_index=True,
                max_length=30,
            ),
        ),
        migrations.RunPython(rename_canada_content, migrations.RunPython.noop),
    ]
