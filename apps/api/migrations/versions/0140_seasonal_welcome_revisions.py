"""Seasonal welcome reissue: announcement revisions and acknowledgements.

ADR 0015 amendment (Owner approval, 2026-12-08). Additive only:

* platform_themes gains the welcome announcement revision for one seasonal
  occurrence: welcome_revision (0 = the original welcome),
  welcome_revision_season_starts_on (the occurrence it belongs to; NULL
  while the revision is 0), welcome_reissued_at and welcome_reissued_by.
  A revision stored for another occurrence counts as 0, so a new season
  starts with the original welcome and nothing has to run at its end.
* user_seasonal_welcome_acknowledgements (new): one add-only row per
  person, theme, occurrence and revision >= 1. Revision 0 stays
  acknowledged by the existing user_seasonal_theme_states.welcomed_at,
  which this revision neither reads differently nor rewrites. Nothing is
  backfilled and no per-person row is created by a reissue.
  Environment-local for Home Migration.

Downgrade drops the table and the columns: acknowledgements of revisions
1 and later and the revision metadata are lost. welcomed_at is untouched, so
a person who acknowledged a later revision but never revision 0 may be
offered the original welcome again after a downgrade (documented in
docs/architecture/app-themes.md).

Revision ID: 0140_seasonal_welcome_revisions
Revises: 0139_seasonal_enablement_grants
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0140_seasonal_welcome_revisions"
down_revision: str | None = "0139_seasonal_enablement_grants"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The configurable (seasonal) theme keys when this revision was written: the
# same set ck_user_seasonal_theme_states_key allows.
THEME_KEYS_SQL = "('christmas')"


def upgrade() -> None:
    op.add_column(
        "platform_themes",
        sa.Column("welcome_revision", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "platform_themes", sa.Column("welcome_revision_season_starts_on", sa.Date(), nullable=True)
    )
    op.add_column(
        "platform_themes",
        sa.Column("welcome_reissued_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "platform_themes",
        sa.Column(
            "welcome_reissued_by",
            sa.Uuid(),
            sa.ForeignKey(
                "platform_administrators.id",
                ondelete="SET NULL",
                name="fk_platform_themes_welcome_reissued_by",
            ),
            nullable=True,
        ),
    )
    op.create_check_constraint(
        "ck_platform_themes_welcome_revision",
        "platform_themes",
        "welcome_revision >= 0 AND "
        "(welcome_revision = 0) = (welcome_revision_season_starts_on IS NULL)",
    )
    op.create_table(
        "user_seasonal_welcome_acknowledgements",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("theme_key", sa.String(40), nullable=False),
        sa.Column("season_starts_on", sa.Date(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "user_id",
            "theme_key",
            "season_starts_on",
            "revision",
            name="uq_user_seasonal_welcome_acknowledgement",
        ),
        sa.CheckConstraint(
            f"theme_key IN {THEME_KEYS_SQL}", name="ck_user_seasonal_welcome_ack_key"
        ),
        sa.CheckConstraint("revision >= 1", name="ck_user_seasonal_welcome_ack_revision"),
    )
    op.create_index(
        "ix_user_seasonal_welcome_ack_revision",
        "user_seasonal_welcome_acknowledgements",
        ["theme_key", "season_starts_on", "revision"],
    )


def downgrade() -> None:
    op.drop_index("ix_user_seasonal_welcome_ack_revision", "user_seasonal_welcome_acknowledgements")
    op.drop_table("user_seasonal_welcome_acknowledgements")
    op.drop_constraint("ck_platform_themes_welcome_revision", "platform_themes", type_="check")
    op.drop_column("platform_themes", "welcome_reissued_by")
    op.drop_column("platform_themes", "welcome_reissued_at")
    op.drop_column("platform_themes", "welcome_revision_season_starts_on")
    op.drop_column("platform_themes", "welcome_revision")
