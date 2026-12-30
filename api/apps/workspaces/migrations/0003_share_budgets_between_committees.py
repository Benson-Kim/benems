from django.conf import settings
from django.db import migrations, models

from apps.platform.db.check_changes import Checks, replace_checks


def _checks(*shared: str) -> Checks:
    return {
        "crosscommitteecollaborationlink": models.CheckConstraint(
            condition=models.Q(
                models.Q(
                    ("link_type", "resource"), ("resource_id__isnull", False), ("resource_type__in", list(shared))
                ),
                models.Q(("link_type", "joint_channel"), ("resource_id__isnull", True), ("resource_type", "")),
                _connector="OR",
            ),
            name="workspaces_link_names_its_resource",
        )
    }


class Migration(migrations.Migration):
    dependencies = [
        ("workspaces", "0002_committee_rules"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name="crosscommitteecollaborationlink",
            name="resource_type",
            field=models.CharField(
                blank=True,
                choices=[
                    ("committee_motion", "Committee motion"),
                    ("school_activity_window", "School activity window"),
                    ("finance_budget", "Finance budget"),
                    ("finance_donor_grant", "Finance donor grant"),
                ],
                max_length=32,
            ),
        ),
        *replace_checks(
            "workspaces",
            _checks("committee_motion", "school_activity_window"),
            _checks("committee_motion", "finance_budget", "finance_donor_grant", "school_activity_window"),
        ),
    ]
