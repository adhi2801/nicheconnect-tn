"""one open report per person, item and kind of complaint (D-269)

Approved by Adhi on 1 January 2027. There was one open report per person and
item whatever it was about, so an urgent complaint made while a slower one was
open was never recorded.

The new key is built without a lock before the old one goes, so no moment has
neither. Re-runnable: a build that failed halfway is dropped and built again.

Data impact: none; every row already fits the wider key.

Downgrade: refuses while anyone has two open reports about one item. One would
have to be deleted or closed unanswered, and the law gives each an answer.

Revision ID: a7d2c95e1b48
Revises: f6c1a9d4e257
Create Date: 2027-01-01 17:10:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a7d2c95e1b48"
down_revision: str | Sequence[str] | None = "f6c1a9d4e257"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PER_ITEM = "uq_report_open_per_reporter"
PER_KIND = "uq_report_open_per_reporter_category"
ITEM = "reporter_account_id, subject_kind, subject_id"


def _is_built(name: str) -> bool:
    """Whether an index is there and whole. Never when only the SQL is printed,
    where there is no database to ask."""
    if op.get_context().as_sql:
        return False
    found = op.get_bind().execute(
        sa.text(
            "SELECT count(*) FROM pg_index "
            "WHERE indexrelid = to_regclass(:name) AND indisvalid"
        ),
        {"name": name},
    )
    return bool(found.scalar_one())


def _swap_index(old: str, new: str, columns: str) -> None:
    with op.get_context().autocommit_block():
        if not _is_built(new):
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {new}")
            try:
                op.execute(
                    f"CREATE UNIQUE INDEX CONCURRENTLY {new} ON report ({columns}) "
                    "WHERE status = 'open'"
                )
            except Exception:
                # A failed build stays behind and may still refuse rows.
                op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {new}")
                raise
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {old}")


def upgrade() -> None:
    _swap_index(PER_ITEM, PER_KIND, f"{ITEM}, category")


def downgrade() -> None:
    if op.get_context().as_sql:
        raise RuntimeError("This downgrade reads the reports first: run it on a database.")
    doubled = (
        op.get_bind()
        .execute(
            sa.text(
                f"SELECT count(*) FROM (SELECT 1 FROM report WHERE status = 'open' "
                f"GROUP BY {ITEM} HAVING count(*) > 1) AS two"
            )
        )
        .scalar_one()
    )
    if doubled:
        raise RuntimeError(
            f"{doubled} item(s) have two open reports by one person; the older key "
            "allows one. Answer them first: a report is never dropped to fit it."
        )
    _swap_index(PER_KIND, PER_ITEM, ITEM)
