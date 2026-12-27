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
        ("beneficiaries", "0007_sponsorship_consents"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="DonorImpactSnapshot",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("title", models.CharField(max_length=150)),
                ("coverage", models.TextField()),
                ("definition_version", models.CharField(max_length=32)),
                ("figures", models.JSONField()),
                (
                    "status",
                    models.CharField(
                        choices=[("draft", "Draft"), ("published", "Published"), ("discarded", "Discarded")],
                        default="draft",
                        max_length=16,
                    ),
                ),
                ("prepared_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
            ],
        ),
        migrations.CreateModel(
            name="DonorFundedProgrammeLink",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "programme_kind",
                    models.CharField(
                        choices=[
                            ("fund_pool", "Fund pool"),
                            ("scholarship_cycle", "Scholarship cycle"),
                            ("programme_event", "Programme event"),
                        ],
                        max_length=32,
                    ),
                ),
                ("programme_id", models.UUIDField()),
                ("programme_public_title", models.CharField(max_length=150)),
                ("currency", models.CharField(choices=[("KES", "Kes"), ("USD", "Usd")], max_length=3)),
                ("committed_minor", models.BigIntegerField()),
                ("active_from", models.DateField()),
                ("active_until", models.DateField(blank=True, null=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="DonorSnapshotCohort",
            fields=[
                (
                    "snapshot",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        primary_key=True,
                        related_name="cohort",
                        serialize=False,
                        to="donors.donorimpactsnapshot",
                    ),
                ),
                ("members", models.JSONField()),
                ("joins_digest", models.CharField(blank=True, default="", editable=False, max_length=64)),
            ],
            options={"abstract": False},
        ),
        migrations.AddField(
            model_name="donorimpactsnapshot",
            name="funded_programme",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="snapshots",
                to="donors.donorfundedprogrammelink",
            ),
        ),
        migrations.AddField(
            model_name="donorimpactsnapshot",
            name="prepared_by",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
            ),
        ),
        migrations.AddField(
            model_name="donorimpactsnapshot",
            name="published_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.CreateModel(
            name="DonorPartner",
            fields=[
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("archive_reason", models.CharField(blank=True, max_length=500)),
                ("id", models.UUIDField(editable=False, primary_key=True, serialize=False)),
                ("scope_kind", models.CharField(default="DONOR_PARTNER", editable=False, max_length=32)),
                ("partner_code", models.CharField(editable=False, max_length=16, unique=True)),
                ("display_name", models.CharField(max_length=150)),
                (
                    "partner_kind",
                    models.CharField(
                        choices=[
                            ("individual", "Individual"),
                            ("foundation", "Foundation"),
                            ("institutional", "Institutional"),
                        ],
                        max_length=16,
                    ),
                ),
                ("contact_email", models.EmailField(blank=True, max_length=254)),
                ("phone", models.CharField(blank=True, max_length=32)),
                ("country_code", models.CharField(blank=True, max_length=2)),
                ("billing_address", models.TextField(blank=True, max_length=500)),
                ("notes", models.TextField(blank=True, max_length=2000)),
                ("allow_named_sponsorship", models.BooleanField(default=False)),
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
        migrations.AddField(
            model_name="donorimpactsnapshot",
            name="donor_partner",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="impact_snapshots", to="donors.donorpartner"
            ),
        ),
        migrations.AddField(
            model_name="donorfundedprogrammelink",
            name="donor_partner",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="funded_programmes", to="donors.donorpartner"
            ),
        ),
        migrations.CreateModel(
            name="ApprovedSponsorshipCard",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("display_first_name", models.CharField(blank=True, max_length=60)),
                ("programme_stage_label", models.CharField(blank=True, max_length=100)),
                ("approved_narrative", models.TextField(blank=True, max_length=2000)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                (
                    "approved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "beneficiary",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="sponsorship_cards",
                        to="beneficiaries.beneficiary",
                    ),
                ),
                (
                    "consent",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="cards",
                        to="beneficiaries.beneficiarysponsorshipconsent",
                    ),
                ),
                (
                    "prepared_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "donor_partner",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="sponsorship_cards",
                        to="donors.donorpartner",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="DonorProgrammeMilestone",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("title", models.CharField(max_length=150)),
                ("summary", models.TextField(blank=True, max_length=2000)),
                ("due_on", models.DateField(blank=True, null=True)),
                ("reached_on", models.DateField(blank=True, null=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "funded_programme",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="milestones",
                        to="donors.donorfundedprogrammelink",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="NamedSponsorshipPolicy",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("code", models.CharField(max_length=32, unique=True)),
                ("label", models.CharField(max_length=150)),
                ("dpia_reference_code", models.CharField(max_length=64)),
                ("legal_basis_summary", models.TextField(max_length=2000)),
                ("allowed_share_fields_json", models.JSONField()),
                ("adult_only", models.BooleanField(default=True, editable=False)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                (
                    "approved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "proposed_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "revoked_by",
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
            model_name="donorpartner",
            name="sponsorship_policy",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="partners",
                to="donors.namedsponsorshippolicy",
            ),
        ),
        migrations.AddIndex(
            model_name="donorimpactsnapshot",
            index=models.Index(fields=["donor_partner", "-prepared_at", "id"], name="donors_snapshot_newest_idx"),
        ),
        migrations.AddIndex(
            model_name="donorimpactsnapshot",
            index=models.Index(fields=["status", "prepared_at"], name="donors_snapshot_status_idx"),
        ),
        migrations.AddConstraint(
            model_name="donorimpactsnapshot",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("published_by__isnull", True),
                    models.Q(("published_by", models.F("prepared_by")), _negated=True),
                    _connector="OR",
                ),
                name="donors_snapshot_second_person",
            ),
        ),
        migrations.AddConstraint(
            model_name="donorimpactsnapshot",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("published_at__isnull", False), ("published_by__isnull", False), ("status", "published")),
                    models.Q(
                        ("published_at__isnull", True),
                        ("published_by__isnull", True),
                        ("status__in", ["draft", "discarded"]),
                    ),
                    _connector="OR",
                ),
                name="donors_snapshot_published_complete",
            ),
        ),
        migrations.AddIndex(
            model_name="donorfundedprogrammelink",
            index=models.Index(fields=["programme_kind", "programme_id"], name="donors_programme_target_idx"),
        ),
        migrations.AddConstraint(
            model_name="donorfundedprogrammelink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("programme_kind__in", ["fund_pool", "programme_event", "scholarship_cycle"]),
                    ("currency__in", ["KES", "USD"]),
                ),
                name="donors_programme_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="donorfundedprogrammelink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(
                        django.db.models.functions.text.Trim("programme_public_title"), models.Value("")
                    ),
                    _negated=True,
                ),
                name="donors_programme_title_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="donorfundedprogrammelink",
            constraint=models.CheckConstraint(
                condition=models.Q(("committed_minor__gt", 0), ("committed_minor__lte", 9007199254740991)),
                name="donors_programme_amount",
            ),
        ),
        migrations.AddConstraint(
            model_name="donorfundedprogrammelink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("active_until__isnull", True), ("active_until__gte", models.F("active_from")), _connector="OR"
                ),
                name="donors_programme_ends_after_start",
            ),
        ),
        migrations.AddConstraint(
            model_name="donorfundedprogrammelink",
            constraint=models.UniqueConstraint(
                fields=("donor_partner", "programme_kind", "programme_id", "active_from"),
                name="donors_programme_once_per_start",
            ),
        ),
        migrations.AddConstraint(
            model_name="donorfundedprogrammelink",
            constraint=models.UniqueConstraint(fields=("id", "donor_partner"), name="donors_programme_id_partner"),
        ),
        migrations.AddIndex(
            model_name="approvedsponsorshipcard",
            index=models.Index(fields=["donor_partner", "-created_at", "-id"], name="donors_card_newest_idx"),
        ),
        migrations.AddConstraint(
            model_name="approvedsponsorshipcard",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("approved_by__isnull", True), ("published_at__isnull", True)),
                    models.Q(
                        ("approved_by__isnull", False),
                        ("published_at__isnull", False),
                        models.Q(("approved_by", models.F("prepared_by")), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="donors_card_second_person",
            ),
        ),
        migrations.AddConstraint(
            model_name="approvedsponsorshipcard",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        django.db.models.lookups.Exact(
                            django.db.models.functions.text.Trim("display_first_name"), models.Value("")
                        ),
                        _negated=True,
                    ),
                    models.Q(
                        django.db.models.lookups.Exact(
                            django.db.models.functions.text.Trim("programme_stage_label"), models.Value("")
                        ),
                        _negated=True,
                    ),
                    models.Q(
                        django.db.models.lookups.Exact(
                            django.db.models.functions.text.Trim("approved_narrative"), models.Value("")
                        ),
                        _negated=True,
                    ),
                    _connector="OR",
                ),
                name="donors_card_says_something",
            ),
        ),
        migrations.AddConstraint(
            model_name="approvedsponsorshipcard",
            constraint=models.UniqueConstraint(
                condition=models.Q(("revoked_at__isnull", True)),
                fields=("donor_partner", "beneficiary"),
                name="donors_card_one_active",
            ),
        ),
        migrations.AddIndex(
            model_name="donorprogrammemilestone",
            index=models.Index(fields=["funded_programme", "created_at"], name="donors_milestone_order_idx"),
        ),
        migrations.AddConstraint(
            model_name="donorprogrammemilestone",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(django.db.models.functions.text.Trim("title"), models.Value("")),
                    _negated=True,
                ),
                name="donors_milestone_title_present",
            ),
        ),
        migrations.AddIndex(
            model_name="namedsponsorshippolicy",
            index=models.Index(fields=["-created_at", "-id"], name="donors_policy_newest_idx"),
        ),
        migrations.AddConstraint(
            model_name="namedsponsorshippolicy",
            constraint=models.CheckConstraint(
                condition=models.Q(("adult_only", True)), name="donors_policy_adults_only"
            ),
        ),
        migrations.AddConstraint(
            model_name="namedsponsorshippolicy",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        django.db.models.lookups.Exact(django.db.models.functions.text.Trim("code"), models.Value("")),
                        _negated=True,
                    ),
                    models.Q(
                        django.db.models.lookups.Exact(django.db.models.functions.text.Trim("label"), models.Value("")),
                        _negated=True,
                    ),
                    models.Q(
                        django.db.models.lookups.Exact(
                            django.db.models.functions.text.Trim("dpia_reference_code"), models.Value("")
                        ),
                        _negated=True,
                    ),
                    models.Q(
                        django.db.models.lookups.Exact(
                            django.db.models.functions.text.Trim("legal_basis_summary"), models.Value("")
                        ),
                        _negated=True,
                    ),
                ),
                name="donors_policy_complete",
            ),
        ),
        migrations.AddConstraint(
            model_name="namedsponsorshippolicy",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("approved_at__isnull", True), ("approved_by__isnull", True)),
                    models.Q(
                        ("approved_at__isnull", False),
                        ("approved_by__isnull", False),
                        models.Q(("approved_by", models.F("proposed_by")), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="donors_policy_two_custodians",
            ),
        ),
        migrations.AddConstraint(
            model_name="namedsponsorshippolicy",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("revoked_at__isnull", True), ("revoked_by__isnull", True)),
                    models.Q(("revoked_at__isnull", False), ("revoked_by__isnull", False)),
                    _connector="OR",
                ),
                name="donors_policy_revoked_by_someone",
            ),
        ),
        migrations.AddIndex(
            model_name="donorpartner",
            index=models.Index(fields=["-created_at", "-id"], name="donors_partner_newest_idx"),
        ),
        migrations.AddConstraint(
            model_name="donorpartner",
            constraint=models.CheckConstraint(
                condition=models.Q(("scope_kind", "DONOR_PARTNER")), name="donors_partner_scope_kind"
            ),
        ),
        migrations.AddConstraint(
            model_name="donorpartner",
            constraint=models.CheckConstraint(
                condition=models.Q(("partner_code__regex", "^DNR-[0-9A-Z]{6}$")), name="donors_partner_code_shape"
            ),
        ),
        migrations.AddConstraint(
            model_name="donorpartner",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(
                        django.db.models.functions.text.Trim("display_name"), models.Value("")
                    ),
                    _negated=True,
                ),
                name="donors_partner_name_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="donorpartner",
            constraint=models.CheckConstraint(
                condition=models.Q(("partner_kind__in", ["foundation", "individual", "institutional"])),
                name="donors_partner_known_kind",
            ),
        ),
        migrations.AddConstraint(
            model_name="donorpartner",
            constraint=models.CheckConstraint(
                condition=models.Q(("country_code", ""), ("country_code__regex", "^[A-Z]{2}$"), _connector="OR"),
                name="donors_partner_country_shape",
            ),
        ),
        migrations.AddConstraint(
            model_name="donorpartner",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("allow_named_sponsorship", False), ("sponsorship_policy__isnull", False), _connector="OR"
                ),
                name="donors_partner_sponsorship_needs_policy",
            ),
        ),
        migrations.AddConstraint(
            model_name="donorpartner",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("archived_at__isnull", True), ("archive_reason", "")),
                    models.Q(("archived_at__isnull", False), models.Q(("archive_reason", ""), _negated=True)),
                    _connector="OR",
                ),
                name="donors_partner_archive_consistent",
            ),
        ),
    ]
