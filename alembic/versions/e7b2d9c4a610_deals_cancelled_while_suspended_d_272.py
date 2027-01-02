"""whether the creator was suspended when the brand cancelled (D-272)

Approved by Adhi on 2 January 2027. Adds `deal_memo.cancelled_while_suspended`:
a deal the brand cancelled while its creator was locked out is not counted
against the brand. Lifting a suspension forgets its date, so it is kept here.

Data impact: false for every deal there is, at once, with no row rewritten. Nobody
can say it of deals cancelled before; no real deal exists yet.

The check is added NOT VALID and validated after the transaction (database.md
section 6). Re-runnable: a failure while validating leaves the rest done and the
revision unstamped, and each step is skipped or repeated safely.

Downgrade: refuses while any deal says so, as the brand would then be marked for it
and nothing else remembers. Otherwise drops the column.

Revision ID: e7b2d9c4a610
Revises: c6a4e2d81f57
Create Date: 2027-01-02 17:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e7b2d9c4a610"
down_revision: str | Sequence[str] | None = "c6a4e2d81f57"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHECK = "ck_deal_memo_suspended_only_if_brand_cancelled"


def upgrade() -> None:
    op.execute(
        "ALTER TABLE deal_memo ADD COLUMN IF NOT EXISTS"
        " cancelled_while_suspended boolean NOT NULL DEFAULT false"
    )
    op.execute(f"ALTER TABLE deal_memo DROP CONSTRAINT IF EXISTS {CHECK}")
    op.execute(
        f"ALTER TABLE deal_memo ADD CONSTRAINT {CHECK} CHECK ("
        "NOT cancelled_while_suspended OR (cancellation_kind IS NOT NULL"
        " AND cancellation_kind = 'cancelled_by_brand')) NOT VALID"
    )
    with op.get_context().autocommit_block():
        op.execute(f"ALTER TABLE deal_memo VALIDATE CONSTRAINT {CHECK}")


def downgrade() -> None:
    kept = (
        op.get_bind()
        .execute(
            sa.text("SELECT count(*) FROM deal_memo WHERE cancelled_while_suspended")
        )
        .scalar_one()
    )
    if kept:
        raise RuntimeError(
            f"{kept} deal(s) were cancelled while their creator was suspended. Without "
            "this column each would count against its brand, and nothing else "
            "remembers it; clear them deliberately, as the owner, if that is intended."
        )
    op.execute(f"ALTER TABLE deal_memo DROP CONSTRAINT IF EXISTS {CHECK}")
    op.execute("ALTER TABLE deal_memo DROP COLUMN IF EXISTS cancelled_while_suspended")
