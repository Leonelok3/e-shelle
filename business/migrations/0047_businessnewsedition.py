from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("business", "0046_starter_pilot_demos")]

    operations = [
        migrations.CreateModel(
            name="BusinessNewsEdition",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("date", models.DateField(unique=True)),
                ("articles", models.JSONField(default=list)),
            ],
            options={"ordering": ["-date"]},
        ),
    ]
