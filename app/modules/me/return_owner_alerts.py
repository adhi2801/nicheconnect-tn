"""Telling an account's owner that a sign-in to it was limited (AU1).

Someone new may be holding their number. They hear at once, on every device
signed in before and in every browser with alerts on, and again a week before
some of the limits would lift by themselves, in the one band where they do.

- **The limited sign-in never sees it:** a notice about the account itself is
  kept from it (`notifications.service`), and it can turn no alerts on.
- **Settled or locked first, nobody is warned of a day that no longer comes.**
- **Proved, they are told how,** so a proof that was not theirs is never silent.
- **Once each:** as `return_team_alerts`, whose rows these sit beside.

An owner with no device still signed in and no alerts on hears nothing here;
the backup email is what reaches them.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.clock import india_date
from app.core.deadline import Deadline
from app.modules.auth.models.account_return import AccountReturn
from app.modules.me.return_team_alerts import take_one
from app.modules.notifications import service as notifications

LIMITED = "sign_in_limited"
ENDING = "sign_in_limits_ending"
PROVED = "sign_in_proved"
PROOFS = ("passkey", "pass", "domain", "vouch")


@dataclass(frozen=True)
class OwnerAlertRun:
    told: int = 0
    settled: int = 0


def tell_owners(
    open_session: Callable[[], AbstractContextManager[Session]],
    now: datetime,
    budget: Deadline | None = None,
) -> OwnerAlertRun:
    """Every waiting row, oldest first, each in a transaction of its own."""
    told = settled = 0
    while budget is None or not budget.expired():
        with open_session() as db:
            taken = take_one(db, "account", now)
            if taken is None:
                break
            alert, found = taken
            what = _what_to_say(alert.kind, found, now)
            if what is None:
                db.delete(alert)
                settled += 1
            else:
                kind, details = what
                notifications.record_many(
                    db,
                    notification_type=kind,
                    now=now,
                    to=[(found.account_id, details)],
                )
                alert.sent_at = now
                alert.updated_at = now
                told += 1
            db.commit()
    return OwnerAlertRun(told, settled)


def _what_to_say(
    kind: str, found: AccountReturn, now: datetime
) -> tuple[str, dict[str, Any]] | None:
    if kind == "settled":
        # A vouch leaves the return open while it still limits another.
        how = found.closed_by if found.closed_by in PROOFS else "vouch"
        return PROVED, {"how": how, "was_locked": found.locked_at is not None}
    if found.closed_at is not None:
        return None
    if kind == "opened":
        return LIMITED, {}
    # The owner has answered a locked one; a day already past is no warning.
    if found.locked_at is not None or found.holds_lift_at is None:
        return None
    if found.holds_lift_at <= now:
        return None
    return ENDING, {"ends_on": india_date(found.holds_lift_at).isoformat()}
