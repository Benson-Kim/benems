import datetime
import uuid

import django.db.models.deletion
import django.db.models.expressions
import django.db.models.functions.text
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("schools", "0002_row_access"),
        ("teams", "0003_members_keep_their_account"),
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
                            ("MISSION_TRIP", "Mission trip"),
                            ("SCHOOL_VISIT", "School visit"),
                            ("RETREAT", "Retreat"),
                            ("GND", "Gnd"),
                            ("GRADUATE_CHARITY", "Graduate charity"),
                            ("HARAMBEE", "Harambee"),
                            ("OTHER", "Other"),
                        ],
                        max_length=32,
                    ),
                ),
                ("title", models.CharField(max_length=96)),
                ("edition", models.CharField(blank=True, default="", max_length=64)),
                (
                    "phase",
                    models.CharField(
                        choices=[
                            ("DRAFT", "Draft"),
                            ("PLANNED", "Planned"),
                            ("CONFIRMED", "Confirmed"),
                            ("IN_PROGRESS", "In progress"),
                            ("COMPLETED", "Completed"),
                            ("CANCELLED", "Cancelled"),
                        ],
                        default="DRAFT",
                        max_length=32,
                    ),
                ),
                ("starts_on", models.DateField(blank=True, null=True)),
                ("ends_on", models.DateField(blank=True, null=True)),
                ("local_time", models.TimeField(blank=True, null=True)),
                ("time_zone", models.CharField(default="Africa/Nairobi", max_length=64)),
                ("venue", models.CharField(blank=True, default="", max_length=200)),
                ("actual_date", models.DateField(blank=True, null=True)),
                ("outcome", models.CharField(blank=True, default="", max_length=1000)),
                ("programme_revision", models.PositiveIntegerField(default=1)),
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
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "owner",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="teams.teammember",
                    ),
                ),
                (
                    "parent_event",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="children",
                        to="missions.programmeevent",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="LogisticsItem",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "category",
                    models.CharField(
                        choices=[
                            ("TRANSPORT", "Transport"),
                            ("VENUE", "Venue"),
                            ("MEALS", "Meals"),
                            ("MATERIALS", "Materials"),
                            ("OTHER", "Other"),
                        ],
                        max_length=32,
                    ),
                ),
                ("label", models.CharField(max_length=120)),
                ("required_quantity", models.PositiveIntegerField(blank=True, null=True)),
                ("confirmed_quantity", models.PositiveIntegerField(blank=True, null=True)),
                ("unit", models.CharField(blank=True, default="", max_length=32)),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("DRAFT", "Draft"),
                            ("REQUESTED", "Requested"),
                            ("CONFIRMED", "Confirmed"),
                            ("CANCELLED", "Cancelled"),
                        ],
                        default="DRAFT",
                        max_length=32,
                    ),
                ),
                (
                    "responsible",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="teams.teammember",
                    ),
                ),
                (
                    "event",
                    models.ForeignKey(
                        editable=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="logistics",
                        to="missions.programmeevent",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="EventParticipation",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "group",
                    models.CharField(
                        choices=[
                            ("US_BOARD", "Us board"),
                            ("GRAD_LEADER", "Grad leader"),
                            ("GRADUATE_ATTENDEE", "Graduate attendee"),
                            ("OTHER_ADULT", "Other adult"),
                        ],
                        max_length=32,
                    ),
                ),
                (
                    "rsvp",
                    models.CharField(
                        choices=[
                            ("NOT_CONTACTED", "Not contacted"),
                            ("INVITED", "Invited"),
                            ("CONFIRMED", "Confirmed"),
                            ("DECLINED", "Declined"),
                            ("UNKNOWN", "Unknown"),
                        ],
                        default="NOT_CONTACTED",
                        max_length=32,
                    ),
                ),
                (
                    "attendance",
                    models.CharField(
                        choices=[
                            ("NOT_RECORDED", "Not recorded"),
                            ("ATTENDED", "Attended"),
                            ("ABSENT", "Absent"),
                            ("EXCUSED", "Excused"),
                        ],
                        default="NOT_RECORDED",
                        max_length=32,
                    ),
                ),
                (
                    "member",
                    models.ForeignKey(
                        editable=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="teams.teammember",
                    ),
                ),
                (
                    "event",
                    models.ForeignKey(
                        editable=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="participations",
                        to="missions.programmeevent",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="OperationsPackTicket",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("purpose", models.CharField(max_length=300)),
                ("programme_revision", models.PositiveIntegerField()),
                ("snapshot_json", models.JSONField(default=dict)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("expires_at", models.DateTimeField()),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                ("download_count", models.PositiveIntegerField(default=0)),
                (
                    "event",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="packs", to="missions.programmeevent"
                    ),
                ),
                (
                    "requested_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="PlanApproval",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "category",
                    models.CharField(
                        choices=[
                            ("OPERATIONS", "Operations"),
                            ("SCHOOL_PERMISSION", "School permission"),
                            ("SAFEGUARDING", "Safeguarding"),
                        ],
                        max_length=32,
                    ),
                ),
                (
                    "outcome",
                    models.CharField(
                        choices=[("APPROVED", "Approved"), ("REJECTED", "Rejected"), ("WITHDRAWN", "Withdrawn")],
                        max_length=32,
                    ),
                ),
                ("programme_revision", models.PositiveIntegerField()),
                ("programme_digest", models.CharField(max_length=64)),
                ("decided_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "decided_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "event",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="approvals",
                        to="missions.programmeevent",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="ProgrammeReminderIntent",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "kind",
                    models.CharField(
                        choices=[("ARRIVAL", "Arrival"), ("SCHOOL_VISIT", "School visit"), ("RETREAT", "Retreat")],
                        max_length=32,
                    ),
                ),
                ("subject_id", models.UUIDField()),
                ("programme_revision", models.PositiveIntegerField()),
                ("due_at", models.DateTimeField()),
                (
                    "status",
                    models.CharField(
                        choices=[("PENDING", "Pending"), ("QUEUED", "Queued"), ("SUPPRESSED", "Suppressed")],
                        default="PENDING",
                        max_length=32,
                    ),
                ),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("settled_at", models.DateTimeField(blank=True, null=True)),
                (
                    "event",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="reminders",
                        to="missions.programmeevent",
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
                ("day_number", models.PositiveSmallIntegerField(editable=False)),
                ("local_date", models.DateField(blank=True, null=True)),
                ("venue", models.CharField(blank=True, default="", max_length=200)),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("PLANNED", "Planned"),
                            ("IN_PROGRESS", "In progress"),
                            ("COMPLETED", "Completed"),
                            ("CANCELLED", "Cancelled"),
                        ],
                        default="PLANNED",
                        max_length=32,
                    ),
                ),
                (
                    "retreat",
                    models.ForeignKey(
                        editable=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="days",
                        to="missions.programmeevent",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="RetreatDayAttendance",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "attendance",
                    models.CharField(
                        choices=[
                            ("NOT_RECORDED", "Not recorded"),
                            ("ATTENDED", "Attended"),
                            ("ABSENT", "Absent"),
                            ("EXCUSED", "Excused"),
                        ],
                        default="NOT_RECORDED",
                        max_length=32,
                    ),
                ),
                (
                    "day",
                    models.ForeignKey(
                        editable=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="attendance",
                        to="missions.retreatday",
                    ),
                ),
                (
                    "participation",
                    models.ForeignKey(
                        editable=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="day_attendance",
                        to="missions.eventparticipation",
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
                ("title", models.CharField(max_length=96)),
                ("objective", models.CharField(blank=True, default="", max_length=500)),
                ("start_time", models.TimeField(blank=True, null=True)),
                ("end_time", models.TimeField(blank=True, null=True)),
                (
                    "state",
                    models.CharField(
                        choices=[("PLANNED", "Planned"), ("CANCELLED", "Cancelled")], default="PLANNED", max_length=32
                    ),
                ),
                (
                    "day",
                    models.ForeignKey(
                        editable=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="sessions",
                        to="missions.retreatday",
                    ),
                ),
                (
                    "owner",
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
        migrations.CreateModel(
            name="ScheduleChange",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("programme_revision", models.PositiveIntegerField()),
                (
                    "subject_kind",
                    models.CharField(
                        choices=[
                            ("EVENT", "Event"),
                            ("RETREAT_DAY", "Retreat day"),
                            ("RETREAT_SESSION", "Retreat session"),
                        ],
                        max_length=32,
                    ),
                ),
                ("subject_id", models.UUIDField()),
                (
                    "field",
                    models.CharField(
                        choices=[
                            ("STARTS_ON", "Starts on"),
                            ("ENDS_ON", "Ends on"),
                            ("LOCAL_DATE", "Local date"),
                            ("START_TIME", "Start time"),
                            ("END_TIME", "End time"),
                            ("PHASE", "Phase"),
                        ],
                        max_length=32,
                    ),
                ),
                ("from_value", models.CharField(blank=True, default="", max_length=32)),
                ("to_value", models.CharField(blank=True, default="", max_length=32)),
                ("changed_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "changed_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "event",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="schedule_changes",
                        to="missions.programmeevent",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="SchoolCohortDayCount",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("planned_count", models.PositiveIntegerField(blank=True, null=True)),
                ("actual_count", models.PositiveIntegerField(blank=True, null=True)),
                ("roster_reference", models.CharField(blank=True, default="", max_length=16)),
                (
                    "custodian",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="teams.teammember",
                    ),
                ),
                (
                    "day",
                    models.ForeignKey(
                        editable=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="school_counts",
                        to="missions.retreatday",
                    ),
                ),
                (
                    "school",
                    models.ForeignKey(
                        editable=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="schools.school",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="VolunteerAssignment",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "role",
                    models.CharField(
                        choices=[
                            ("TRIP_MEMBER", "Trip member"),
                            ("FACILITATOR", "Facilitator"),
                            ("DRIVER", "Driver"),
                            ("COORDINATOR", "Coordinator"),
                            ("SUPPORT", "Support"),
                        ],
                        max_length=32,
                    ),
                ),
                ("exclusive", models.BooleanField(default=True)),
                (
                    "status",
                    models.CharField(
                        choices=[("PROPOSED", "Proposed"), ("CONFIRMED", "Confirmed"), ("RELEASED", "Released")],
                        default="PROPOSED",
                        max_length=32,
                    ),
                ),
                ("starts_at", models.DateTimeField()),
                ("ends_at", models.DateTimeField()),
                ("buffer_before", models.PositiveSmallIntegerField(default=30)),
                ("buffer_after", models.PositiveSmallIntegerField(default=30)),
                (
                    "day",
                    models.ForeignKey(
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="assignments",
                        to="missions.retreatday",
                    ),
                ),
                (
                    "event",
                    models.ForeignKey(
                        editable=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="assignments",
                        to="missions.programmeevent",
                    ),
                ),
                (
                    "member",
                    models.ForeignKey(
                        editable=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="teams.teammember",
                    ),
                ),
                (
                    "session",
                    models.ForeignKey(
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="assignments",
                        to="missions.retreatsession",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="MissionTripProfile",
            fields=[
                (
                    "event",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        primary_key=True,
                        related_name="trip",
                        serialize=False,
                        to="missions.programmeevent",
                    ),
                ),
                ("occurrence_code", models.CharField(max_length=24, unique=True)),
                ("cycle_label", models.CharField(max_length=64)),
                ("cycle_year", models.PositiveSmallIntegerField(unique=True)),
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
        migrations.CreateModel(
            name="SchoolVisitProfile",
            fields=[
                (
                    "event",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        primary_key=True,
                        related_name="visit",
                        serialize=False,
                        to="missions.programmeevent",
                    ),
                ),
                (
                    "confirmation",
                    models.CharField(
                        choices=[("PENDING", "Pending"), ("CONFIRMED", "Confirmed"), ("DECLINED", "Declined")],
                        default="PENDING",
                        max_length=32,
                    ),
                ),
                ("confirmation_reference", models.CharField(blank=True, default="", max_length=64)),
                ("planned_count", models.PositiveIntegerField(blank=True, null=True)),
                ("actual_count", models.PositiveIntegerField(blank=True, null=True)),
                (
                    "contact_member",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="teams.teammember",
                    ),
                ),
                (
                    "school",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to="schools.school"
                    ),
                ),
            ],
        ),
        migrations.AddIndex(
            model_name="programmeevent",
            index=models.Index(fields=["-created_at", "-id"], name="missions_event_newest_idx"),
        ),
        migrations.AddIndex(
            model_name="programmeevent",
            index=models.Index(fields=["parent_event", "type"], name="missions_event_parent_idx"),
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
                    (
                        "type__in",
                        ["GND", "GRADUATE_CHARITY", "HARAMBEE", "MISSION_TRIP", "OTHER", "RETREAT", "SCHOOL_VISIT"],
                    )
                ),
                name="missions_event_known_type",
            ),
        ),
        migrations.AddConstraint(
            model_name="programmeevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("phase__in", ["CANCELLED", "COMPLETED", "CONFIRMED", "DRAFT", "IN_PROGRESS", "PLANNED"])
                ),
                name="missions_event_known_phase",
            ),
        ),
        migrations.AddConstraint(
            model_name="programmeevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        models.Q(("type__in", ["RETREAT", "SCHOOL_VISIT"]), _negated=True),
                        ("parent_event__isnull", False),
                        _connector="OR",
                    ),
                    models.Q(
                        models.Q(("type", "MISSION_TRIP"), _negated=True),
                        ("parent_event__isnull", True),
                        _connector="OR",
                    ),
                ),
                name="missions_event_type_fits_place",
            ),
        ),
        migrations.AddConstraint(
            model_name="programmeevent",
            constraint=models.CheckConstraint(
                condition=models.Q(("parent_event", models.F("id")), _negated=True),
                name="missions_event_not_own_parent",
            ),
        ),
        migrations.AddConstraint(
            model_name="programmeevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("title", ""), _negated=True), ("title", django.db.models.functions.text.Trim("title"))
                ),
                name="missions_event_title_present_and_trimmed",
            ),
        ),
        migrations.AddConstraint(
            model_name="programmeevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("ends_on__isnull", True),
                    models.Q(("ends_on__gte", models.F("starts_on")), ("starts_on__isnull", False)),
                    _connector="OR",
                ),
                name="missions_event_dates_in_order",
            ),
        ),
        migrations.AddConstraint(
            model_name="programmeevent",
            constraint=models.CheckConstraint(
                condition=models.Q(("programme_revision__gte", 1), ("version__gte", 1)),
                name="missions_event_versions_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="programmeevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("archived_at__isnull", True), ("archive_reason", "")),
                    models.Q(("archived_at__isnull", False), models.Q(("archive_reason", ""), _negated=True)),
                    _connector="OR",
                ),
                name="missions_event_archive_consistent",
            ),
        ),
        migrations.AddConstraint(
            model_name="programmeevent",
            constraint=models.UniqueConstraint(
                condition=models.Q(("type", "RETREAT")), fields=("parent_event",), name="missions_event_one_retreat"
            ),
        ),
        migrations.AddIndex(
            model_name="logisticsitem",
            index=models.Index(fields=["event", "category", "id"], name="missions_logistics_event_idx"),
        ),
        migrations.AddConstraint(
            model_name="logisticsitem",
            constraint=models.CheckConstraint(
                condition=models.Q(("category__in", ["MATERIALS", "MEALS", "OTHER", "TRANSPORT", "VENUE"])),
                name="missions_logistics_known_category",
            ),
        ),
        migrations.AddConstraint(
            model_name="logisticsitem",
            constraint=models.CheckConstraint(
                condition=models.Q(("state__in", ["CANCELLED", "CONFIRMED", "DRAFT", "REQUESTED"])),
                name="missions_logistics_known_state",
            ),
        ),
        migrations.AddConstraint(
            model_name="logisticsitem",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("label", ""), _negated=True), ("label", django.db.models.functions.text.Trim("label"))
                ),
                name="missions_logistics_label_present_and_trimmed",
            ),
        ),
        migrations.AddConstraint(
            model_name="logisticsitem",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("required_quantity__isnull", True), ("required_quantity__lte", 5000), _connector="OR"),
                    models.Q(("confirmed_quantity__isnull", True), ("confirmed_quantity__lte", 5000), _connector="OR"),
                ),
                name="missions_logistics_plausible_quantities",
            ),
        ),
        migrations.AddConstraint(
            model_name="eventparticipation",
            constraint=models.UniqueConstraint(fields=("event", "member"), name="missions_participation_once"),
        ),
        migrations.AddConstraint(
            model_name="eventparticipation",
            constraint=models.CheckConstraint(
                condition=models.Q(("group__in", ["GRADUATE_ATTENDEE", "GRAD_LEADER", "OTHER_ADULT", "US_BOARD"])),
                name="missions_participation_known_group",
            ),
        ),
        migrations.AddConstraint(
            model_name="eventparticipation",
            constraint=models.CheckConstraint(
                condition=models.Q(("rsvp__in", ["CONFIRMED", "DECLINED", "INVITED", "NOT_CONTACTED", "UNKNOWN"])),
                name="missions_participation_known_rsvp",
            ),
        ),
        migrations.AddConstraint(
            model_name="eventparticipation",
            constraint=models.CheckConstraint(
                condition=models.Q(("attendance__in", ["ABSENT", "ATTENDED", "EXCUSED", "NOT_RECORDED"])),
                name="missions_participation_known_attendance",
            ),
        ),
        migrations.AddIndex(
            model_name="operationspackticket",
            index=models.Index(fields=["event", "requested_by", "-created_at"], name="missions_pack_requester_idx"),
        ),
        migrations.AddConstraint(
            model_name="operationspackticket",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("expires_at__gt", models.F("created_at")),
                    (
                        "expires_at__lte",
                        django.db.models.expressions.CombinedExpression(
                            models.F("created_at"), "+", models.Value(datetime.timedelta(days=1))
                        ),
                    ),
                ),
                name="missions_pack_expires_within_a_day",
            ),
        ),
        migrations.AddConstraint(
            model_name="operationspackticket",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("revoked_at__isnull", False), models.Q(("snapshot_json", {}), _negated=True), _connector="OR"
                ),
                name="missions_pack_emptied_when_revoked",
            ),
        ),
        migrations.AddIndex(
            model_name="planapproval",
            index=models.Index(fields=["event", "-decided_at", "-id"], name="missions_approval_latest_idx"),
        ),
        migrations.AddConstraint(
            model_name="planapproval",
            constraint=models.CheckConstraint(
                condition=models.Q(("category__in", ["OPERATIONS", "SAFEGUARDING", "SCHOOL_PERMISSION"])),
                name="missions_approval_known_kind",
            ),
        ),
        migrations.AddConstraint(
            model_name="planapproval",
            constraint=models.CheckConstraint(
                condition=models.Q(("outcome__in", ["APPROVED", "REJECTED", "WITHDRAWN"])),
                name="missions_approval_known_outcome",
            ),
        ),
        migrations.AddConstraint(
            model_name="planapproval",
            constraint=models.CheckConstraint(
                condition=models.Q(("programme_digest__regex", "^[0-9a-f]{64}$")),
                name="missions_approval_digest_format",
            ),
        ),
        migrations.AddIndex(
            model_name="programmereminderintent",
            index=models.Index(
                condition=models.Q(("status", "PENDING")), fields=["due_at", "id"], name="missions_reminder_due_idx"
            ),
        ),
        migrations.AddConstraint(
            model_name="programmereminderintent",
            constraint=models.UniqueConstraint(
                fields=("event", "kind", "subject_id", "programme_revision"), name="missions_reminder_once"
            ),
        ),
        migrations.AddConstraint(
            model_name="programmereminderintent",
            constraint=models.CheckConstraint(
                condition=models.Q(("kind__in", ["ARRIVAL", "RETREAT", "SCHOOL_VISIT"])),
                name="missions_reminder_known_kind",
            ),
        ),
        migrations.AddConstraint(
            model_name="programmereminderintent",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["PENDING", "QUEUED", "SUPPRESSED"])),
                name="missions_reminder_known_status",
            ),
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
            constraint=models.UniqueConstraint(fields=("retreat", "day_number"), name="missions_day_unique_number"),
        ),
        migrations.AddConstraint(
            model_name="retreatdayattendance",
            constraint=models.UniqueConstraint(fields=("day", "participation"), name="missions_day_attendance_once"),
        ),
        migrations.AddConstraint(
            model_name="retreatdayattendance",
            constraint=models.CheckConstraint(
                condition=models.Q(("attendance__in", ["ABSENT", "ATTENDED", "EXCUSED", "NOT_RECORDED"])),
                name="missions_day_attendance_known",
            ),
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
                    models.Q(("title", ""), _negated=True), ("title", django.db.models.functions.text.Trim("title"))
                ),
                name="missions_session_title_present_and_trimmed",
            ),
        ),
        migrations.AddConstraint(
            model_name="retreatsession",
            constraint=models.CheckConstraint(
                condition=models.Q(("state__in", ["CANCELLED", "PLANNED"])), name="missions_session_known_state"
            ),
        ),
        migrations.AddConstraint(
            model_name="retreatsession",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("end_time__isnull", True), ("start_time__isnull", True)),
                    models.Q(
                        ("end_time__gt", models.F("start_time")),
                        ("end_time__isnull", False),
                        ("start_time__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="missions_session_times_in_order",
            ),
        ),
        migrations.AddIndex(
            model_name="schedulechange",
            index=models.Index(fields=["event", "-changed_at", "-id"], name="missions_schedule_latest_idx"),
        ),
        migrations.AddConstraint(
            model_name="schedulechange",
            constraint=models.CheckConstraint(
                condition=models.Q(("subject_kind__in", ["EVENT", "RETREAT_DAY", "RETREAT_SESSION"])),
                name="missions_schedule_known_subject",
            ),
        ),
        migrations.AddConstraint(
            model_name="schedulechange",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("field__in", ["ENDS_ON", "END_TIME", "LOCAL_DATE", "PHASE", "STARTS_ON", "START_TIME"])
                ),
                name="missions_schedule_known_field",
            ),
        ),
        migrations.AddConstraint(
            model_name="schoolcohortdaycount",
            constraint=models.UniqueConstraint(fields=("day", "school"), name="missions_cohort_once_a_day"),
        ),
        migrations.AddConstraint(
            model_name="schoolcohortdaycount",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("planned_count__isnull", True), ("planned_count__lte", 5000), _connector="OR"),
                    models.Q(("actual_count__isnull", True), ("actual_count__lte", 5000), _connector="OR"),
                ),
                name="missions_cohort_plausible_counts",
            ),
        ),
        migrations.AddConstraint(
            model_name="schoolcohortdaycount",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("roster_reference", ""),
                    ("roster_reference__regex", "^RST-[0-9]{2}([0-9]{2})?-[A-Z0-9]{1,6}$"),
                    _connector="OR",
                ),
                name="missions_cohort_roster_reference_format",
            ),
        ),
        migrations.AddIndex(
            model_name="volunteerassignment",
            index=models.Index(fields=["member", "status"], name="missions_assignment_member_idx"),
        ),
        migrations.AddConstraint(
            model_name="volunteerassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(("role__in", ["COORDINATOR", "DRIVER", "FACILITATOR", "SUPPORT", "TRIP_MEMBER"])),
                name="missions_assignment_known_role",
            ),
        ),
        migrations.AddConstraint(
            model_name="volunteerassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["CONFIRMED", "PROPOSED", "RELEASED"])),
                name="missions_assignment_known_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="volunteerassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(("ends_at__gt", models.F("starts_at"))), name="missions_assignment_in_order"
            ),
        ),
        migrations.AddConstraint(
            model_name="volunteerassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(("buffer_after__lte", 240), ("buffer_before__lte", 240)),
                name="missions_assignment_plausible_buffers",
            ),
        ),
        migrations.AddConstraint(
            model_name="volunteerassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(("session__isnull", True), ("day__isnull", False), _connector="OR"),
                name="missions_assignment_session_has_day",
            ),
        ),
        migrations.AddConstraint(
            model_name="missiontripprofile",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("cycle_label", ""), _negated=True),
                    ("cycle_label", django.db.models.functions.text.Trim("cycle_label")),
                ),
                name="missions_trip_cycle_present_and_trimmed",
            ),
        ),
        migrations.AddConstraint(
            model_name="missiontripprofile",
            constraint=models.CheckConstraint(
                condition=models.Q(("cycle_year__gte", 2000), ("cycle_year__lte", 2100)),
                name="missions_trip_plausible_year",
            ),
        ),
        migrations.AddConstraint(
            model_name="schoolvisitprofile",
            constraint=models.CheckConstraint(
                condition=models.Q(("confirmation__in", ["CONFIRMED", "DECLINED", "PENDING"])),
                name="missions_visit_known_confirmation",
            ),
        ),
        migrations.AddConstraint(
            model_name="schoolvisitprofile",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("planned_count__isnull", True), ("planned_count__lte", 5000), _connector="OR"),
                    models.Q(("actual_count__isnull", True), ("actual_count__lte", 5000), _connector="OR"),
                ),
                name="missions_visit_plausible_counts",
            ),
        ),
    ]
