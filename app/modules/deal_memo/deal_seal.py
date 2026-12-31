"""Which deals a limited session is shown (AU1): one rule for every deal read."""

from datetime import datetime

from sqlalchemy import ColumnElement, func

from app.modules.auth.return_seal import began_since, is_sealed
from app.modules.deal_memo.models import DealMemo


def deal_began_since(limited_since: datetime | None) -> ColumnElement[bool]:
    """Whether a deal began at or after the moment a return opened.

    Always true for a trusted session. A deal began when its memo was made,
    or when its terms were sent if that was earlier: a direct offer's memo is
    made on acceptance, but its record starts the day the offer went out.
    Everything on a deal (its files, notes, payment, dispute) goes by this,
    whatever its own date.
    """
    return began_since(func.least(DealMemo.created_at, DealMemo.sent_at), limited_since)


def deal_is_sealed(memo: DealMemo, limited_since: datetime | None) -> bool:
    """`deal_began_since`, turned round, for a deal already read."""
    began = min(memo.created_at, memo.sent_at or memo.created_at)
    return is_sealed(began, limited_since)
