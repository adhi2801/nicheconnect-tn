"""no phone number inside a UPI ID (D-256)

The old check refused a UPI ID that is a mobile number and nothing else, so
`9876543210-2@ybl` still showed a brand the creator's number. The new one
refuses a whole mobile number anywhere in the name, with dots, dashes or
underscores between its digits or not.

Each new check is added NOT VALID and validated after that commits, so
nobody waits to save meanwhile (database.md section 6, D-050).

Data impact: none expected, since UPI IDs have never been switched on. A row
that breaks the new rule stops the validation, with the check already in
force for every new write: a person's consented detail is not ours to delete
or rewrite here. Every later release stops at this migration too, until a
founder decides what happens to that row; running it again is then safe.

Downgrade: puts the old check back; every row that passes the new one
passes it.

Revision ID: 8d4b27e6c0f9
Revises: c3e8a1f57b20
Create Date: 2026-12-30 20:50:00

"""

from collections.abc import Sequence

from alembic import op

revision: str = "8d4b27e6c0f9"
down_revision: str | Sequence[str] | None = "c3e8a1f57b20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("creator_upi", "creator_upi_change")
WHOLE_NAME = "^(91)?[6-9][0-9]{9}$"
ANYWHERE = "[6-9]([._-]*[0-9]){9}"


def _check(pattern: str) -> None:
    for table in TABLES:
        name = f"ck_{table}_upi_id_not_a_phone_number"
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")
        op.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT {name} "
            f"CHECK (split_part(upi_id, '@', 1) !~ '{pattern}') NOT VALID"
        )
    with op.get_context().autocommit_block():
        for table in TABLES:
            op.execute(
                f"ALTER TABLE {table} VALIDATE CONSTRAINT "
                f"ck_{table}_upi_id_not_a_phone_number"
            )


def upgrade() -> None:
    _check(ANYWHERE)


def downgrade() -> None:
    _check(WHOLE_NAME)
