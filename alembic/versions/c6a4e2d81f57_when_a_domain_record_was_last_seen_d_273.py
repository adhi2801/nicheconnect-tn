"""when a brand's domain record was last seen (D-273)

Approved by Adhi on 2 January 2027. Adds `brand_domain.last_found_at`: when both
resolvers last saw the brand's record, which creators are shown as the last
check; and `brand_domain.silent_since`: when the domain's own servers went silent,
with no other answer since. A verified domain lapses by these two.

Data impact: every claim ever verified gets a value, in one statement: a brand
has one claim, and no real brand exists yet. It is the last check's time when
that check saw the record, and when it was verified otherwise, the last moment
we can be sure of. `silent_since` starts empty: no check has said it yet.

The checks are added NOT VALID and validated after the transaction
(database.md section 6). Re-runnable: a failure while validating leaves the rest
done and the revision unstamped, and each step is skipped or repeated safely.

Code from before this migration cannot verify a domain, or claim one again, once
it has run: nothing is deployed yet, so the two never meet (database.md section 6
keeps the slower way for tables with real data).

Downgrade: drops both columns. Nothing else is lost: the last check, its result and
when it was verified stay.

Revision ID: c6a4e2d81f57
Revises: b3f8a1c6d290
Create Date: 2027-01-02 13:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

revision: str = "c6a4e2d81f57"
down_revision: str | Sequence[str] | None = "b3f8a1c6d290"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHECKS = (
    (
        "ck_brand_domain_found_once_verified",
        "(last_found_at IS NULL) = (verified_at IS NULL)",
    ),
    (
        "ck_brand_domain_found_since_verified",
        "last_found_at IS NULL OR last_found_at >= verified_at",
    ),
    (
        "ck_brand_domain_silent_since_seen",
        "silent_since IS NULL"
        " OR (last_found_at IS NOT NULL AND silent_since >= last_found_at)",
    ),
)


def upgrade() -> None:
    op.execute(
        "ALTER TABLE brand_domain ADD COLUMN IF NOT EXISTS last_found_at timestamptz,"
        " ADD COLUMN IF NOT EXISTS silent_since timestamptz"
    )
    op.execute(
        "UPDATE brand_domain SET last_found_at = CASE WHEN last_result = 'found'"
        " THEN greatest(last_checked_at, verified_at) ELSE verified_at END"
        " WHERE verified_at IS NOT NULL AND last_found_at IS NULL"
    )
    for name, condition in CHECKS:
        op.execute(f"ALTER TABLE brand_domain DROP CONSTRAINT IF EXISTS {name}")
        op.execute(
            f"ALTER TABLE brand_domain ADD CONSTRAINT {name}"
            f" CHECK ({condition}) NOT VALID"
        )
    with op.get_context().autocommit_block():
        for name, _ in CHECKS:
            op.execute(f"ALTER TABLE brand_domain VALIDATE CONSTRAINT {name}")


def downgrade() -> None:
    for name, _ in CHECKS:
        op.execute(f"ALTER TABLE brand_domain DROP CONSTRAINT IF EXISTS {name}")
    op.execute(
        "ALTER TABLE brand_domain DROP COLUMN IF EXISTS last_found_at,"
        " DROP COLUMN IF EXISTS silent_since"
    )
