from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("business", "0041_home_ad_slide_header")]

    operations = [
        migrations.AddField(
            model_name="homeadslide",
            name="show_in_restaurant_demos",
            field=models.BooleanField(
                db_default=False,
                default=False,
                help_text="Ajoute cette vidéo au bloc situé avant les offres pour restaurants sur l’accueil.",
                verbose_name="Afficher dans les démonstrations restaurant",
            ),
        ),
    ]
