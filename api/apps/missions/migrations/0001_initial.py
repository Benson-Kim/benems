import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("teams", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ProgrammeEvent",
            fields=[
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("archive_reason", models.CharField(blank=True, max_length=500)),
                ("id", models.UUIDField(editable=False, primary_key=True, serialize=False)),
                ("scope_kind", models.CharField(default="EVENT", editable=False, max_length=32)),
                (
                    "type",
                    models.CharField(
                        choices=[
                            ("MISSION_TRIP", "MISSION_TRIP"),
                            ("SCHOOL_VISIT", "SCHOOL_VISIT"),
                            ("RETREAT", "RETREAT"),
                            ("GND", "GND"),
                            ("GRADUATE_CHARITY", "GRADUATE_CHARITY"),
                            ("HARAMBEE", "HARAMBEE"),
                            ("OTHER", "OTHER"),
                        ],
                        max_length=32,
                    ),
                ),
                ("title", models.CharField(max_length=128)),
                ("edition", models.CharField(blank=True, max_length=64)),
                (
                    "phase",
                    models.CharField(
                        choices=[
                            ("DRAFT", "DRAFT"),
                            ("PLANNED", "PLANNED"),
                            ("CONFIRMED", "CONFIRMED"),
                            ("IN_PROGRESS", "IN_PROGRESS"),
                            ("COMPLETED", "COMPLETED"),
                            ("CANCELLED", "CANCELLED"),
                        ],
                        default="DRAFT",
                        max_length=16,
                    ),
                ),
                ("local_date", models.DateField(blank=True, null=True)),
                ("local_time", models.TimeField(blank=True, null=True)),
                ("timezone", models.CharField(blank=True, max_length=64)),
                ("venue", models.CharField(blank=True, max_length=200)),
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
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "owner",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="events_owned",
                        to="teams.teammember",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="RetreatDay",
            fields=[
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("id", models.UUIDField(editable=False, primary_key=True, serialize=False)),
                ("scope_kind", models.CharField(default="RETREAT_DAY", editable=False, max_length=32)),
                ("day_number", models.PositiveSmallIntegerField()),
                ("local_date", models.DateField(blank=True, null=True)),
                ("venue", models.CharField(blank=True, max_length=200)),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("PLANNED", "PLANNED"),
                            ("IN_PROGRESS", "IN_PROGRESS"),
                            ("COMPLETED", "COMPLETED"),
                            ("CANCELLED", "CANCELLED"),
                        ],
                        default="PLANNED",
                        max_length=16,
                    ),
                ),
                (
                    "event",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="retreat_days",
                        to="missions.programmeevent",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="RetreatSession",
            fields=[
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("id", models.UUIDField(editable=False, primary_key=True, serialize=False)),
                ("scope_kind", models.CharField(default="RETREAT_SESSION", editable=False, max_length=32)),
                ("title", models.CharField(max_length=100)),
                ("objective", models.CharField(blank=True, max_length=500)),
                ("starts_at", models.DateTimeField(blank=True, null=True)),
                ("ends_at", models.DateTimeField(blank=True, null=True)),
                (
                    "day",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="sessions", to="missions.retreatday"
                    ),
                ),
                (
                    "event",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="retreat_sessions",
                        to="missions.programmeevent",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="FacilitatorAssignment",
            fields=[
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "status",
                    models.CharField(
                        choices=[("ACTIVE", "ACTIVE"), ("RELEASED", "RELEASED")], default="ACTIVE", max_length=16
                    ),
                ),
                (
                    "assigned_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "facilitator",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="facilitations", to="teams.teammember"
                    ),
                ),
                (
                    "event",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="facilitator_assignments",
                        to="missions.programmeevent",
                    ),
                ),
                (
                    "session",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="assignments",
                        to="missions.retreatsession",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="MissionTrip",
            fields=[
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "event",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        primary_key=True,
                        related_name="mission",
                        serialize=False,
                        to="missions.programmeevent",
                    ),
                ),
                ("event_type", models.CharField(default="MISSION_TRIP", editable=False, max_length=32)),
                ("occurrence_code", models.CharField(max_length=32, unique=True)),
                ("cycle_label", models.CharField(blank=True, max_length=64)),
                ("planned_arrival", models.DateField(blank=True, null=True)),
                ("planned_departure", models.DateField(blank=True, null=True)),
                ("programme_revision", models.PositiveIntegerField(default=1)),
                (
                    "kenya_coordinator",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="teams.teammember",
                    ),
                ),
                (
                    "us_liaison",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="teams.teammember",
                    ),
                ),
            ],
        ),
        migrations.AddIndex(
            model_name="programmeevent",
            index=models.Index(fields=["created_at", "id"], name="missions_event_created_idx"),
        ),
        migrations.AddConstraint(
            model_name="programmeevent",
            constraint=models.CheckConstraint(
                condition=models.Q(("scope_kind", "EVENT")), name="missions_event_scope_kind"
            ),
        ),
        migrations.AddConstraint(
            model_name="programmeevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("phase__in", ["CANCELLED", "COMPLETED", "CONFIRMED", "DRAFT", "IN_PROGRESS", "PLANNED"]),
                    (
                        "type__in",
                        ["GND", "GRADUATE_CHARITY", "HARAMBEE", "MISSION_TRIP", "OTHER", "RETREAT", "SCHOOL_VISIT"],
                    ),
                ),
                name="missions_event_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="programmeevent",
            constraint=models.CheckConstraint(
                condition=models.Q(("title", ""), _negated=True), name="missions_event_title_present"
            ),
        ),
        migrations.AddConstraint(
            model_name="programmeevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("local_time__isnull", True), models.Q(("timezone", ""), _negated=True), _connector="OR"
                ),
                name="missions_event_time_has_zone",
            ),
        ),
        migrations.AddConstraint(
            model_name="programmeevent",
            constraint=models.UniqueConstraint(fields=("id", "type"), name="missions_event_id_type"),
        ),
        migrations.AddConstraint(
            model_name="retreatday",
            constraint=models.CheckConstraint(
                condition=models.Q(("scope_kind", "RETREAT_DAY")), name="missions_day_scope_kind"
            ),
        ),
        migrations.AddConstraint(
            model_name="retreatday",
            constraint=models.CheckConstraint(
                condition=models.Q(("day_number__gte", 1), ("day_number__lte", 3)), name="missions_day_number_in_range"
            ),
        ),
        migrations.AddConstraint(
            model_name="retreatday",
            constraint=models.CheckConstraint(
                condition=models.Q(("state__in", ["CANCELLED", "COMPLETED", "IN_PROGRESS", "PLANNED"])),
                name="missions_day_known_state",
            ),
        ),
        migrations.AddConstraint(
            model_name="retreatday",
            constraint=models.UniqueConstraint(fields=("event", "day_number"), name="missions_day_unique_number"),
        ),
        migrations.AddConstraint(
            model_name="retreatday",
            constraint=models.UniqueConstraint(fields=("id", "event"), name="missions_day_id_event"),
        ),
        migrations.AddIndex(
            model_name="retreatsession",
            index=models.Index(fields=["day", "starts_at", "id"], name="missions_session_day_idx"),
        ),
        migrations.AddConstraint(
            model_name="retreatsession",
            constraint=models.CheckConstraint(
                condition=models.Q(("scope_kind", "RETREAT_SESSION")), name="missions_session_scope_kind"
            ),
        ),
        migrations.AddConstraint(
            model_name="retreatsession",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("ends_at__isnull", True), ("starts_at__isnull", True)),
                    models.Q(
                        ("ends_at__gt", models.F("starts_at")), ("ends_at__isnull", False), ("starts_at__isnull", False)
                    ),
                    _connector="OR",
                ),
                name="missions_session_times_in_order",
            ),
        ),
        migrations.AddConstraint(
            model_name="retreatsession",
            constraint=models.UniqueConstraint(fields=("id", "event"), name="missions_session_id_event"),
        ),
        migrations.AddIndex(
            model_name="facilitatorassignment",
            index=models.Index(fields=["session", "status"], name="missions_assignment_session"),
        ),
        migrations.AddConstraint(
            model_name="facilitatorassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["ACTIVE", "RELEASED"])), name="missions_assignment_known_status"
            ),
        ),
        migrations.AddConstraint(
            model_name="facilitatorassignment",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "ACTIVE")),
                fields=("session", "facilitator"),
                name="missions_assignment_once_per_session",
            ),
        ),
        migrations.AddConstraint(
            model_name="missiontrip",
            constraint=models.CheckConstraint(
                condition=models.Q(("event_type", "MISSION_TRIP")), name="missions_trip_event_type"
            ),
        ),
        migrations.AddConstraint(
            model_name="missiontrip",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("planned_arrival__isnull", True),
                    ("planned_departure__isnull", True),
                    ("planned_departure__gte", models.F("planned_arrival")),
                    _connector="OR",
                ),
                name="missions_trip_dates_in_order",
            ),
        ),
    ]
