"""offer codes: their own purpose and limits (D-235)

Approved by Adhi on 19 December 2026 (D-235, option A, the outsider review's
DM1 and DM10): a direct offer's code is no longer a login code. It carries
its own purpose, so a login code can never accept an offer and an offer's
code signs no existing account in, and it is counted by limits of its own, never by the
number's login allowance. This migration:

- adds `otp_challenge.purpose`, `'login'` or `'direct_offer'`, NOT NULL with
  the server default `'login'`, so every existing row is a login code, as it
  always was, and adding it rewrites nothing (PostgreSQL 11 and later keep a
  constant default in the catalogue). Its allowed-values check is added NOT
  VALID and validated after the transaction (database.md section 6). The
  phone's index gains the purpose, so a phone's codes of one purpose are
  read from the index alone; the new index is built CONCURRENTLY and seen
  valid before the old one is dropped, so the table is never without one;
- creates `direct_offer_code`, new and empty, so its keys and indexes are
  made whole: one row per code asked for at an offer's link, holding the
  offer, the code it recorded and when. It counts an offer's codes for its
  whole life (3) and a creator's codes in a Tamil Nadu day across every
  number (10), and names the code that accepts the offer: only the latest
  code recorded for an offer can accept it. ON DELETE CASCADE on the offer:
  the rows are the offer's own. ON DELETE SET NULL on the code: codes are
  deleted after 24 hours (D-207), and the offer's count must outlive them.
  `otp_challenge_id` is unique (one code, one offer) and so indexed.

Re-runnable: the indexes are built after a commit (CONCURRENTLY cannot run in
a transaction), so a failure there leaves the rest done and the revision
unstamped; each step before it is skipped when already done.

Data impact: none. Every existing code becomes a login code, which is what
each was.

Downgrade: builds the old phone index first, CONCURRENTLY, then deletes the
offer codes (each was good for 5 minutes; kept, they would become login
codes) and drops the table, the check and the column, whose index goes with
it. Nothing is refused: the rows only count codes, and none of them is a
record anyone must be able to prove.

Revision ID: e14399d07e9f
Revises: 35180212908a
Create Date: 2026-12-19 17:55:12.415198

"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'e14399d07e9f'
down_revision: Union[str, None] = '35180212908a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Frozen here, rather than read from the models, so this migration means the
# same thing forever.
PURPOSES = ("login", "direct_offer")
PURPOSE_CHECK = "ck_otp_challenge_purpose_allowed"
OLD_INDEX = "ix_otp_challenge_phone_created_at"
NEW_INDEX = "ix_otp_challenge_phone_purpose_created_at"


def _drop_if_invalid(index: str) -> None:
    """Drop `index` if a failed CONCURRENTLY build left it INVALID, itself
    CONCURRENTLY, so a re-run never takes a lock that blocks the table's
    reads and writes; IF NOT EXISTS alone would keep the broken index.

    Asked from Python, not in a DO block: DROP INDEX CONCURRENTLY cannot run
    inside one. Offline SQL (for squawk) has no database to ask, and a fresh
    database has no broken index, so nothing is emitted there.
    """
    if context.is_offline_mode():
        return
    invalid = op.get_bind().execute(
        sa.text(
            "SELECT NOT indisvalid FROM pg_index "
            "WHERE indexrelid = to_regclass(:index)"
        ),
        {"index": index},
    ).scalar()
    if invalid:
        op.execute(f"DROP INDEX CONCURRENTLY {index}")


def upgrade() -> None:
    op.execute(
        "ALTER TABLE otp_challenge ADD COLUMN IF NOT EXISTS purpose "
        "VARCHAR(12) NOT NULL DEFAULT 'login'"
    )
    allowed = ", ".join(f"'{purpose}'" for purpose in PURPOSES)
    op.execute(
        "DO $$ BEGIN "
        "IF NOT EXISTS (SELECT 1 FROM pg_constraint "
        f"WHERE conname = '{PURPOSE_CHECK}') THEN "
        f"ALTER TABLE otp_challenge ADD CONSTRAINT {PURPOSE_CHECK} "
        f"CHECK (purpose IN ({allowed})) NOT VALID; "
        "END IF; END $$"
    )
    op.create_table(
        "direct_offer_code",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("uuidv7()"),
            nullable=False,
        ),
        sa.Column("direct_offer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("otp_challenge_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["direct_offer_id"],
            ["direct_offer.id"],
            name=op.f("fk_direct_offer_code_direct_offer_id_direct_offer"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["otp_challenge_id"],
            ["otp_challenge.id"],
            name=op.f("fk_direct_offer_code_otp_challenge_id_otp_challenge"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_direct_offer_code")),
        if_not_exists=True,
    )
    op.create_index(
        "ix_direct_offer_code_direct_offer_id_created_at",
        "direct_offer_code",
        ["direct_offer_id", "created_at"],
        unique=False,
        if_not_exists=True,
    )
    op.create_index(
        "ix_direct_offer_code_created_at",
        "direct_offer_code",
        ["created_at"],
        unique=False,
        if_not_exists=True,
    )
    op.create_index(
        "uq_direct_offer_code_otp_challenge_id",
        "direct_offer_code",
        ["otp_challenge_id"],
        unique=True,
        if_not_exists=True,
    )
    with op.get_context().autocommit_block():
        op.execute(f"ALTER TABLE otp_challenge VALIDATE CONSTRAINT {PURPOSE_CHECK}")
        _drop_if_invalid(NEW_INDEX)
        op.execute(
            f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {NEW_INDEX} "
            "ON otp_challenge (phone, purpose, created_at DESC)"
        )
        # The old index goes only once the new one is seen valid.
        op.execute(
            "DO $$ BEGIN "
            "IF NOT EXISTS (SELECT 1 FROM pg_index WHERE indexrelid = "
            f"to_regclass('{NEW_INDEX}') AND indisvalid) THEN "
            f"RAISE EXCEPTION '{NEW_INDEX} is not valid; {OLD_INDEX} kept'; "
            "END IF; END $$"
        )
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {OLD_INDEX}")


def downgrade() -> None:
    # The old index first, so the table is never without a phone index: the
    # column's drop below takes the new one with it.
    with op.get_context().autocommit_block():
        _drop_if_invalid(OLD_INDEX)
        op.execute(
            f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {OLD_INDEX} "
            "ON otp_challenge (phone, created_at DESC)"
        )
    op.drop_table("direct_offer_code", if_exists=True)
    op.execute("DELETE FROM otp_challenge WHERE purpose = 'direct_offer'")
    op.execute(f"ALTER TABLE otp_challenge DROP CONSTRAINT IF EXISTS {PURPOSE_CHECK}")
    op.execute("ALTER TABLE otp_challenge DROP COLUMN IF EXISTS purpose")
