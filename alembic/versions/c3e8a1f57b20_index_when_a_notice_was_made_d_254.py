"""index when a notice was made (D-254)

The alert planner looks every minute for notices of the last day that no
browser has been sent yet. Without this it reads the whole table, which only
grows. Approved by Adhi on 30 December 2026.

Built CONCURRENTLY, so nobody waits to write a notice meanwhile. A failed
build leaves an invalid index behind, which IF NOT EXISTS would keep, so one
found invalid is dropped first.

Data impact: none. Downgrade: drops the index.

Revision ID: c3e8a1f57b20
Revises: 6b1f0e93c7a4
Create Date: 2026-12-30 20:20:00

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import context, op

revision: str = "c3e8a1f57b20"
down_revision: str | Sequence[str] | None = "6b1f0e93c7a4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEX = "ix_notification_created_at"


def upgrade() -> None:
    with op.get_context().autocommit_block():
        if not context.is_offline_mode():
            invalid = (
                op.get_bind()
                .execute(
                    sa.text(
                        "SELECT NOT indisvalid FROM pg_index "
                        "WHERE indexrelid = to_regclass(:index)"
                    ),
                    {"index": INDEX},
                )
                .scalar()
            )
            if invalid:
                op.execute(f"DROP INDEX CONCURRENTLY {INDEX}")
        op.execute(
            f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {INDEX} ON notification (created_at)"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {INDEX}")
