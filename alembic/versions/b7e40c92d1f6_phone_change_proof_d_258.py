"""how a phone change was proved, and both accounts to one number (D-258)

Approved by Adhi on 31 December 2026. A person with a brand and a creator
account who loses the phone may ask to move both to the same new number at
once, and each move keeps how it was proved from the moment it was asked for.
On `account_phone_change` this migration:

- adds `role`, the account's own, filled from the account;
- adds `proved_by`: `code` (from the current number), `passkey` or `login` (an
  old login alone). A row already waiting is filled the careful way: an account
  that has a passkey, switched off or not, counts as proved by it, which takes
  no other account along. (Passkeys are off everywhere, so none has.)
- replaces the unique key on `new_phone` by one on `new_phone` and `role`,
  whose index is built CONCURRENTLY.

Each new check is added NOT VALID and validated after. Every step can be run
again, should a run stop half-way.

Data impact: none lost.

Downgrade: refuses while a change waits. Without `proved_by` the older code
would work its proof out again and could answer differently, and two accounts
waiting for one number would break the older key.

Revision ID: b7e40c92d1f6
Revises: e5b1c7d3a940
Create Date: 2026-12-31 18:40:00

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b7e40c92d1f6"
down_revision: str | Sequence[str] | None = "e5b1c7d3a940"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "account_phone_change"
UNIQUE = f"uq_{TABLE}_new_phone"
CHECKS = {
    "role_filled": "role IS NOT NULL",
    "proved_by_filled": "proved_by IS NOT NULL",
    f"ck_{TABLE}_role_allowed": "role IN ('brand', 'creator')",
    f"ck_{TABLE}_proved_by_fits": (
        "proved_by = 'passkey' OR (proved_by = 'code' AND NOT without_current_number) "
        "OR (proved_by = 'login' AND without_current_number)"
    ),
}


def _swap_key(columns: str) -> None:
    """Replace the unique key: its index is built without a lock, and the two
    change places in one statement, so no moment has neither."""
    op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {UNIQUE}_next")
    op.execute(f"CREATE UNIQUE INDEX CONCURRENTLY {UNIQUE}_next ON {TABLE} ({columns})")
    op.execute(
        f"ALTER TABLE {TABLE} DROP CONSTRAINT {UNIQUE}, "
        f"ADD CONSTRAINT {UNIQUE} UNIQUE USING INDEX {UNIQUE}_next"
    )


def upgrade() -> None:
    for column in ("role", "proved_by"):
        op.execute(f"ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS {column} VARCHAR(16)")
    op.execute(
        f"""
        UPDATE {TABLE} AS c SET role = a.role, proved_by = CASE
            WHEN EXISTS (SELECT 1 FROM passkey AS p WHERE p.account_id = c.account_id)
                THEN 'passkey'
            WHEN c.without_current_number THEN 'login'
            ELSE 'code' END
        FROM account AS a WHERE a.id = c.account_id
        """
    )
    for name, condition in CHECKS.items():
        op.execute(f"ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS {name}")
        op.execute(
            f"ALTER TABLE {TABLE} ADD CONSTRAINT {name} CHECK ({condition}) NOT VALID"
        )
    with op.get_context().autocommit_block():
        for name in CHECKS:
            op.execute(f"ALTER TABLE {TABLE} VALIDATE CONSTRAINT {name}")
        # Each validated check lets NOT NULL be set without reading the table.
        for column in ("role", "proved_by"):
            op.alter_column(TABLE, column, nullable=False)
            op.execute(f"ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS {column}_filled")
        _swap_key("new_phone, role")


def downgrade() -> None:
    waiting = op.get_bind().execute(sa.text(f"SELECT count(*) FROM {TABLE}")).scalar_one()
    if waiting:
        raise RuntimeError(
            f"{waiting} phone change(s) still waiting; without how each was proved "
            "they could take the wrong account along. Let them finish first."
        )
    with op.get_context().autocommit_block():
        _swap_key("new_phone")
    op.drop_column(TABLE, "proved_by")
    op.drop_column(TABLE, "role")
