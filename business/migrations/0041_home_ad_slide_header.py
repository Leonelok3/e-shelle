from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("business", "0040_manual_provider_payment_channels")]

    operations = [
        migrations.AddField(
            model_name="homeadslide",
            name="show_in_home_header",
            field=models.BooleanField(default=False, verbose_name="Afficher dans l’en-tête de l’accueil"),
        ),
        migrations.AlterField(
            model_name="homeadslide",
            name="image",
            field=models.ImageField(blank=True, upload_to="business/home-slides/"),
        ),
    ]
