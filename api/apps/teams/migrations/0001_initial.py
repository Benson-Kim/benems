import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("identity", "0005_actor_grant_check"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Task",
            fields=[
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("title", models.CharField(max_length=120)),
                ("description", models.CharField(blank=True, max_length=500)),
                ("event_kind", models.CharField(blank=True, max_length=32, null=True)),
                ("due", models.DateField(blank=True, null=True)),
                ("required_for_event", models.BooleanField(default=False)),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("TODO", "TODO"),
                            ("IN_PROGRESS", "IN_PROGRESS"),
                            ("BLOCKED", "BLOCKED"),
                            ("DONE", "DONE"),
                            ("CANCELLED", "CANCELLED"),
                        ],
                        default="TODO",
                        max_length=16,
                    ),
                ),
                ("state_reason", models.CharField(blank=True, max_length=500)),
                ("completed_at", models.DateTimeField(blank=True, null=True)),
                (
                    "event",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="tasks",
                        to="identity.scopenode",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="TeamMember",
            fields=[
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("archive_reason", models.CharField(blank=True, max_length=500)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=128)),
                ("active_until", models.DateField(blank=True, null=True)),
                (
                    "archived_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "user",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="team_member",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="TaskCollaborator",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "task",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="collaborations", to="teams.task"
                    ),
                ),
                (
                    "member",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="collaborations",
                        to="teams.teammember",
                    ),
                ),
            ],
        ),
        migrations.AddField(
            model_name="task",
            name="collaborators",
            field=models.ManyToManyField(
                related_name="tasks_joined", through="teams.TaskCollaborator", to="teams.teammember"
            ),
        ),
        migrations.AddField(
            model_name="task",
            name="owner",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="tasks_owned", to="teams.teammember"
            ),
        ),
        migrations.CreateModel(
            name="TaskChange",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "kind",
                    models.CharField(
                        choices=[("CREATED", "Created"), ("ASSIGNED", "Assigned"), ("TRANSITION", "Transition")],
                        max_length=16,
                    ),
                ),
                ("from_value", models.CharField(blank=True, max_length=64)),
                ("to_value", models.CharField(max_length=64)),
                ("reason", models.CharField(blank=True, max_length=500)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "task",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="history", to="teams.task"
                    ),
                ),
            ],
            options={
                "indexes": [models.Index(fields=["task", "created_at"], name="teams_change_task_idx")],
            },
        ),
        migrations.AddIndex(
            model_name="teammember",
            index=models.Index(fields=["name", "id"], name="teams_member_name_idx"),
        ),
        migrations.AddConstraint(
            model_name="teammember",
            constraint=models.CheckConstraint(
                condition=models.Q(("name", ""), _negated=True), name="teams_member_name_present"
            ),
        ),
        migrations.AddConstraint(
            model_name="taskcollaborator",
            constraint=models.UniqueConstraint(fields=("task", "member"), name="teams_collaborator_unique"),
        ),
        migrations.AddIndex(
            model_name="task",
            index=models.Index(fields=["event", "created_at", "id"], name="teams_task_event_idx"),
        ),
        migrations.AddIndex(
            model_name="task",
            index=models.Index(fields=["created_at", "id"], name="teams_task_created_idx"),
        ),
        migrations.AddConstraint(
            model_name="task",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("event__isnull", True), ("event_kind__isnull", True)),
                    models.Q(("event__isnull", False), ("event_kind", "EVENT"), ("event_kind__isnull", False)),
                    _connector="OR",
                ),
                name="teams_task_belongs_to_event_or_organization",
            ),
        ),
        migrations.AddConstraint(
            model_name="task",
            constraint=models.CheckConstraint(
                condition=models.Q(("required_for_event", False), ("event__isnull", False), _connector="OR"),
                name="teams_task_required_needs_event",
            ),
        ),
        migrations.AddConstraint(
            model_name="task",
            constraint=models.CheckConstraint(
                condition=models.Q(("state__in", ["BLOCKED", "CANCELLED", "DONE", "IN_PROGRESS", "TODO"])),
                name="teams_task_known_state",
            ),
        ),
        migrations.AddConstraint(
            model_name="task",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("completed_at__isnull", False), ("state", "DONE")),
                    models.Q(models.Q(("state", "DONE"), _negated=True), ("completed_at__isnull", True)),
                    _connector="OR",
                ),
                name="teams_task_completed_at_when_done",
            ),
        ),
    ]
