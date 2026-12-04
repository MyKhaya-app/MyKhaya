"""Add PCC-managed functional legal document assignments."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0136_legal_document_assignments"
down_revision: str | None = "0135_legal_identity_active"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    purpose = postgresql.ENUM(
        "terms",
        "privacy",
        "cookies",
        "children_privacy",
        "founding_beta_terms",
        name="legal_document_purpose",
    )
    purpose.create(op.get_bind(), checkfirst=True)
    purpose_column = postgresql.ENUM(
        "terms",
        "privacy",
        "cookies",
        "children_privacy",
        "founding_beta_terms",
        name="legal_document_purpose",
        create_type=False,
    )
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("legal_document_assignments"):
        op.create_table(
            "legal_document_assignments",
            sa.Column("id", sa.UUID(), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.Column("purpose", purpose_column, nullable=False),
            sa.Column(
                "document_id",
                sa.UUID(),
                sa.ForeignKey("legal_documents.id", ondelete="RESTRICT"),
                nullable=False,
            ),
            sa.Column(
                "updated_by_administrator_id",
                sa.UUID(),
                sa.ForeignKey("platform_administrators.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("purpose", name="uq_legal_assignment_purpose"),
        )
        op.create_index(
            "ix_legal_document_assignments_document_id",
            "legal_document_assignments",
            ["document_id"],
        )

    # Deliberately leave assignments empty. An administrator must explicitly
    # choose the immutable document for each functional purpose; matching keys
    # alone are not evidence that two document identities are interchangeable.


def downgrade() -> None:
    # This revision owns the assignment table. Remove the operational
    # configuration before earlier legal migrations remove their seeded
    # document identities; otherwise the foreign key correctly prevents that
    # older downgrade from deleting its documents. Legal versions,
    # acceptances and evidence are owned by their respective tables and are
    # not touched here.
    bind = op.get_bind()
    if sa.inspect(bind).has_table("legal_document_assignments"):
        op.drop_index(
            "ix_legal_document_assignments_document_id",
            table_name="legal_document_assignments",
        )
        op.drop_table("legal_document_assignments")
    purpose = postgresql.ENUM(
        "terms",
        "privacy",
        "cookies",
        "children_privacy",
        "founding_beta_terms",
        name="legal_document_purpose",
    )
    purpose.drop(bind, checkfirst=True)
