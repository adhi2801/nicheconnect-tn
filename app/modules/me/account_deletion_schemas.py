"""Response shapes for deleting your account (item 6, D-122)."""

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.core.literals import ensure_same_values
from app.modules.me.account_deletion_registry import KEPT

KeptKindName = Literal[
    "deal_record",
    "payment_record",
    "dispute",
    "proof_file",
    "report",
    "takedown",
    "admin_log",
]

ensure_same_values("KeptKindName", KeptKindName, tuple(kind.kind for kind in KEPT))

# The deals shown as holding a deletion: enough to find and finish them,
# with the full count beside; GET /api/v1/deal-memos lists them all.
MAX_UNFINISHED_SHOWN = 20


class KeptKindRead(BaseModel):
    """One kind of record kept after the account is deleted."""

    kind: KeptKindName = Field(
        description="Clients tolerate kinds they do not know (backend.md section 2)"
    )
    what: str = Field(description="What it holds, in plain words, safe to show")
    kept_for_days: int | None = Field(
        description=(
            "How many days it is kept after the account is deleted. Null: "
            "kept, as the law may require, until a period is set; we do not "
            "guess one"
        )
    )


class DeletionHoldRead(BaseModel):
    """One deal holding the deletion, and the day it lets go by itself."""

    memo_id: uuid.UUID
    ends_on: date | None = Field(
        description=(
            "The day this deal stops holding you though nobody does anything "
            "more; a brand may ask from 30 days before it. Null: only finishing "
            "the deal or saying you have paid does, or a dispute is open, which "
            "ends within 30 days"
        )
    )


class AccountDeletionRead(BaseModel):
    """Where deleting your account stands, and what would hold or survive it."""

    status: Literal["none", "waiting", "held"] = Field(
        description=(
            "`none`: not asked for, or cancelled. `waiting`: it takes effect at "
            "`takes_effect_at`. `held`: its 30 days are over, but a deal "
            "begun meanwhile is not finished; it takes effect once it is, "
            "within 15 minutes. Cancel either with `DELETE /api/v1/me/deletion`"
        )
    )
    requested_at: datetime | None
    takes_effect_at: datetime | None = Field(
        description=(
            "30 days after it was asked for. Until then everything works as "
            "before, and you can cancel with no code"
        )
    )
    unfinished_deals: int = Field(
        description=(
            "Your deals not yet finished, declined or cancelled, or with a "
            "payment dispute open, or approved work not yet confirmed as paid. "
            "Not one whose money you, its creator, say has not arrived, unless a "
            "dispute about it is open. Asking is refused while any is, and an "
            "erasure is held by one begun meanwhile. Once you have asked, a "
            "dispute alone holds nothing. A brand is let go 90 days after it "
            "said it paid, or after the creator's account was deleted; a creator, "
            "14 days after a payment not marked sent was due, and at once of a "
            "memo that waits on the brand"
        )
    )
    unfinished_deal_ids: list[uuid.UUID] = Field(
        description=f"The memos of the first {MAX_UNFINISHED_SHOWN} of them, by id"
    )
    holds: list[DeletionHoldRead] = Field(
        description="The same deals, each with the day it lets go by itself"
    )
    kept: list[KeptKindRead] = Field(
        description=(
            "What is kept after deletion, because a law may require it. "
            "Everything else about you is erased, and your name, handle and "
            "number go from the deals the other side keeps"
        )
    )
