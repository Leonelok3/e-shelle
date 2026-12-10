from importlib import import_module

from django.db import migrations

from GermanPrepApp.catalogue_v2 import ADDITIONAL_EXAMS, additional_material


def add_additional_exams(apps, schema_editor):
    seed = import_module("GermanPrepApp.migrations.0011_exam_catalogue").add_exam_catalogue
    seed(apps, schema_editor, specs=ADDITIONAL_EXAMS, material_factory=additional_material)


class Migration(migrations.Migration):
    dependencies = [("GermanPrepApp", "0013_additional_exam_families")]

    operations = [migrations.RunPython(add_additional_exams, migrations.RunPython.noop)]
