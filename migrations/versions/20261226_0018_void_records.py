"""Let metrics, symptoms and health reports be voided without deleting them."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261226_0018"
down_revision: str | None = "20260910_0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("health_metrics", "symptom_logs", "health_reports")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(table, sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    # Without the column every voided record would count again, so stop and let the
    # owner restore (or keep) them first instead of bringing wrong values back.
    for table in _TABLES:
        voided = op.get_bind().scalar(
            sa.select(sa.literal(1))
            .select_from(sa.table(table, sa.column("voided_at")))
            .where(sa.column("voided_at").is_not(None))
            .limit(1)
        )
        if voided is not None:
            raise RuntimeError("VOIDED_RECORDS_DOWNGRADE_BLOCKED")

    for table in reversed(_TABLES):
        op.drop_column(table, "voided_at")
