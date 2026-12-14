"""One-time Country or region profile completion reminder (Location Services
Release B.1, D-28 as amended; docs/architecture/location-services.md §21.17).

Adds nullable ``users.country_reminder_dismissed_at``: when an existing person
without a country dismissed the reminder. UX state only; NULL means not
dismissed. No backfill, so every existing account without a country sees the
reminder once.

Ordinary rollback is code-only (older code ignores the column). The downgrade
drops it; at worst a dismissed reminder would be shown once more after a
later re-upgrade, which loses no personal data.

Revision ID: 0144_user_country_reminder
Revises: 0143_user_country_code
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0144_user_country_reminder"
down_revision: str | None = "0143_user_country_code"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("country_reminder_dismissed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "country_reminder_dismissed_at")
