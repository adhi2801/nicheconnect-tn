"""A session limited by a return (AU1), for tests of what it may see."""

import uuid
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.modules.auth import service
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import HOLDS_LIFT_AFTER, AccountReturn


def limited_headers(
    db: Session,
    account_id: uuid.UUID,
    *,
    opened: datetime,
    now: datetime,
    band: str = "stranger_possible",
) -> dict[str, str]:
    """The headers of a sign-in made at `now`, limited since `opened`."""
    found = AccountReturn(
        account_id=account_id,
        trigger="code_gap",
        band=band,
        opened_at=opened,
        last_code_login_before=opened - timedelta(days=40),
        holds_lift_at=opened + HOLDS_LIFT_AFTER if band == "stranger_unlawful" else None,
    )
    db.add(found)
    db.flush()
    made = service.issue_session(
        db,
        db.get_one(Account, account_id),
        uuid.uuid4(),
        now,
        untrusted_return_id=found.id,
    )
    db.commit()
    return {"Authorization": f"Bearer {made.access_token}"}
