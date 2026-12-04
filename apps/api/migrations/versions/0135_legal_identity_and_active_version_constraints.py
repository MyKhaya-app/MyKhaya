"""Preserve legal identities and enforce one active legal version."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0135_legal_identity_active"
down_revision: str | None = "0134_app_themes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()

    # The enum is additive. Existing rows retain their exact status and IDs.
    bind.execute(
        sa.text("ALTER TYPE legal_document_version_status ADD VALUE IF NOT EXISTS 'unpublished'")
    )

    # Do not infer identity equivalence from keys. Both `terms` and
    # `terms_and_conditions` may be legitimate independent registries; their
    # versions, acceptances and evidence must never be moved or archived by a
    # migration. Functional assignment is the explicit reconciliation point.

    # Repair pre-existing duplicate published/scheduled rows deterministically
    # before adding the database uniqueness guards. The newest immutable
    # sequence remains active; older rows become historical superseded rows.
    bind.execute(
        sa.text(
            """
            WITH ranked AS (
                SELECT id, document_id, is_test, status,
                       row_number() OVER (
                           PARTITION BY document_id, is_test, status
                           ORDER BY version_sequence DESC, created_at DESC, id DESC
                       ) AS position
                  FROM legal_document_versions
                 WHERE status IN ('published', 'scheduled')
            ), winners AS (
                SELECT id, document_id, is_test, status
                  FROM ranked
                 WHERE position = 1
            )
            UPDATE legal_document_versions AS version
               SET status = 'superseded',
                   superseded_at = COALESCE(superseded_at, now()),
                   superseded_by_version_id = winner.id
              FROM ranked duplicate
              JOIN winners winner
                ON winner.document_id = duplicate.document_id
               AND winner.is_test = duplicate.is_test
               AND winner.status = duplicate.status
             WHERE version.id = duplicate.id
               AND duplicate.position > 1
               AND version.id <> winner.id
            """
        )
    )

    op.create_index(
        "uq_legal_active_published_version",
        "legal_document_versions",
        ["document_id", "is_test"],
        unique=True,
        postgresql_where=sa.text("status = 'published'"),
    )
    op.create_index(
        "uq_legal_scheduled_version",
        "legal_document_versions",
        ["document_id", "is_test"],
        unique=True,
        postgresql_where=sa.text("status = 'scheduled'"),
    )


def downgrade() -> None:
    # Do not reverse the identity reconciliation or legal history. PostgreSQL
    # enum values cannot be safely removed once rows may use them.
    op.drop_index("uq_legal_scheduled_version", table_name="legal_document_versions")
    op.drop_index("uq_legal_active_published_version", table_name="legal_document_versions")
