"""one dispute on a payment for each side, not one for both (D-263)

Approved by Adhi on 31 December 2026. A brand could raise the only one, withdraw
it, and leave the creator unable to raise theirs.

The new key is built without a lock and takes the old one's place in one
statement, so no moment has neither. Re-runnable: a failure before the swap
leaves the old key standing, and one after it, before the revision is stamped,
finds the new key there and stops.

Data impact: none; every row already fits the wider key.

Downgrade: refuses while any payment has two disputes. One would have to be
deleted, and a dispute is a record both sides may rely on.

Revision ID: f6c1a9d4e257
Revises: e4b8d0f6a123
Create Date: 2026-12-31 23:50:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import context, op

revision: str = "f6c1a9d4e257"
down_revision: str | Sequence[str] | None = "e4b8d0f6a123"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ONE_FOR_BOTH = "uq_dispute_payment_status_id"
ONE_EACH = "uq_dispute_payment_side"


def _is_there(name: str) -> bool:
    """Whether a key is there already. Never when only the SQL is printed,
    where there is no database to ask."""
    if context.is_offline_mode():
        return False
    found = op.get_bind().execute(
        sa.text(
            "SELECT count(*) FROM pg_constraint "
            "WHERE conrelid = 'dispute'::regclass AND conname = :name"
        ),
        {"name": name},
    )
    return bool(found.scalar_one())


def _swap_key(old: str, new: str, columns: str) -> None:
    with op.get_context().autocommit_block():
        if _is_there(new):
            return
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {new}_next")
        op.execute(f"CREATE UNIQUE INDEX CONCURRENTLY {new}_next ON dispute ({columns})")
        op.execute(
            f"ALTER TABLE dispute DROP CONSTRAINT {old}, "
            f"ADD CONSTRAINT {new} UNIQUE USING INDEX {new}_next"
        )


def upgrade() -> None:
    _swap_key(ONE_FOR_BOTH, ONE_EACH, "payment_status_id, opened_by")


def downgrade() -> None:
    doubled = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT count(*) FROM (SELECT 1 FROM dispute "
                "GROUP BY payment_status_id HAVING count(*) > 1) AS two"
            )
        )
        .scalar_one()
    )
    if doubled:
        raise RuntimeError(
            f"{doubled} payment(s) have a dispute from each side; the older key "
            "allows one, and a dispute is never deleted to fit it."
        )
    _swap_key(ONE_EACH, ONE_FOR_BOTH, "payment_status_id")
