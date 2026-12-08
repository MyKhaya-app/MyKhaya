"""Seasonal themes enablement: grants from PCC's one-time enablement action.

ADR 0015 amendment (Owner, 2026-12-08; Option A of the section 24 checkpoint).
Additive only:

* user_seasonal_enablement_grants (new): the people included in the
  current "Enable for all eligible users" action, i.e. those who had
  switched seasonal themes off themselves and were entitled to them in at
  least one Home when the action was performed. One row per person at most
  (superseded actions are deleted with the action that replaces or revokes
  them). Environment-local for Home Migration.

The global policy itself is a platform_settings row
("seasonal_themes_enablement"), written only by its dedicated PCC routes. No
row means User controlled, which is exactly the behaviour before this
revision, so nothing changes on deployment.

Downgrade drops the table (the current action's grants are lost) and deletes
the policy row, so a later re-upgrade starts at User controlled with no
action, instead of a policy that names an action whose grants are gone. The
code before this revision reads neither.

Revision ID: 0139_seasonal_enablement_grants
Revises: 0138_seasonal_theme_activation
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0139_seasonal_enablement_grants"
down_revision: str | None = "0138_seasonal_theme_activation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

POLICY_KEY = "seasonal_themes_enablement"


def upgrade() -> None:
    op.create_table(
        "user_seasonal_enablement_grants",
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
        sa.Column("action_id", sa.Uuid(), nullable=False),
        sa.UniqueConstraint("user_id", name="uq_user_seasonal_enablement_grants_user_id"),
    )
    op.create_index(
        "ix_user_seasonal_enablement_grants_action_id",
        "user_seasonal_enablement_grants",
        ["action_id"],
    )


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM platform_settings WHERE key = :key").bindparams(key=POLICY_KEY))
    op.drop_index("ix_user_seasonal_enablement_grants_action_id", "user_seasonal_enablement_grants")
    op.drop_table("user_seasonal_enablement_grants")
