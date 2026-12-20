"""Personal Country or region preference (Location Services Release B.1,
docs/architecture/location-services.md §21.15).

Adds the nullable ``users.country_code`` (ISO 3166-1 alpha-2), with a format
check. No default and no backfill: every existing account stays "not set",
and none is assigned a country.

Ordinary rollback is code-only: older application code ignores the extra
column, so saved preferences survive. The schema downgrade would destroy
them, so it refuses while any user has a preference unless the Owner has
explicitly authorised the loss and it is run as:

    alembic -x allow_country_preference_loss=true downgrade 0142_location_services

Revision ID: 0143_user_country_code
Revises: 0142_location_services
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = "0143_user_country_code"
down_revision: str | None = "0142_location_services"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

AUTHORISATION_ARGUMENT = "allow_country_preference_loss"


def upgrade() -> None:
    op.add_column("users", sa.Column("country_code", sa.String(length=2), nullable=True))
    op.create_check_constraint(
        "ck_users_country_code_format",
        "users",
        "country_code IS NULL OR country_code ~ '^[A-Z]{2}$'",
    )


def _loss_authorised() -> bool:
    value = context.get_x_argument(as_dictionary=True).get(AUTHORISATION_ARGUMENT, "")
    return value.strip().lower() == "true"


def downgrade() -> None:
    populated = (
        op.get_bind()
        .execute(sa.text("SELECT count(*) FROM users WHERE country_code IS NOT NULL"))
        .scalar_one()
    )
    if populated and not _loss_authorised():
        raise RuntimeError(
            "Refusing to downgrade 0143_user_country_code: "
            f"{populated} user(s) have a Country or region preference that this downgrade "
            "would delete. Roll back the application only (the column is additive), or, with "
            "the Owner's explicit authorisation, rerun with "
            f"`alembic -x {AUTHORISATION_ARGUMENT}=true downgrade ...`."
        )
    op.drop_constraint("ck_users_country_code_format", "users")
    op.drop_column("users", "country_code")
