from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("business", "0042_restaurant_demo_videos")]

    operations = [
        migrations.AddField(
            model_name="homeadslide",
            name="show_in_video_ads",
            field=models.BooleanField(
                "Afficher dans le portfolio Vidéo publicitaire",
                default=False,
                db_default=False,
                help_text="Publie cette vidéo sur la page Vidéo publicitaire.",
            ),
        ),
    ]
