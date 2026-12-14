from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("whatsapp_commerce", "0030_campaign_inbox_demo")]

    operations = [
        migrations.AddField(
            model_name="businesswhatsappreplyjob",
            name="follow_up_channel",
            field=models.CharField(
                blank=True, default="", db_default="", max_length=8,
                choices=[("whatsapp", "Par écrit sur WhatsApp"), ("phone", "Par téléphone")],
            ),
        ),
    ]
