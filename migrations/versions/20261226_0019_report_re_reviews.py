"""Let the file of a voided health report be reviewed again."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261226_0019"
down_revision: str | None = "20261226_0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _require_foreign_keys_off() -> None:
    # SQLite rebuilds a table to drop its constraint. With foreign keys on, dropping the
    # old copy would delete every observation that belongs to it.
    bind = op.get_bind()
    if bind.dialect.name == "sqlite" and bind.scalar(sa.text("PRAGMA foreign_keys")):
        raise RuntimeError("REPORT_RE_REVIEW_MIGRATION_NEEDS_FOREIGN_KEYS_OFF")


def upgrade() -> None:
    _require_foreign_keys_off()
    with op.batch_alter_table("health_reports") as batch_op:
        batch_op.drop_constraint("uq_health_reports_person_sha256", type_="unique")
    # A voided report keeps its row, and the same results may be confirmed again.
    op.create_index(
        "uq_health_reports_person_active_sha256",
        "health_reports",
        ["person_id", "canonical_sha256"],
        unique=True,
        postgresql_where=sa.text("voided_at IS NULL"),
        sqlite_where=sa.text("voided_at IS NULL"),
    )

    with op.batch_alter_table("report_intakes") as batch_op:
        batch_op.add_column(sa.Column("previous_intake_id", sa.Uuid(as_uuid=True), nullable=True))
        batch_op.create_foreign_key(
            "fk_report_intakes_previous_intake_id_report_intakes",
            "report_intakes",
            ["previous_intake_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.drop_constraint("uq_report_intakes_person_file_sha256", type_="unique")
    # One first review for each file, and one re-review after each voided review.
    op.create_index(
        "uq_report_intakes_person_file_first_review",
        "report_intakes",
        ["person_id", "file_sha256"],
        unique=True,
        postgresql_where=sa.text("previous_intake_id IS NULL"),
        sqlite_where=sa.text("previous_intake_id IS NULL"),
    )
    op.create_index(
        "uq_report_intakes_previous_intake_id",
        "report_intakes",
        ["previous_intake_id"],
        unique=True,
    )


def downgrade() -> None:
    # The old schema has room for one review and one report for each file, so stop
    # instead of dropping either side of a re-review.
    re_reviewed = op.get_bind().scalar(
        sa.select(sa.literal(1))
        .select_from(sa.table("report_intakes", sa.column("previous_intake_id")))
        .where(sa.column("previous_intake_id").is_not(None))
        .limit(1)
    )
    if re_reviewed is not None:
        raise RuntimeError("REPORT_RE_REVIEW_DOWNGRADE_BLOCKED")
    _require_foreign_keys_off()

    op.drop_index("uq_report_intakes_previous_intake_id", table_name="report_intakes")
    op.drop_index("uq_report_intakes_person_file_first_review", table_name="report_intakes")
    with op.batch_alter_table("report_intakes") as batch_op:
        batch_op.drop_constraint(
            "fk_report_intakes_previous_intake_id_report_intakes", type_="foreignkey"
        )
        batch_op.drop_column("previous_intake_id")
        batch_op.create_unique_constraint(
            "uq_report_intakes_person_file_sha256", ["person_id", "file_sha256"]
        )

    op.drop_index("uq_health_reports_person_active_sha256", table_name="health_reports")
    with op.batch_alter_table("health_reports") as batch_op:
        batch_op.create_unique_constraint(
            "uq_health_reports_person_sha256", ["person_id", "canonical_sha256"]
        )
