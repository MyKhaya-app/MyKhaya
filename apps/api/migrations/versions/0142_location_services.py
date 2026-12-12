"""Location Services Release B: structured location snapshots and the
recurring-occurrence location mode (docs/architecture/location-services.md §8).

Additive and nullable. Existing rows keep their exact meaning:

* calendar_events.location_snapshot / calendar_event_exceptions.location_snapshot:
  new, NULL for every existing row (manual/legacy locations). No provider
  lookup or backfill of any kind.
* calendar_event_exceptions.location_mode (inherit | replace | clear),
  server default 'inherit'. Existing exceptions with a NULL location_text are
  'inherit' (the series location shows, as today); every non-NULL label,
  including an empty string, becomes 'replace' with its label unchanged.
  'clear' is never inferred from history.
* The global FeatureFlag 'location_search' is seeded disabled ('internal').

Downgrade refuses while any snapshot or explicit 'clear' exists: the old
schema cannot represent them, and dropping them would lose customer data.
Disable the feature instead (Owner-approved remediation required otherwise).

Revision ID: 0142_location_services
Revises: 0141_location_search_feature_key
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0142_location_services"
down_revision: str | None = "0141_location_search_feature_key"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LOCATION_MODE = postgresql.ENUM("inherit", "replace", "clear", name="location_mode")

# A snapshot is a bounded JSON object from an approved provider with finite
# coordinates in range. CASE (not AND) guarantees the numeric casts only run
# on JSON numbers.
SNAPSHOT_CHECK = (
    "location_snapshot IS NULL OR ("
    "jsonb_typeof(location_snapshot) = 'object' "
    "AND octet_length(location_snapshot::text) <= 4096 "
    "AND location_snapshot->>'provider' IN ('photon', 'geoapify') "
    "AND CASE WHEN jsonb_typeof(location_snapshot->'lat') = 'number' "
    "AND jsonb_typeof(location_snapshot->'lon') = 'number' "
    "THEN (location_snapshot->>'lat')::numeric BETWEEN -90 AND 90 "
    "AND (location_snapshot->>'lon')::numeric BETWEEN -180 AND 180 "
    "ELSE false END)"
)


def upgrade() -> None:
    LOCATION_MODE.create(op.get_bind(), checkfirst=True)
    op.add_column(
        "calendar_events",
        sa.Column("location_snapshot", postgresql.JSONB(), nullable=True),
    )
    op.create_check_constraint(
        "ck_calendar_event_location_snapshot", "calendar_events", SNAPSHOT_CHECK
    )
    op.add_column(
        "calendar_event_exceptions",
        sa.Column(
            "location_mode",
            postgresql.ENUM("inherit", "replace", "clear", name="location_mode", create_type=False),
            nullable=False,
            server_default="inherit",
        ),
    )
    op.add_column(
        "calendar_event_exceptions",
        sa.Column("location_snapshot", postgresql.JSONB(), nullable=True),
    )
    op.execute(
        "UPDATE calendar_event_exceptions SET location_mode = 'replace' "
        "WHERE location_text IS NOT NULL"
    )
    op.create_check_constraint(
        "ck_event_exception_location_snapshot", "calendar_event_exceptions", SNAPSHOT_CHECK
    )
    # Invariants for every write: clear carries nothing; inherit carries no
    # snapshot of its own. (An 'inherit' row with a label is the legacy shape
    # an older writer produces during deployment; it is read as 'replace'.)
    op.create_check_constraint(
        "ck_event_exception_location_mode",
        "calendar_event_exceptions",
        "(location_mode <> 'clear' OR (location_text IS NULL AND location_snapshot IS NULL)) "
        "AND (location_mode <> 'inherit' OR location_snapshot IS NULL)",
    )
    op.execute(
        """
        INSERT INTO feature_flags (id, created_at, updated_at, key, enabled, release_state)
        SELECT gen_random_uuid(), now(), now(), 'location_search', false, 'internal'
        WHERE NOT EXISTS (SELECT 1 FROM feature_flags WHERE key = 'location_search')
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    blocking = bind.execute(
        sa.text(
            "SELECT "
            "(SELECT count(*) FROM calendar_events WHERE location_snapshot IS NOT NULL) + "
            "(SELECT count(*) FROM calendar_event_exceptions "
            " WHERE location_snapshot IS NOT NULL OR location_mode = 'clear')"
        )
    ).scalar_one()
    if blocking:
        raise RuntimeError(
            "Refusing to downgrade 0142_location_services: "
            f"{blocking} event location snapshot(s) or explicit clear(s) exist and the old "
            "schema cannot represent them. Disable Location Services instead; dropping this "
            "data needs Owner-approved remediation."
        )
    op.execute("DELETE FROM feature_overrides WHERE feature_key = 'location_search'")
    op.execute("DELETE FROM feature_flags WHERE key = 'location_search'")
    op.drop_constraint("ck_event_exception_location_mode", "calendar_event_exceptions")
    op.drop_constraint("ck_event_exception_location_snapshot", "calendar_event_exceptions")
    op.drop_column("calendar_event_exceptions", "location_snapshot")
    op.drop_column("calendar_event_exceptions", "location_mode")
    op.drop_constraint("ck_calendar_event_location_snapshot", "calendar_events")
    op.drop_column("calendar_events", "location_snapshot")
    LOCATION_MODE.drop(op.get_bind(), checkfirst=True)
