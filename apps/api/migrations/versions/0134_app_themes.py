"""Personal app themes: platform availability and per-user preferences.

Creates:

* platform_themes — one row per registered seasonal theme: a kill switch
  (seeded OFF) and the instant earlier selections were last reset.
* platform_theme_windows — availability windows (annual, single_day,
  one_off, permanent); start inclusive, end exclusive, whole local dates.
* user_theme_preferences — each person's own choice. No row means Classic.

Seeds, all disabled so no deployment enables seasonal branding by itself:

* the global FeatureFlag 'app_themes' (enabled=false, internal);
* the Christmas theme (enabled=false) with its one annual window,
  1 December inclusive to 1 January exclusive.

Both platform tables are environment-local configuration and are excluded
from Home Migration; user_theme_preferences migrates with its user (see
mykhaya.tools.home_migration). Downgrade removes everything this creates.

Revision ID: 0134_app_themes
Revises: 0133_app_themes_feature_key
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0134_app_themes"
down_revision: str | None = "0133_app_themes_feature_key"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "platform_themes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        *_timestamps(),
        sa.Column("theme_key", sa.String(40), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("selections_reset_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_by",
            sa.Uuid(),
            sa.ForeignKey("platform_administrators.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.UniqueConstraint("theme_key", name="platform_themes_theme_key_key"),
        sa.CheckConstraint("theme_key IN ('christmas')", name="ck_platform_themes_key"),
    )
    op.create_table(
        "platform_theme_windows",
        sa.Column("id", sa.Uuid(), primary_key=True),
        *_timestamps(),
        sa.Column(
            "theme_key",
            sa.String(40),
            sa.ForeignKey("platform_themes.theme_key", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("start_month", sa.Integer(), nullable=True),
        sa.Column("start_day", sa.Integer(), nullable=True),
        sa.Column("end_month", sa.Integer(), nullable=True),
        sa.Column("end_day", sa.Integer(), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column(
            "updated_by",
            sa.Uuid(),
            sa.ForeignKey("platform_administrators.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "kind IN ('annual', 'single_day', 'one_off', 'permanent')",
            name="ck_platform_theme_windows_kind",
        ),
        sa.CheckConstraint(
            "(kind = 'annual' AND start_month IS NOT NULL AND start_day IS NOT NULL "
            "AND end_month IS NOT NULL AND end_day IS NOT NULL "
            "AND start_date IS NULL AND end_date IS NULL) "
            "OR (kind = 'single_day' AND start_date IS NOT NULL AND end_date IS NULL "
            "AND start_month IS NULL AND start_day IS NULL "
            "AND end_month IS NULL AND end_day IS NULL) "
            "OR (kind = 'one_off' AND start_date IS NOT NULL AND end_date IS NOT NULL "
            "AND end_date > start_date AND start_month IS NULL AND start_day IS NULL "
            "AND end_month IS NULL AND end_day IS NULL) "
            "OR (kind = 'permanent' AND start_date IS NULL AND end_date IS NULL "
            "AND start_month IS NULL AND start_day IS NULL "
            "AND end_month IS NULL AND end_day IS NULL)",
            name="ck_platform_theme_windows_shape",
        ),
        sa.CheckConstraint(
            "(start_month IS NULL OR start_month BETWEEN 1 AND 12) "
            "AND (end_month IS NULL OR end_month BETWEEN 1 AND 12) "
            "AND (start_day IS NULL OR start_day BETWEEN 1 AND 31) "
            "AND (end_day IS NULL OR end_day BETWEEN 1 AND 31) "
            "AND NOT (start_month = 2 AND start_day = 29) "
            "AND NOT (end_month = 2 AND end_day = 29)",
            name="ck_platform_theme_windows_month_day",
        ),
    )
    op.create_index("ix_platform_theme_windows_theme_key", "platform_theme_windows", ["theme_key"])
    op.create_table(
        "user_theme_preferences",
        sa.Column("id", sa.Uuid(), primary_key=True),
        *_timestamps(),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seasonal_themes_enabled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("selected_theme", sa.String(40), nullable=True),
        sa.Column("selected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("selection_starts_on", sa.Date(), nullable=True),
        sa.Column("selection_ends_on", sa.Date(), nullable=True),
        sa.Column(
            "selection_home_id",
            sa.Uuid(),
            sa.ForeignKey("groups.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "selected_theme IS NULL OR seasonal_themes_enabled",
            name="ck_user_theme_selection_requires_seasonal",
        ),
        sa.CheckConstraint(
            "(selected_theme IS NULL AND selected_at IS NULL "
            "AND selection_starts_on IS NULL AND selection_ends_on IS NULL) "
            "OR (selected_theme IS NOT NULL AND selected_at IS NOT NULL "
            "AND selection_starts_on IS NOT NULL)",
            name="ck_user_theme_selection_complete",
        ),
    )
    op.create_index(
        "ix_user_theme_preferences_user_id", "user_theme_preferences", ["user_id"], unique=True
    )
    op.create_index(
        "ix_user_theme_preferences_selection_home_id",
        "user_theme_preferences",
        ["selection_home_id"],
    )

    # Seeds — every one disabled. ON CONFLICT DO NOTHING never overrides an
    # operator's existing decision if a row was somehow already present.
    op.execute(
        """
        INSERT INTO feature_flags (id, created_at, updated_at, key, enabled, release_state)
        VALUES (gen_random_uuid(), now(), now(), 'app_themes', false, 'internal')
        ON CONFLICT (key) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO platform_themes (id, created_at, updated_at, theme_key, enabled)
        VALUES (gen_random_uuid(), now(), now(), 'christmas', false)
        ON CONFLICT (theme_key) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO platform_theme_windows
            (id, created_at, updated_at, theme_key, kind,
             start_month, start_day, end_month, end_day)
        SELECT gen_random_uuid(), now(), now(), 'christmas', 'annual', 12, 1, 1, 1
        WHERE NOT EXISTS (
            SELECT 1 FROM platform_theme_windows WHERE theme_key = 'christmas'
        )
        """
    )


def downgrade() -> None:
    op.drop_index(
        "ix_user_theme_preferences_selection_home_id", table_name="user_theme_preferences"
    )
    op.drop_index("ix_user_theme_preferences_user_id", table_name="user_theme_preferences")
    op.drop_table("user_theme_preferences")
    op.drop_index("ix_platform_theme_windows_theme_key", table_name="platform_theme_windows")
    op.drop_table("platform_theme_windows")
    op.drop_table("platform_themes")
    op.execute("DELETE FROM feature_overrides WHERE feature_key = 'app_themes'")
    op.execute("DELETE FROM feature_flags WHERE key = 'app_themes'")
