"""The table of encrypted messages, split by month so that old months can be cleared without touching new ones.

A row's place depends on its time, so the time is part of every unique key and of every reference to a row. Room numbers
and epochs are unique across months as well, because a room's counters only change while the room itself is locked.

A month's part can be reached under its own name, where the rules of the whole table do not apply. Each part is
therefore closed to everyone, and refuses to be emptied.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.operations.base import Operation
from django.db.migrations.state import ProjectState

from apps.messaging.domain import chat_rules as rules

TABLE = "messaging_chatenvelope"
MONTHS_AHEAD = 3
ADD_MONTHS = "messaging_add_envelope_months(integer)"


def part_name(at: datetime) -> str:
    """The part that holds the month of ``at``. The names sort by time."""
    return f"{TABLE}_{at.astimezone(UTC):y%Ym%m}"


CREATE_TABLE = f"""
CREATE TABLE {TABLE} (
    id uuid NOT NULL,
    server_created_at timestamptz NOT NULL,
    room_id uuid NOT NULL REFERENCES messaging_chatroom (id) ON DELETE RESTRICT,
    room_seq bigint NOT NULL,
    kind varchar(16) NOT NULL,
    epoch bigint NOT NULL,
    committed_epoch bigint,
    sender_user_id uuid NOT NULL REFERENCES identity_appuser (id) ON DELETE RESTRICT,
    sender_device_id uuid NOT NULL REFERENCES messaging_chatdevice (id) ON DELETE RESTRICT,
    mls_wire_bytes bytea NOT NULL,
    linked_attachment_ids uuid[] NOT NULL,
    franking_commitment bytea,
    server_franking_key_id smallint,
    server_franking_tag bytea,
    PRIMARY KEY (id, server_created_at),
    CONSTRAINT messaging_envelope_seq UNIQUE (room_id, room_seq, server_created_at),
    CONSTRAINT messaging_envelope_epoch UNIQUE (room_id, committed_epoch, server_created_at),
    CONSTRAINT messaging_envelope_wire_size CHECK (
        octet_length(mls_wire_bytes) BETWEEN {rules.MIN_WIRE} AND {rules.MAX_WIRE}),
    CONSTRAINT messaging_envelope_fits_its_kind CHECK (
        CASE kind
            WHEN 'application' THEN committed_epoch IS NULL AND franking_commitment IS NOT NULL
                AND server_franking_key_id IS NOT NULL AND server_franking_tag IS NOT NULL
            WHEN 'commit' THEN committed_epoch IS NOT NULL AND committed_epoch = epoch + 1
                AND franking_commitment IS NULL AND server_franking_key_id IS NULL AND server_franking_tag IS NULL
                AND cardinality(linked_attachment_ids) = 0
            ELSE false END),
    CONSTRAINT messaging_envelope_franking_size CHECK (
        (franking_commitment IS NULL OR octet_length(franking_commitment) = {rules.DIGEST})
        AND (server_franking_tag IS NULL OR octet_length(server_franking_tag) = {rules.DIGEST})),
    CONSTRAINT messaging_envelope_attachment_count CHECK (
        cardinality(linked_attachment_ids) <= {rules.MAX_LINKED_ATTACHMENTS})
) PARTITION BY RANGE (server_created_at)
"""

# Runs with the rights of the owner, because the role the server connects with creates no tables. A month is filled in
# apart and then joined on, which does not stop anyone from writing to the months already there.
CREATE_ADD_MONTHS = f"""
CREATE FUNCTION messaging_add_envelope_months(months_ahead integer) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    first_day date;
    part text;
    added integer := 0;
BEGIN
    IF NOT public.app_is_system() THEN
        RAISE EXCEPTION 'Only the server prepares months' USING ERRCODE = '42501';
    END IF;
    IF months_ahead NOT BETWEEN 0 AND 12 THEN
        RAISE EXCEPTION 'Prepare up to a year' USING ERRCODE = '22023';
    END IF;
    PERFORM set_config('lock_timeout', '5s', true);
    FOR step IN 0..months_ahead LOOP
        first_day := (date_trunc('month', now() AT TIME ZONE 'UTC') + make_interval(months => step))::date;
        part := '{TABLE}_' || to_char(first_day, '"y"YYYY"m"MM');
        CONTINUE WHEN to_regclass('public.' || part) IS NOT NULL;
        EXECUTE format('CREATE TABLE public.%I (LIKE public.{TABLE} INCLUDING DEFAULTS INCLUDING CONSTRAINTS)', part);
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', part);
        EXECUTE format('ALTER TABLE public.%I FORCE ROW LEVEL SECURITY', part);
        EXECUTE format(
            'CREATE TRIGGER %I BEFORE TRUNCATE ON public.%I FOR EACH STATEMENT '
            'EXECUTE FUNCTION public.app_refuse_change()', part || '_no_truncate', part);
        EXECUTE format(
            'ALTER TABLE public.{TABLE} ATTACH PARTITION public.%I FOR VALUES FROM (%L) TO (%L)', part,
            first_day::timestamp AT TIME ZONE 'UTC',
            (first_day + interval '1 month')::timestamp AT TIME ZONE 'UTC');
        added := added + 1;
    END LOOP;
    RETURN added;
END;
$$
"""


class SplitByMonth(migrations.SeparateDatabaseAndState):
    """Creates the table by hand where the database can split it, and as described everywhere else."""

    def __init__(self, operations: Sequence[Operation]) -> None:
        super().__init__(database_operations=operations, state_operations=operations)
        self.by_hand = migrations.RunSQL(CREATE_TABLE, f"DROP TABLE IF EXISTS {TABLE}")

    def deconstruct(self) -> tuple[str, list[object], dict[str, object]]:
        return self.__class__.__name__, [self.state_operations], {}

    def database_forwards(
        self,
        app_label: str,
        schema_editor: BaseDatabaseSchemaEditor,
        from_state: ProjectState,
        to_state: ProjectState,
    ) -> None:
        if schema_editor.connection.vendor == "postgresql":
            self.by_hand.database_forwards(app_label, schema_editor, from_state, to_state)
            return
        super().database_forwards(app_label, schema_editor, from_state, to_state)

    def database_backwards(
        self,
        app_label: str,
        schema_editor: BaseDatabaseSchemaEditor,
        from_state: ProjectState,
        to_state: ProjectState,
    ) -> None:
        if schema_editor.connection.vendor == "postgresql":
            self.by_hand.database_backwards(app_label, schema_editor, from_state, to_state)
            return
        super().database_backwards(app_label, schema_editor, from_state, to_state)
