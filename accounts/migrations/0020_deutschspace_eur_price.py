from decimal import Decimal

from django.db import migrations


def set_euro_price(apps, schema_editor):
    AppPlan = apps.get_model("accounts", "AppPlan")
    AppPlan.objects.using(schema_editor.connection.alias).filter(
        slug="allemand-pro", app_key="allemand",
    ).update(price_eur=Decimal("9.00"), price_xaf=0)


def restore_price(apps, schema_editor):
    AppPlan = apps.get_model("accounts", "AppPlan")
    AppPlan.objects.using(schema_editor.connection.alias).filter(
        slug="allemand-pro", app_key="allemand", price_eur=Decimal("9.00"), price_xaf=0,
    ).update(price_eur=0, price_xaf=9900)


class Migration(migrations.Migration):
    dependencies = [("accounts", "0019_canada_public_brand")]

    operations = [migrations.RunPython(set_euro_price, restore_price)]
