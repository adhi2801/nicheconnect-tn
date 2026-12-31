"""payments found by the number in their UPI reference (D-260)

A brand that gives one UPI reference for two creators' payments is asked to
check it, and both creators are told. That looks for a payment by the
number in its reference, and without an index read every payment there is: 734 ms
with 105,000 of them, 0.9 ms with these two (31 December 2026, one laptop).

One index for the reference a payment was marked sent with, one for the
reference of the rest; each only for UPI, the only method compared. The
expression is written exactly as `payment_status/same_reference.py` asks it: twelve or
more digits in a row, or twelve in even groups, a mobile number last.

Both are built CONCURRENTLY, so payments are never blocked. One left half
built by a run that stopped is dropped first, so it can be run again. Locks:
SHARE UPDATE EXCLUSIVE only.

Data impact: none. Downgrade drops both and loses nothing.

Revision ID: c91f4e7a2b60
Revises: b7e40c92d1f6
Create Date: 2026-12-31 20:30:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c91f4e7a2b60"
down_revision: str | Sequence[str] | None = "b7e40c92d1f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here, rather than read from the models, so this migration means the
# same thing forever.
NOT_A_MOBILE = "(?!91[6-9][0-9]{9}(?![0-9]))"
IN_A_ROW = "(?<![0-9])" + NOT_A_MOBILE + "[0-9]{12,}"
AT_ALL = "[0-9]{12,}"
IN_GROUPS = (
    "(?<![0-9])" + NOT_A_MOBILE + "(?:[0-9]{4}[ ./:#_-]{0,3}[0-9]{4}[ ./:#_-]{0,3}[0-9]{4}"
    "|[0-9]{6}[ ./:#_-]{0,3}[0-9]{6}"
    "|[0-9]{3}[ ./:#_-]{0,3}[0-9]{3}[ ./:#_-]{0,3}[0-9]{3}[ ./:#_-]{0,3}[0-9]{3})(?![0-9])"
)

INDEXES = {
    "ix_payment_status_upi_digits": ("reference", "method"),
    "ix_payment_status_rest_upi_digits": ("rest_reference", "rest_method"),
}


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for name, (reference, method) in INDEXES.items():
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
            op.execute(
                f"CREATE INDEX CONCURRENTLY {name} ON payment_status"
                f" (coalesce(substring({reference}, '{IN_A_ROW}'),"
                f" regexp_replace(substring({reference}, '{IN_GROUPS}'),"
                f" '[^0-9]', '', 'g'), substring({reference}, '{AT_ALL}')))"
                f" WHERE {method} = 'upi'"
            )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        for name in INDEXES:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
