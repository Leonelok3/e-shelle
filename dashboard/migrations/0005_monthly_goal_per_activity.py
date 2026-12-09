from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("dashboard", "0004_monthly_goal"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="monthlygoal",
            constraint=models.UniqueConstraint(
                fields=("user", "month", "activity"),
                name="dashboard_goal_per_month_activity",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="monthlygoal",
            name="dashboard_one_goal_per_month",
        ),
    ]
