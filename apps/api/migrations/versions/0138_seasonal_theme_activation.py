"""Seasonal theme activation modes and per-season personal state.

ADR 0015 amendment (Owner, 2026-12-07). Additive only; no existing value
changes meaning:

* platform_themes gains activation_mode ('manual' default, 'invite',
  'automatic'), activation_season_starts_on (the one seasonal occurrence an
  invitation or automatic activation was authorised for; null for Manual)
  and welcome_enabled (false). Every existing theme stays Manual, which is
  exactly today's behaviour.
* user_theme_preferences gains seasonal_themes_changed_at: when the person
  last set the seasonal-themes switch. Rows that already exist were written
  through that switch (no other path creates a row), so it is backfilled
  from updated_at: an existing "off" is an explicit choice that automatic
  activation must respect.
* user_seasonal_theme_states (new): opt-outs and welcome acknowledgements,
  one row per (person, theme, season). Environment-local for Home Migration.

Downgrade removes exactly what this adds. Code from before this revision
reads none of these columns, so its ORM queries are unaffected by them.

Revision ID: 0138_seasonal_theme_activation
Revises: 0137_canonical_terms_metadata
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0138_seasonal_theme_activation"
down_revision: str | None = "0137_canonical_terms_metadata"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "platform_themes",
        sa.Column("activation_mode", sa.String(20), server_default="manual", nullable=False),
    )
    op.add_column(
        "platform_themes", sa.Column("activation_season_starts_on", sa.Date(), nullable=True)
    )
    op.add_column(
        "platform_themes",
        sa.Column("welcome_enabled", sa.Boolean(), server_default="false", nullable=False),
    )
    op.create_check_constraint(
        "ck_platform_themes_activation_mode",
        "platform_themes",
        "activation_mode IN ('manual', 'invite', 'automatic')",
    )
    op.create_check_constraint(
        "ck_platform_themes_activation_season",
        "platform_themes",
        "(activation_mode = 'manual') = (activation_season_starts_on IS NULL)",
    )

    op.add_column(
        "user_theme_preferences",
        sa.Column("seasonal_themes_changed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        "UPDATE user_theme_preferences SET seasonal_themes_changed_at = updated_at "
        "WHERE seasonal_themes_changed_at IS NULL"
    )

    op.create_table(
        "user_seasonal_theme_states",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("theme_key", sa.String(40), nullable=False),
        sa.Column("season_starts_on", sa.Date(), nullable=False),
        sa.Column("opted_out_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("welcomed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "user_id", "theme_key", "season_starts_on", name="uq_user_seasonal_theme_state"
        ),
        sa.CheckConstraint("theme_key IN ('christmas')", name="ck_user_seasonal_theme_states_key"),
    )
    op.create_index(
        "ix_user_seasonal_theme_states_user_id", "user_seasonal_theme_states", ["user_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_user_seasonal_theme_states_user_id", "user_seasonal_theme_states")
    op.drop_table("user_seasonal_theme_states")
    op.drop_column("user_theme_preferences", "seasonal_themes_changed_at")
    op.drop_constraint("ck_platform_themes_activation_season", "platform_themes", type_="check")
    op.drop_constraint("ck_platform_themes_activation_mode", "platform_themes", type_="check")
    op.drop_column("platform_themes", "welcome_enabled")
    op.drop_column("platform_themes", "activation_season_starts_on")
    op.drop_column("platform_themes", "activation_mode")
