"""Add 'location_search' to the feature_key enum (Location Services Release B).

Only adds the enum value; 0142_location_services seeds the (disabled)
FeatureFlag row. A new enum value cannot be used in the transaction that adds
it (see 0133_app_themes_feature_key), so the seed is a separate migration.

Revision ID: 0141_location_search_feature_key
Revises: 0140_seasonal_welcome_revisions
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0141_location_search_feature_key"
down_revision: str | None = "0140_seasonal_welcome_revisions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE feature_key ADD VALUE IF NOT EXISTS 'location_search'")


def downgrade() -> None:
    # PostgreSQL has no ALTER TYPE ... DROP VALUE. 0142's downgrade removes
    # every row using the value first, so leaving it defined is safe.
    pass
