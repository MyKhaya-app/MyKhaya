"""Add 'app_themes' to the feature_key enum (personal app themes, ADR 0015).

Only adds the enum value; 0134_app_themes seeds the (disabled) FeatureFlag row.
As in 0061_nudges_feature_key, a new enum value cannot be used in the
transaction that adds it, so the seed is a separate, later migration.

Revision ID: 0133_app_themes_feature_key
Revises: 0132_dvla_registration_dates
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0133_app_themes_feature_key"
down_revision: str | None = "0132_dvla_registration_dates"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE feature_key ADD VALUE IF NOT EXISTS 'app_themes'")


def downgrade() -> None:
    # PostgreSQL has no ALTER TYPE ... DROP VALUE (see 0061's downgrade).
    # 0134's downgrade removes every row using the value first, so leaving the
    # unused value defined is safe.
    pass
