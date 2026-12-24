import uuid

import django.db.models.deletion
import django.db.models.functions.text
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Task",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("title", models.CharField(max_length=120)),
                ("description", models.TextField(blank=True, default="")),
                ("event_scope_id", models.UUIDField(blank=True, null=True)),
                (
                    "event_scope_kind",
                    models.CharField(blank=True, choices=[("EVENT", "Event")], max_length=32, null=True),
                ),
                ("session_scope_id", models.UUIDField(blank=True, null=True)),
                (
                    "session_scope_kind",
                    models.CharField(
                        blank=True, choices=[("RETREAT_SESSION", "Retreat session")], max_length=32, null=True
                    ),
                ),
                ("graduate_id", models.UUIDField(blank=True, null=True)),
                ("due_date", models.DateField(blank=True, null=True)),
                ("required_for_event", models.BooleanField(default=False)),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("TODO", "Todo"),
                            ("IN_PROGRESS", "In progress"),
                            ("BLOCKED", "Blocked"),
                            ("DONE", "Done"),
                            ("CANCELLED", "Cancelled"),
                        ],
                        default="TODO",
                        max_length=16,
                    ),
                ),
                ("completed_at", models.DateTimeField(blank=True, null=True)),
                ("version", models.PositiveIntegerField(default=1)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("archive_reason", models.TextField(blank=True, default="")),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="TeamMember",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=150)),
                ("name_key", models.CharField(editable=False, max_length=450)),
                ("graduate_id", models.UUIDField(blank=True, null=True, unique=True)),
                ("county", models.CharField(blank=True, default="", max_length=128)),
                ("since", models.DateField(blank=True, null=True)),
                ("active_until", models.DateField(blank=True, null=True)),
                ("on_leave", models.BooleanField(default=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("archive_reason", models.TextField(blank=True, default="")),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "updated_by",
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
                ("added_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "added_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "task",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="collaborations", to="teams.task"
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
            name="owner",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="owned_tasks", to="teams.teammember"
            ),
        ),
        migrations.CreateModel(
            name="DutyAssignment",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "duty",
                    models.CharField(
                        choices=[
                            ("LEADERSHIP", "Leadership"),
                            ("PSS", "Pss"),
                            ("MENTORING", "Mentoring"),
                            ("SCHOOL_COMMUNICATION", "School communication"),
                            ("ENGAGEMENT", "Engagement"),
                            ("WEBSITE", "Website"),
                            ("RETREAT_FACILITATOR", "Retreat facilitator"),
                            ("TRANSPORT", "Transport"),
                        ],
                        max_length=32,
                    ),
                ),
                (
                    "scope_type",
                    models.CharField(
                        choices=[("ORGANIZATION", "Organization"), ("EVENT", "Event"), ("SCHOOL", "School")],
                        max_length=32,
                    ),
                ),
                ("scope_id", models.UUIDField(blank=True, null=True)),
                ("from_date", models.DateField(blank=True, null=True)),
                ("until_date", models.DateField(blank=True, null=True)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "handover_to_member",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="duties_received",
                        to="teams.teammember",
                    ),
                ),
                (
                    "member",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="duties", to="teams.teammember"
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="TeamMemberVolunteerRole",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "role",
                    models.CharField(
                        choices=[("Case Owner", "Case owner"), ("Mentor", "Mentor"), ("Tutor", "Tutor")], max_length=32
                    ),
                ),
                (
                    "member",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="volunteer_roles",
                        to="teams.teammember",
                    ),
                ),
            ],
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
                ("from_value", models.CharField(blank=True, default="", max_length=64)),
                ("to_value", models.CharField(max_length=64)),
                ("reason", models.TextField(blank=True, default="")),
                ("occurred_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "actor_user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "task",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="changes", to="teams.task"
                    ),
                ),
            ],
            options={
                "indexes": [models.Index(fields=["task", "occurred_at", "id"], name="teams_change_history_idx")],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(("kind__in", ["ASSIGNED", "CREATED", "TRANSITION"])),
                        name="teams_change_known_kind",
                    )
                ],
            },
        ),
        migrations.AddIndex(
            model_name="teammember",
            index=models.Index(fields=["name_key", "id"], name="teams_member_name_idx"),
        ),
        migrations.AddConstraint(
            model_name="teammember",
            constraint=models.UniqueConstraint(
                condition=models.Q(("archived_at__isnull", True)),
                fields=("name_key",),
                name="teams_member_one_current_name",
            ),
        ),
        migrations.AddConstraint(
            model_name="teammember",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("name", ""), _negated=True), ("name", django.db.models.functions.text.Trim("name"))
                ),
                name="teams_member_name_present_and_trimmed",
            ),
        ),
        migrations.AddConstraint(
            model_name="teammember",
            constraint=models.CheckConstraint(
                condition=models.Q(("name_key", ""), _negated=True), name="teams_member_name_key_present"
            ),
        ),
        migrations.AddConstraint(
            model_name="teammember",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("since__isnull", True),
                    ("active_until__isnull", True),
                    ("active_until__gte", models.F("since")),
                    _connector="OR",
                ),
                name="teams_member_dates_in_order",
            ),
        ),
        migrations.AddConstraint(
            model_name="teammember",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("archived_at__isnull", True), ("archive_reason", "")),
                    models.Q(("archived_at__isnull", False), models.Q(("archive_reason", ""), _negated=True)),
                    _connector="OR",
                ),
                name="teams_member_archive_explained",
            ),
        ),
        migrations.AddConstraint(
            model_name="teammember",
            constraint=models.CheckConstraint(
                condition=models.Q(("version__gte", 1)), name="teams_member_version_positive"
            ),
        ),
        migrations.AddConstraint(
            model_name="taskcollaborator",
            constraint=models.UniqueConstraint(fields=("task", "member"), name="teams_collaborator_once"),
        ),
        migrations.AddIndex(
            model_name="task",
            index=models.Index(fields=["-created_at", "-id"], name="teams_task_newest_idx"),
        ),
        migrations.AddIndex(
            model_name="task",
            index=models.Index(fields=["event_scope_id"], name="teams_task_event_idx"),
        ),
        migrations.AddIndex(
            model_name="task",
            index=models.Index(fields=["session_scope_id"], name="teams_task_session_idx"),
        ),
        migrations.AddConstraint(
            model_name="task",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("title", ""), _negated=True), ("title", django.db.models.functions.text.Trim("title"))
                ),
                name="teams_task_title_present_and_trimmed",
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
                name="teams_task_done_when_completed",
            ),
        ),
        migrations.AddConstraint(
            model_name="task",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("event_scope_id__isnull", True), ("event_scope_kind__isnull", True)),
                    models.Q(
                        ("event_scope_id__isnull", False),
                        ("event_scope_kind", "EVENT"),
                        ("event_scope_kind__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="teams_task_event_kind",
            ),
        ),
        migrations.AddConstraint(
            model_name="task",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("session_scope_id__isnull", True), ("session_scope_kind__isnull", True)),
                    models.Q(
                        ("session_scope_id__isnull", False),
                        ("session_scope_kind", "RETREAT_SESSION"),
                        ("session_scope_kind__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="teams_task_session_kind",
            ),
        ),
        migrations.AddConstraint(
            model_name="task",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("session_scope_id__isnull", True), ("event_scope_id__isnull", False), _connector="OR"
                ),
                name="teams_task_session_has_an_event",
            ),
        ),
        migrations.AddConstraint(
            model_name="task",
            constraint=models.CheckConstraint(
                condition=models.Q(("required_for_event", False), ("event_scope_id__isnull", False), _connector="OR"),
                name="teams_task_required_for_an_event",
            ),
        ),
        migrations.AddConstraint(
            model_name="task",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("archived_at__isnull", True), ("archive_reason", "")),
                    models.Q(("archived_at__isnull", False), models.Q(("archive_reason", ""), _negated=True)),
                    _connector="OR",
                ),
                name="teams_task_archive_explained",
            ),
        ),
        migrations.AddConstraint(
            model_name="task",
            constraint=models.CheckConstraint(
                condition=models.Q(("version__gte", 1)), name="teams_task_version_positive"
            ),
        ),
        migrations.AddIndex(
            model_name="dutyassignment",
            index=models.Index(fields=["-created_at", "-id"], name="teams_duty_newest_idx"),
        ),
        migrations.AddIndex(
            model_name="dutyassignment",
            index=models.Index(fields=["scope_type", "scope_id"], name="teams_duty_scope_idx"),
        ),
        migrations.AddConstraint(
            model_name="dutyassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "duty__in",
                        [
                            "ENGAGEMENT",
                            "LEADERSHIP",
                            "MENTORING",
                            "PSS",
                            "RETREAT_FACILITATOR",
                            "SCHOOL_COMMUNICATION",
                            "TRANSPORT",
                            "WEBSITE",
                        ],
                    )
                ),
                name="teams_duty_known",
            ),
        ),
        migrations.AddConstraint(
            model_name="dutyassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(("scope_type__in", ["EVENT", "ORGANIZATION", "SCHOOL"])),
                name="teams_duty_known_scope",
            ),
        ),
        migrations.AddConstraint(
            model_name="dutyassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("scope_id__isnull", True), ("scope_type", "ORGANIZATION")),
                    models.Q(models.Q(("scope_type", "ORGANIZATION"), _negated=True), ("scope_id__isnull", False)),
                    _connector="OR",
                ),
                name="teams_duty_scope_named",
            ),
        ),
        migrations.AddConstraint(
            model_name="dutyassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("from_date__isnull", True),
                    ("until_date__isnull", True),
                    ("until_date__gte", models.F("from_date")),
                    _connector="OR",
                ),
                name="teams_duty_dates_in_order",
            ),
        ),
        migrations.AddConstraint(
            model_name="dutyassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("handover_to_member__isnull", True),
                    models.Q(("handover_to_member", models.F("member")), _negated=True),
                    _connector="OR",
                ),
                name="teams_duty_handed_to_someone_else",
            ),
        ),
        migrations.AddConstraint(
            model_name="dutyassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("handover_to_member__isnull", True), ("until_date__isnull", False), _connector="OR"
                ),
                name="teams_duty_handover_has_a_last_day",
            ),
        ),
        migrations.AddConstraint(
            model_name="dutyassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(("version__gte", 1)), name="teams_duty_version_positive"
            ),
        ),
        migrations.AddConstraint(
            model_name="teammembervolunteerrole",
            constraint=models.UniqueConstraint(fields=("member", "role"), name="teams_volunteer_role_once"),
        ),
        migrations.AddConstraint(
            model_name="teammembervolunteerrole",
            constraint=models.CheckConstraint(
                condition=models.Q(("role__in", ["Case Owner", "Mentor", "Tutor"])), name="teams_volunteer_role_known"
            ),
        ),
    ]
