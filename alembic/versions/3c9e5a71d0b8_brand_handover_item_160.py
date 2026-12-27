"""brand hand-overs, so debts follow the person (item 160, part 0)

A brand's owner could hand it to another account of their own, debts and all,
and open a clean brand the same minute. This migration creates
`brand_handover`, one row per hand-over: which brand, who handed it over, from
when they had owned it (NULL: from the start), and when they handed it over.
A brand's payment record then also counts the unsettled deals its present
owner agreed while they owned a brand they handed over.

New and empty, so it is made whole. ON DELETE: CASCADE from the brand (with no
brand there are no deals left to owe on; a brand with deals cannot be deleted)
and from the former owner's account (the row is about them alone). Each
foreign key has its own index.

Data impact: none on existing rows. Hand-overs made before this are not
filled in: there are no users yet.

Downgrade: refuses while any hand-over is recorded, since nothing else says
who handed a brand over; otherwise drops the table.

Revision ID: 3c9e5a71d0b8
Revises: 7d1b6f0c2e94
Create Date: 2026-12-27 17:30:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "3c9e5a71d0b8"
down_revision: Union[str, None] = "7d1b6f0c2e94"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "brand_handover",
        sa.Column("id", sa.UUID(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("brand_id", sa.UUID(), nullable=False),
        sa.Column("former_owner_account_id", sa.UUID(), nullable=False),
        sa.Column("owned_from", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint(
            "owned_from IS NULL OR owned_from <= created_at",
            name=op.f("ck_brand_handover_owned_before_handed"),
        ),
        sa.ForeignKeyConstraint(
            ["brand_id"],
            ["brand.id"],
            name=op.f("fk_brand_handover_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["former_owner_account_id"],
            ["account.id"],
            name=op.f("fk_brand_handover_former_owner_account_id_account"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_brand_handover")),
    )
    op.create_index("ix_brand_handover_brand_id", "brand_handover", ["brand_id"])
    op.create_index(
        "ix_brand_handover_former_owner_account_id",
        "brand_handover",
        ["former_owner_account_id"],
    )


def downgrade() -> None:
    held = op.get_bind().scalar(sa.text("SELECT count(*) FROM brand_handover"))
    if held:
        raise RuntimeError(
            f"{held} brand hand-overs are recorded; dropping them would let debts "
            "leave the person who agreed them. Remove them deliberately first."
        )
    op.drop_table("brand_handover")
