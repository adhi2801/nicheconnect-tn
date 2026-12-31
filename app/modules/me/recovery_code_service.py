"""Making and using recovery codes, and telling the owner (AU1).

The rules of a code are `auth.recovery_codes`. Making a set is a change a
thief would want, so it needs a second check and a login at least a week old,
or the account's first, or a passkey's own approval (D-109, D-113, D-246).
"""

import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from app.modules.auth import login_age, recovery_codes
from app.modules.auth import service as login
from app.modules.auth import step_up_service as step_ups
from app.modules.auth.exceptions import RoleNotAllowed
from app.modules.auth.models.account import Account
from app.modules.auth.recovery_codes import RecoveryCodesState
from app.modules.notifications import service as notifications

ROLES = ("brand", "creator")


def ensure_may_make(
    db: Session, account: Account, authenticated_at: datetime | None, now: datetime
) -> None:
    """Raises RecoveryCodesNotOpen, RoleNotAllowed and LoginTooRecent."""
    recovery_codes.ensure_open()
    if account.role not in ROLES:
        raise RoleNotAllowed()
    login_age.ensure_may_redirect_money(db, account.id, authenticated_at, now)


def make(
    db: Session,
    account: Account,
    step_up_code: str | None,
    authenticated_at: datetime | None,
    now: datetime,
) -> list[str]:
    """A new set, with a code for `make_recovery_codes`. Commits. Raises what
    `ensure_may_make` and step_up_service.consume raise."""
    ensure_may_make(db, account, authenticated_at, now)
    step_ups.consume(db, account, "make_recovery_codes", "", step_up_code, now)
    login.lock_sessions_of(db, account.id)
    codes = recovery_codes.make_set(db, account.id, now)
    notifications.record(
        db, account_id=account.id, notification_type="recovery_codes_made", now=now
    )
    db.commit()
    return codes


def use(
    db: Session, account: Account, session_id: uuid.UUID, code: str, now: datetime
) -> RecoveryCodesState:
    """Prove this limited sign-in with a code, and say how many are left. Commits."""
    recovery_codes.ensure_open()
    recovery_codes.confirm(db, account.id, session_id, code, now)
    db.flush()
    state = recovery_codes.state_of(db, account.id)
    notifications.record(
        db,
        account_id=account.id,
        notification_type="recovery_code_used",
        now=now,
        details={"left": state.left},
    )
    db.commit()
    return state
