import django.db.models.deletion
import django.db.models.functions.text
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("beneficiaries", "0001_initial"),
        ("schools", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="beneficiary",
            name="school",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="beneficiaries", to="schools.school"
            ),
        ),
        migrations.AddField(
            model_name="beneficiary",
            name="user",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="beneficiary",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="beneficiarymergerequest",
            name="approved_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="beneficiarymergerequest",
            name="requested_by",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
            ),
        ),
        migrations.AddField(
            model_name="beneficiarymergerequest",
            name="source",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="merges_as_source",
                to="beneficiaries.beneficiary",
            ),
        ),
        migrations.AddField(
            model_name="beneficiarymergerequest",
            name="target",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="merges_as_target",
                to="beneficiaries.beneficiary",
            ),
        ),
        migrations.AddField(
            model_name="beneficiaryobservation",
            name="archived_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="beneficiaryobservation",
            name="author",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
            ),
        ),
        migrations.AddField(
            model_name="beneficiaryobservation",
            name="beneficiary",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="observations", to="beneficiaries.beneficiary"
            ),
        ),
        migrations.AddField(
            model_name="beneficiarystatushistory",
            name="beneficiary",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="status_history",
                to="beneficiaries.beneficiary",
            ),
        ),
        migrations.AddField(
            model_name="beneficiarystatushistory",
            name="changed_by",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
            ),
        ),
        migrations.AddField(
            model_name="familymember",
            name="archived_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="familymember",
            name="beneficiary",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="family_members",
                to="beneficiaries.beneficiary",
            ),
        ),
        migrations.AddField(
            model_name="familymember",
            name="created_by",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
            ),
        ),
        migrations.AddField(
            model_name="familynote",
            name="archived_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="familynote",
            name="author",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
            ),
        ),
        migrations.AddField(
            model_name="familynote",
            name="beneficiary",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="family_notes", to="beneficiaries.beneficiary"
            ),
        ),
        migrations.AddField(
            model_name="familynote",
            name="member",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="beneficiaries.familymember",
            ),
        ),
        migrations.AddIndex(
            model_name="beneficiary",
            index=models.Index(fields=["school", "status", "created_at"], name="beneficiaries_school_status"),
        ),
        migrations.AddIndex(
            model_name="beneficiary",
            index=models.Index(fields=["created_at", "id"], name="beneficiaries_created"),
        ),
        migrations.AddConstraint(
            model_name="beneficiary",
            constraint=models.UniqueConstraint(models.F("kh_code"), name="beneficiaries_unique_kh_code"),
        ),
        migrations.AddConstraint(
            model_name="beneficiary",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("kh_code", ""), _negated=True),
                    ("kh_code", django.db.models.functions.text.Upper(django.db.models.functions.text.Trim("kh_code"))),
                ),
                name="beneficiaries_kh_code_normalized",
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiary",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("full_name", ""), _negated=True),
                    ("full_name", django.db.models.functions.text.Trim("full_name")),
                ),
                name="beneficiaries_name_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiary",
            constraint=models.CheckConstraint(
                condition=models.Q(("version__gte", 1)), name="beneficiaries_version_positive"
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiary",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("stage__in", ["Secondary student", "College student", "Graduate"]),
                    (
                        "status__in",
                        [
                            "Active",
                            "On Hold",
                            "Needs Follow-up",
                            "Graduated Secondary",
                            "Awaiting Placement",
                            "Transferred",
                            "Inactive",
                        ],
                    ),
                ),
                name="beneficiaries_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiary",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("archived_at__isnull", True), ("archive_reason", "")),
                    models.Q(("archived_at__isnull", False), models.Q(("archive_reason", ""), _negated=True)),
                    _connector="OR",
                ),
                name="beneficiaries_archive_consistent",
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiary",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("merged_into__isnull", True),
                    models.Q(
                        ("archived_at__isnull", False),
                        ("user__isnull", True),
                        models.Q(("merged_into", models.F("id")), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="beneficiaries_merged_is_archived",
            ),
        ),
        migrations.AddIndex(
            model_name="beneficiarymergerequest",
            index=models.Index(fields=["status", "-created_at"], name="beneficiaries_merge_queue"),
        ),
        migrations.AddConstraint(
            model_name="beneficiarymergerequest",
            constraint=models.CheckConstraint(
                condition=models.Q(("source", models.F("target")), _negated=True),
                name="beneficiaries_merge_two_records",
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiarymergerequest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("approved_by__isnull", True),
                    models.Q(("approved_by", models.F("requested_by")), _negated=True),
                    _connector="OR",
                ),
                name="beneficiaries_merge_no_self_approval",
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiarymergerequest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("approved_by__isnull", True), ("decided_at__isnull", True), ("status", "pending")),
                    models.Q(("approved_by__isnull", True), ("decided_at__isnull", False), ("status", "lapsed")),
                    models.Q(
                        ("approved_by__isnull", False),
                        ("decided_at__isnull", False),
                        ("status__in", ["approved", "rejected"]),
                    ),
                    _connector="OR",
                ),
                name="beneficiaries_merge_decision_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiarymergerequest",
            constraint=models.CheckConstraint(
                condition=models.Q(("reason", ""), _negated=True), name="beneficiaries_merge_has_reason"
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiarymergerequest",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "pending")), fields=("source",), name="beneficiaries_merge_one_pending"
            ),
        ),
        migrations.AddIndex(
            model_name="beneficiaryobservation",
            index=models.Index(fields=["beneficiary", "-created_at"], name="beneficiaries_observed_recent"),
        ),
        migrations.AddIndex(
            model_name="beneficiaryobservation",
            index=models.Index(fields=["academic_record_id"], name="beneficiaries_observed_term"),
        ),
        migrations.AddConstraint(
            model_name="beneficiaryobservation",
            constraint=models.CheckConstraint(
                condition=models.Q(("title", ""), _negated=True), name="beneficiaries_observation_titled"
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiaryobservation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("tone__in", ["positive", "needs-attention", "neutral"]),
                    ("audience__in", ["teachers", "staff", "guardian"]),
                ),
                name="beneficiaries_observation_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiaryobservation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("archived_at__isnull", True), ("archive_reason", "")),
                    models.Q(("archived_at__isnull", False), models.Q(("archive_reason", ""), _negated=True)),
                    _connector="OR",
                ),
                name="beneficiaries_observation_archive_ok",
            ),
        ),
        migrations.AddIndex(
            model_name="beneficiarystatushistory",
            index=models.Index(fields=["beneficiary", "-created_at"], name="beneficiaries_history_recent"),
        ),
        migrations.AddConstraint(
            model_name="beneficiarystatushistory",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "from_status__in",
                        [
                            "",
                            "Active",
                            "On Hold",
                            "Needs Follow-up",
                            "Graduated Secondary",
                            "Awaiting Placement",
                            "Transferred",
                            "Inactive",
                        ],
                    ),
                    (
                        "to_status__in",
                        [
                            "Active",
                            "On Hold",
                            "Needs Follow-up",
                            "Graduated Secondary",
                            "Awaiting Placement",
                            "Transferred",
                            "Inactive",
                        ],
                    ),
                ),
                name="beneficiaries_history_known_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiarystatushistory",
            constraint=models.CheckConstraint(
                condition=models.Q(("from_status", models.F("to_status")), _negated=True),
                name="beneficiaries_history_is_a_change",
            ),
        ),
        migrations.AddIndex(
            model_name="familymember",
            index=models.Index(fields=["beneficiary", "-created_at"], name="beneficiaries_family_recent"),
        ),
        migrations.AddConstraint(
            model_name="familymember",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("full_name", ""), _negated=True), models.Q(("relationship", ""), _negated=True)
                ),
                name="beneficiaries_family_named",
            ),
        ),
        migrations.AddConstraint(
            model_name="familymember",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("archived_at__isnull", True), ("archive_reason", "")),
                    models.Q(("archived_at__isnull", False), models.Q(("archive_reason", ""), _negated=True)),
                    _connector="OR",
                ),
                name="beneficiaries_family_archive_consistent",
            ),
        ),
        migrations.AddConstraint(
            model_name="familymember",
            constraint=models.CheckConstraint(
                condition=models.Q(("is_primary_contact", False), ("archived_at__isnull", True), _connector="OR"),
                name="beneficiaries_family_primary_is_active",
            ),
        ),
        migrations.AddConstraint(
            model_name="familymember",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_primary_contact", True)),
                fields=("beneficiary",),
                name="beneficiaries_family_one_primary",
            ),
        ),
        migrations.AddIndex(
            model_name="familynote",
            index=models.Index(fields=["beneficiary", "-created_at"], name="beneficiaries_note_recent"),
        ),
        migrations.AddConstraint(
            model_name="familynote",
            constraint=models.CheckConstraint(
                condition=models.Q(("body", ""), _negated=True), name="beneficiaries_note_has_text"
            ),
        ),
        migrations.AddConstraint(
            model_name="familynote",
            constraint=models.CheckConstraint(
                condition=models.Q(("audience__in", ["school_staff", "all_staff", "private"])),
                name="beneficiaries_note_known_audience",
            ),
        ),
        migrations.AddConstraint(
            model_name="familynote",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("archived_at__isnull", True), ("archive_reason", "")),
                    models.Q(("archived_at__isnull", False), models.Q(("archive_reason", ""), _negated=True)),
                    _connector="OR",
                ),
                name="beneficiaries_note_archive_consistent",
            ),
        ),
    ]
