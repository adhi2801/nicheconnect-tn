"""What a limited session is shown of an account's work (AU1): the one rule.

Here, in `auth`, so every module above it seals the same way. The moment
comes from `dependencies.LimitedSince`; a trusted session has none.
"""

from datetime import datetime

from sqlalchemy import ColumnElement, true
from sqlalchemy.orm import InstrumentedAttribute


def began_since(
    began_at: InstrumentedAttribute[datetime] | ColumnElement[datetime],
    limited_since: datetime | None,
) -> ColumnElement[bool]:
    """Whether a row's work began at or after the moment a return opened.

    Always true for a trusted session (`limited_since` None). Ask it of the
    parent (the campaign, the deal), never of a child row's own date: a new
    application to an old campaign is still the owner's past. Put it in the
    query that finds the row, so an older one is missing like any other.
    """
    return true() if limited_since is None else began_at >= limited_since


def is_sealed(began_at: datetime, limited_since: datetime | None) -> bool:
    """`began_since`, turned round, for a row already read: whether its work is
    the owner's past. For something public too, which a limited session still
    sees as any stranger does, never as its owner."""
    return limited_since is not None and began_at < limited_since
