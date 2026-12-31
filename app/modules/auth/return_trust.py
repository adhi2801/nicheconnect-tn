"""Trusting a sign-in that a return limited, once somebody proved it (AU1).

Three proofs trust a sign-in after it was made: an earlier sign-in vouching for
it (`return_vouch`), which trusts that one and touches no other; and the
brand's website domain proven afresh (`profiles.return_domain`) or a recovery
code (`recovery_codes`), which settle whose account it is, so every other
sign-in the return let in ends. An older
passkey settles it at the sign-in itself (`return_service`).
"""

from datetime import datetime

from sqlalchemy import delete, func, update
from sqlalchemy.orm import Session

from app.modules.auth import return_service
from app.modules.auth import service as login
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import AccountReturn
from app.modules.auth.models.auth_session import AuthSession
from app.modules.auth.models.passkey import PasskeyReset


def trust(db: Session, target: AuthSession, now: datetime) -> None:
    """Lift the limit from one sign-in, whole. The caller holds the account's
    sessions (`service.lock_sessions_of`) and commits."""
    signed_in_at = login.logged_in_at(db, target.family_id)
    by_code = target.passkey_at is None
    account_id = target.account_id
    # Every row of it: one left would still limit the whole sign-in.
    db.execute(
        update(AuthSession)
        .where(AuthSession.family_id == target.family_id)
        .values(
            untrusted_return_id=None,
            domain_check_requested_at=None,
            sign_in_acknowledged_at=now,
            updated_at=now,
        )
    )
    if by_code:
        # The owner had the number when that code arrived, so the next gap is
        # counted from then. Never moved back;
        # none recorded is ignored by GREATEST.
        db.execute(
            update(Account)
            .where(Account.id == account_id)
            .values(
                last_code_login_at=func.greatest(Account.last_code_login_at, signed_in_at)
            )
        )


def settle(
    db: Session,
    target: AuthSession,
    found: AccountReturn,
    now: datetime,
    *,
    by: str,
    keep_reset: bool = False,
) -> None:
    """Trust this sign-in and close the return as the owner's: every other
    sign-in it limited ends, with what each added. A passkey reset still
    waiting is cancelled, since whoever asked for it may not be the owner; an
    owner who did lose their passkeys asks again. `keep_reset` leaves it running,
    for a recovery code, which is what someone who lost them uses. The caller
    locks and commits as for `trust`."""
    account = db.get_one(Account, target.account_id)
    trust(db, target, now)
    return_service.close_as_owners(db, account, found, now, closed_by=by)
    if not keep_reset:
        db.execute(delete(PasskeyReset).where(PasskeyReset.account_id == account.id))
