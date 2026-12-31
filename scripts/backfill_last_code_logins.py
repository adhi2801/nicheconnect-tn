"""Fill in when each older account last signed in with a phone code (AU1).

`account.last_code_login_at` is written at every trusted code login since AU1.
An account from before it has none, and reads as last signed in on the day it
was made, so an owner who signed in with a code last week would be asked to
prove it is them. This fills it in from the sign-ins already on record.

- Only from a sign-in a code proved, never a passkey's, and never one a return
  limits: that person may not be the owner.
- An account with no such sign-in is left as it is.
- A login that lands while this runs is newer, and is never overwritten.

At most 1,000 accounts to a transaction (database.md section 6). Safe to run
again, or after stopping halfway: what is filled in is skipped. Run it once
after the migration and **before returns are enforced**:

    uv run python -m scripts.backfill_last_code_logins
"""

import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

import app.db.models  # noqa: F401 — registers every table, as the app does
from app.db.session import SessionLocal
from app.modules.auth.models.account import Account
from app.modules.auth.models.auth_session import AuthSession

BATCH_SIZE = 1_000


def fill_in(
    open_session: Callable[[], AbstractContextManager[Session]],
    batch_size: int = BATCH_SIZE,
) -> int:
    """Fill in every account that lacks it. Returns how many were filled in."""
    filled = 0
    after: uuid.UUID | None = None
    while True:
        with open_session() as db:
            waiting = select(Account.id).where(Account.last_code_login_at.is_(None))
            if after is not None:
                waiting = waiting.where(Account.id > after)
            ids = list(db.scalars(waiting.order_by(Account.id).limit(batch_size)))
            if not ids:
                return filled
            filled += _fill_batch(db, ids)
            db.commit()
        after = ids[-1]


def _fill_batch(db: Session, account_ids: list[uuid.UUID]) -> int:
    # Rotation adds rows to a sign-in and removes none, so its earliest row is
    # the moment it was proven (`auth.service.logged_in_at`).
    signed_in = (
        select(AuthSession.account_id, func.min(AuthSession.created_at).label("at"))
        .where(
            AuthSession.account_id.in_(account_ids),
            AuthSession.passkey_at.is_(None),
            AuthSession.untrusted_return_id.is_(None),
        )
        .group_by(AuthSession.account_id, AuthSession.family_id)
        .subquery()
    )
    newest = (
        select(signed_in.c.account_id, func.max(signed_in.c.at).label("at"))
        .group_by(signed_in.c.account_id)
        .subquery()
    )
    return len(
        db.scalars(
            update(Account)
            .where(
                Account.id == newest.c.account_id, Account.last_code_login_at.is_(None)
            )
            .values(last_code_login_at=newest.c.at)
            .returning(Account.id)
            .execution_options(synchronize_session=False)
        ).all()
    )


def main() -> None:
    print(f"Filled in the last code login of {fill_in(SessionLocal)} accounts.")


if __name__ == "__main__":
    main()
