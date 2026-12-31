"""The one card a limited session is shown for each older open deal (AU1)."""

import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.core.literals import ensure_same_values
from app.core.taxonomy import CURRENCY
from app.modules.deal_memo.deal_card_service import DUE_KINDS, DealCard
from app.modules.deal_memo.schemas import DealStageName

DueKind = Literal["work", "payment"]

ensure_same_values("DueKind", DueKind, DUE_KINDS)


class DealDueRead(BaseModel):
    """The next dated thing on a deal."""

    kind: DueKind = Field(
        description=(
            "`work`: the content, until it is approved. `payment`: the brand's "
            "payment to the creator, until the creator confirms it arrived. "
            "Clients tolerate values they do not know"
        )
    )
    due_on: date


class DealCardRead(BaseModel):
    """An older open deal, and nothing else about it: every other part of it
    is answered as not found until the sign-in is confirmed."""

    id: uuid.UUID
    campaign_title: str = Field(examples=["Pongal sweets launch"])
    stage: DealStageName = Field(
        description=(
            "Where the deal stands. `cancelled` only while its approved work is "
            "still owed its payment; never `finished` or `declined`"
        )
    )
    counterparty_name: str = Field(
        description="The other side's public name: the brand's, or the creator's",
        examples=["Thendral Sweets"],
    )
    fee_amount_paise: int | None = Field(
        description="In whole paise; null when the deal carries no fee"
    )
    currency: Literal["INR"] = CURRENCY
    due_next: DealDueRead | None = Field(
        description="What is due next, and when; null when nothing has a date yet"
    )


def to_card_read(card: DealCard) -> DealCardRead:
    return DealCardRead(
        id=card.memo.id,
        campaign_title=card.campaign_title,
        stage=card.found.stage,
        counterparty_name=card.counterparty_name,
        fee_amount_paise=card.memo.fee_amount_paise,
        due_next=(
            None
            if card.due_next is None
            else DealDueRead(kind=card.due_next[0], due_on=card.due_next[1])
        ),
    )
