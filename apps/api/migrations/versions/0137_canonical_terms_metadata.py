"""Restore mandatory metadata for the canonical Terms identity."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0137_canonical_terms_metadata"
down_revision: str | None = "0136_legal_document_assignments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 0135 may have promoted a legacy row in place before 0109's metadata
    # update could match it. Correct only the canonical identity; preserve all
    # versions, acceptances, evidence and content unchanged.
    op.execute(
        sa.text(
            """
            UPDATE legal_documents
               SET acceptance_required = TRUE
             WHERE key = 'terms'
            """
        )
    )


def downgrade() -> None:
    # Do not weaken the mandatory Terms policy during rollback.
    return
