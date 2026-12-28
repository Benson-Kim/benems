from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [("surveys", "0003_first_instruments")]

    operations = [
        migrations.AddField("surveycampaign", "figures", models.JSONField(blank=True, default=dict)),
        migrations.AddConstraint(
            "surveycampaign",
            models.CheckConstraint(
                condition=~Q(status="draft") | Q(figures={}), name="surveys_campaign_figures_at_open"
            ),
        ),
    ]
