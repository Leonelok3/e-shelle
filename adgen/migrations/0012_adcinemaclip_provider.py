from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("adgen", "0011_adcinemaclip")]

    operations = [
        migrations.AddField(
            model_name="adcinemaclip",
            name="provider",
            field=models.CharField(
                choices=[("runway", "Runway"), ("higgsfield", "Higgsfield")],
                default="runway",
                db_default="runway",
                max_length=16,
            ),
        ),
    ]
