import uuid

import django.db.models.deletion
import django.db.models.functions.text
import django.db.models.lookups
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("beneficiaries", "0004_owner_read"),
        ("documents", "0006_committee_and_partner_scopes"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="QuestionBankItem",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("archive_reason", models.CharField(blank=True, max_length=500)),
                (
                    "scope_type",
                    models.CharField(
                        choices=[
                            ("ORGANIZATION", "Organization"),
                            ("EVENT", "Event"),
                            ("SCHOOL", "School"),
                            ("RETREAT_DAY", "Retreat day"),
                            ("RETREAT_SESSION", "Retreat session"),
                            ("GRADUATE", "Graduate"),
                            ("COMMITTEE", "Committee"),
                            ("DONOR_PARTNER", "Donor partner"),
                        ],
                        default="ORGANIZATION",
                        max_length=32,
                    ),
                ),
                ("scope_id", models.UUIDField(blank=True, null=True)),
                ("name", models.CharField(max_length=200)),
                ("kind", models.CharField(max_length=32)),
                ("latest_number", models.PositiveIntegerField(default=1)),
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
            ],
        ),
        migrations.CreateModel(
            name="QuestionBankItemVersion",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("number", models.PositiveIntegerField()),
                ("question", models.JSONField()),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "item",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="versions",
                        to="surveys.questionbankitem",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="SurveyCampaign",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "scope_type",
                    models.CharField(
                        choices=[
                            ("ORGANIZATION", "Organization"),
                            ("EVENT", "Event"),
                            ("SCHOOL", "School"),
                            ("RETREAT_DAY", "Retreat day"),
                            ("RETREAT_SESSION", "Retreat session"),
                            ("GRADUATE", "Graduate"),
                            ("COMMITTEE", "Committee"),
                            ("DONOR_PARTNER", "Donor partner"),
                        ],
                        default="ORGANIZATION",
                        max_length=32,
                    ),
                ),
                ("scope_id", models.UUIDField(blank=True, null=True)),
                ("title", models.CharField(max_length=200)),
                ("template_version", models.PositiveIntegerField()),
                (
                    "mode",
                    models.CharField(choices=[("identified", "Identified"), ("anonymous", "Anonymous")], max_length=16),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[("draft", "Draft"), ("open", "Open"), ("closed", "Closed")],
                        default="draft",
                        max_length=16,
                    ),
                ),
                ("min_k_anonymity", models.PositiveSmallIntegerField(default=5)),
                ("allows_free_text", models.BooleanField(default=False)),
                ("opens_at", models.DateTimeField(blank=True, null=True)),
                ("closes_on", models.DateField()),
                ("closed_at", models.DateTimeField(blank=True, null=True)),
                ("eligible_count", models.PositiveIntegerField(default=0)),
                ("submitted_count", models.PositiveIntegerField(blank=True, null=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="SurveyAssignment",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("template_version", models.PositiveIntegerField()),
                (
                    "mode",
                    models.CharField(choices=[("identified", "Identified"), ("anonymous", "Anonymous")], max_length=16),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[("assigned", "Assigned"), ("completed", "Completed"), ("withdrawn", "Withdrawn")],
                        default="assigned",
                        max_length=16,
                    ),
                ),
                ("completed_on", models.DateField(blank=True, null=True)),
                (
                    "beneficiary",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="survey_assignments",
                        to="beneficiaries.beneficiary",
                    ),
                ),
                (
                    "campaign",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="assignments",
                        to="surveys.surveycampaign",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="SurveyAnonymousResponse",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("mode", models.CharField(default="anonymous", editable=False, max_length=16)),
                ("bucket_date", models.DateField()),
                ("structured_answers_json", models.JSONField(default=dict)),
                ("scrubbed_text_answers_json", models.JSONField(default=dict)),
                (
                    "campaign",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="anonymous_responses",
                        to="surveys.surveycampaign",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="SurveyDraft",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("sealed_answers", models.TextField()),
                ("expires_on", models.DateField()),
                (
                    "assignment",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT, related_name="draft", to="surveys.surveyassignment"
                    ),
                ),
                (
                    "beneficiary",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to="beneficiaries.beneficiary"
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="SurveyInstrument",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "scope_type",
                    models.CharField(
                        choices=[
                            ("ORGANIZATION", "Organization"),
                            ("EVENT", "Event"),
                            ("SCHOOL", "School"),
                            ("RETREAT_DAY", "Retreat day"),
                            ("RETREAT_SESSION", "Retreat session"),
                            ("GRADUATE", "Graduate"),
                            ("COMMITTEE", "Committee"),
                            ("DONOR_PARTNER", "Donor partner"),
                        ],
                        default="ORGANIZATION",
                        max_length=32,
                    ),
                ),
                ("scope_id", models.UUIDField(blank=True, null=True)),
                ("code", models.CharField(max_length=32)),
                ("title", models.CharField(max_length=200)),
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
            ],
        ),
        migrations.AddField(
            model_name="surveycampaign",
            name="instrument",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="campaigns", to="surveys.surveyinstrument"
            ),
        ),
        migrations.AddField(
            model_name="surveyassignment",
            name="instrument",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="+", to="surveys.surveyinstrument"
            ),
        ),
        migrations.CreateModel(
            name="SurveyInstrumentVersion",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("template_version", models.PositiveIntegerField()),
                (
                    "status",
                    models.CharField(
                        choices=[("draft", "Draft"), ("published", "Published"), ("retired", "Retired")],
                        default="draft",
                        max_length=16,
                    ),
                ),
                ("title", models.CharField(max_length=200)),
                ("question_count", models.PositiveSmallIntegerField(default=0)),
                ("definition", models.JSONField()),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("retired_at", models.DateTimeField(blank=True, null=True)),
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
                    "instrument",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="versions",
                        to="surveys.surveyinstrument",
                    ),
                ),
                (
                    "published_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "retired_by",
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
            name="SurveySubmission",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("template_version", models.PositiveIntegerField()),
                ("mode", models.CharField(default="identified", editable=False, max_length=16)),
                ("structured_answers_json", models.JSONField(default=dict)),
                ("sealed_text_answers_json", models.JSONField(default=dict)),
                ("submitted_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "assignment",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="submission",
                        to="surveys.surveyassignment",
                    ),
                ),
                (
                    "beneficiary",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="survey_submissions",
                        to="beneficiaries.beneficiary",
                    ),
                ),
                (
                    "campaign",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="submissions",
                        to="surveys.surveycampaign",
                    ),
                ),
                (
                    "instrument",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to="surveys.surveyinstrument"
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="SurveyStaffNote",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("body", models.TextField(max_length=4000)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "author",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "submission",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="staff_notes",
                        to="surveys.surveysubmission",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="SurveyDocumentLink",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("question_id", models.CharField(max_length=32)),
                (
                    "document",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE, related_name="+", to="documents.document"
                    ),
                ),
                (
                    "submission",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="files", to="surveys.surveysubmission"
                    ),
                ),
            ],
        ),
        migrations.AddIndex(
            model_name="questionbankitem",
            index=models.Index(fields=["name", "id"], name="surveys_bankitem_by_name"),
        ),
        migrations.AddConstraint(
            model_name="questionbankitem",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("scope_id__isnull", True), ("scope_type", "ORGANIZATION")),
                    models.Q(
                        (
                            "scope_type__in",
                            [
                                "COMMITTEE",
                                "DONOR_PARTNER",
                                "EVENT",
                                "GRADUATE",
                                "RETREAT_DAY",
                                "RETREAT_SESSION",
                                "SCHOOL",
                            ],
                        ),
                        ("scope_id__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="surveys_bankitem_scope_registered",
            ),
        ),
        migrations.AddConstraint(
            model_name="questionbankitem",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        django.db.models.lookups.Exact(django.db.models.functions.text.Trim("name"), models.Value("")),
                        _negated=True,
                    ),
                    models.Q(
                        django.db.models.lookups.Exact(django.db.models.functions.text.Trim("kind"), models.Value("")),
                        _negated=True,
                    ),
                ),
                name="surveys_bankitem_named",
            ),
        ),
        migrations.AddConstraint(
            model_name="questionbankitem",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("archived_at__isnull", True), ("archive_reason", "")),
                    models.Q(("archived_at__isnull", False), models.Q(("archive_reason", ""), _negated=True)),
                    _connector="OR",
                ),
                name="surveys_bankitem_archive_state",
            ),
        ),
        migrations.AddConstraint(
            model_name="questionbankitemversion",
            constraint=models.UniqueConstraint(fields=("item", "number"), name="surveys_bankversion_one_per_number"),
        ),
        migrations.AddConstraint(
            model_name="questionbankitemversion",
            constraint=models.CheckConstraint(
                condition=models.Q(("number__gte", 1)), name="surveys_bankversion_counted"
            ),
        ),
        migrations.AddConstraint(
            model_name="surveyanonymousresponse",
            constraint=models.CheckConstraint(
                condition=models.Q(("mode", "anonymous")), name="surveys_anonresponse_is_anonymous"
            ),
        ),
        migrations.AddIndex(
            model_name="surveydraft",
            index=models.Index(fields=["expires_on"], name="surveys_draft_expiry"),
        ),
        migrations.AddIndex(
            model_name="surveyinstrument",
            index=models.Index(fields=["title", "id"], name="surveys_instrument_by_title"),
        ),
        migrations.AddConstraint(
            model_name="surveyinstrument",
            constraint=models.UniqueConstraint(fields=("code",), name="surveys_instrument_unique_code"),
        ),
        migrations.AddConstraint(
            model_name="surveyinstrument",
            constraint=models.CheckConstraint(
                condition=models.Q(("code__regex", "^[A-Z][A-Z0-9-]{1,31}$")), name="surveys_instrument_code_plain"
            ),
        ),
        migrations.AddConstraint(
            model_name="surveyinstrument",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(django.db.models.functions.text.Trim("title"), models.Value("")),
                    _negated=True,
                ),
                name="surveys_instrument_titled",
            ),
        ),
        migrations.AddConstraint(
            model_name="surveyinstrument",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("scope_id__isnull", True), ("scope_type", "ORGANIZATION")),
                    models.Q(
                        (
                            "scope_type__in",
                            [
                                "COMMITTEE",
                                "DONOR_PARTNER",
                                "EVENT",
                                "GRADUATE",
                                "RETREAT_DAY",
                                "RETREAT_SESSION",
                                "SCHOOL",
                            ],
                        ),
                        ("scope_id__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="surveys_instrument_scope_registered",
            ),
        ),
        migrations.AddIndex(
            model_name="surveycampaign",
            index=models.Index(fields=["-created_at", "-id"], name="surveys_campaign_recent"),
        ),
        migrations.AddIndex(
            model_name="surveycampaign",
            index=models.Index(fields=["status", "closes_on"], name="surveys_campaign_due"),
        ),
        migrations.AddConstraint(
            model_name="surveycampaign",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("scope_id__isnull", True), ("scope_type", "ORGANIZATION")),
                    models.Q(
                        (
                            "scope_type__in",
                            [
                                "COMMITTEE",
                                "DONOR_PARTNER",
                                "EVENT",
                                "GRADUATE",
                                "RETREAT_DAY",
                                "RETREAT_SESSION",
                                "SCHOOL",
                            ],
                        ),
                        ("scope_id__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="surveys_campaign_scope_registered",
            ),
        ),
        migrations.AddConstraint(
            model_name="surveycampaign",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(django.db.models.functions.text.Trim("title"), models.Value("")),
                    _negated=True,
                ),
                name="surveys_campaign_titled",
            ),
        ),
        migrations.AddConstraint(
            model_name="surveycampaign",
            constraint=models.CheckConstraint(
                condition=models.Q(("mode__in", ["anonymous", "identified"])), name="surveys_campaign_known_mode"
            ),
        ),
        migrations.AddConstraint(
            model_name="surveycampaign",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("closed_at__isnull", True), ("opens_at__isnull", True), ("status", "draft")),
                    models.Q(("closed_at__isnull", True), ("opens_at__isnull", False), ("status", "open")),
                    models.Q(
                        ("closed_at__isnull", False),
                        ("opens_at__isnull", False),
                        ("status", "closed"),
                        ("submitted_count__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="surveys_campaign_state_dated",
            ),
        ),
        migrations.AddConstraint(
            model_name="surveycampaign",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("min_k_anonymity__gte", 1),
                    models.Q(
                        models.Q(("mode", "anonymous"), _negated=True), ("min_k_anonymity__gte", 5), _connector="OR"
                    ),
                ),
                name="surveys_campaign_group_large_enough",
            ),
        ),
        migrations.AddConstraint(
            model_name="surveycampaign",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("mode", "anonymous"), _negated=True),
                    ("status", "draft"),
                    ("eligible_count__gte", models.F("min_k_anonymity")),
                    _connector="OR",
                ),
                name="surveys_campaign_enough_people",
            ),
        ),
        migrations.AddConstraint(
            model_name="surveycampaign",
            constraint=models.UniqueConstraint(
                fields=("id", "instrument", "template_version", "mode"), name="surveys_campaign_terms"
            ),
        ),
        migrations.AddConstraint(
            model_name="surveycampaign",
            constraint=models.UniqueConstraint(fields=("id", "mode", "closes_on"), name="surveys_campaign_last_day"),
        ),
        migrations.AddIndex(
            model_name="surveyassignment",
            index=models.Index(fields=["beneficiary", "-created_at"], name="surveys_assignment_recent"),
        ),
        migrations.AddConstraint(
            model_name="surveyassignment",
            constraint=models.UniqueConstraint(fields=("campaign", "beneficiary"), name="surveys_assignment_one_each"),
        ),
        migrations.AddConstraint(
            model_name="surveyassignment",
            constraint=models.UniqueConstraint(
                fields=("id", "campaign", "beneficiary", "mode"), name="surveys_assignment_terms"
            ),
        ),
        migrations.AddConstraint(
            model_name="surveyassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("status__in", ["assigned", "completed", "withdrawn"]), ("mode__in", ["anonymous", "identified"])
                ),
                name="surveys_assignment_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="surveyassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("mode", "anonymous"), ("completed_on__isnull", True), ("updated_at", models.F("created_at"))
                    ),
                    models.Q(
                        models.Q(("mode", "anonymous"), _negated=True),
                        models.Q(
                            models.Q(("completed_on__isnull", False), ("status", "completed")),
                            models.Q(models.Q(("status", "completed"), _negated=True), ("completed_on__isnull", True)),
                            _connector="OR",
                        ),
                    ),
                    _connector="OR",
                ),
                name="surveys_assignment_tells_no_time",
            ),
        ),
        migrations.AddConstraint(
            model_name="surveyinstrumentversion",
            constraint=models.UniqueConstraint(
                fields=("instrument", "template_version"), name="surveys_instver_one_per_number"
            ),
        ),
        migrations.AddConstraint(
            model_name="surveyinstrumentversion",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "draft")), fields=("instrument",), name="surveys_instver_one_draft"
            ),
        ),
        migrations.AddConstraint(
            model_name="surveyinstrumentversion",
            constraint=models.CheckConstraint(
                condition=models.Q(("template_version__gte", 1)), name="surveys_instver_counted"
            ),
        ),
        migrations.AddConstraint(
            model_name="surveyinstrumentversion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("published_at__isnull", True), ("retired_at__isnull", True), ("status", "draft")),
                    models.Q(("published_at__isnull", False), ("retired_at__isnull", True), ("status", "published")),
                    models.Q(("published_at__isnull", False), ("retired_at__isnull", False), ("status", "retired")),
                    _connector="OR",
                ),
                name="surveys_instver_state_dated",
            ),
        ),
        migrations.AddIndex(
            model_name="surveysubmission",
            index=models.Index(fields=["campaign", "-submitted_at", "-id"], name="surveys_submission_recent"),
        ),
        migrations.AddIndex(
            model_name="surveysubmission",
            index=models.Index(fields=["beneficiary", "-submitted_at"], name="surveys_submission_by_person"),
        ),
        migrations.AddConstraint(
            model_name="surveysubmission",
            constraint=models.CheckConstraint(
                condition=models.Q(("mode", "identified")), name="surveys_submission_is_identified"
            ),
        ),
        migrations.AddIndex(
            model_name="surveystaffnote",
            index=models.Index(fields=["submission", "-created_at"], name="surveys_note_recent"),
        ),
        migrations.AddConstraint(
            model_name="surveystaffnote",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(django.db.models.functions.text.Trim("body"), models.Value("")),
                    _negated=True,
                ),
                name="surveys_note_has_text",
            ),
        ),
        migrations.AddConstraint(
            model_name="surveydocumentlink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(
                        django.db.models.functions.text.Trim("question_id"), models.Value("")
                    ),
                    _negated=True,
                ),
                name="surveys_file_names_its_question",
            ),
        ),
    ]
