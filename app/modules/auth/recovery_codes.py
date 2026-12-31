"""Recovery codes: proving an account is yours after losing the phone (AU1).

A number can pass to someone new, so a sign-in after a long gap is limited
until something from before proves whose account it is. Most people have only
their number. These eight codes, saved once, are a proof they can keep.

- **A code is never enough alone.** It is typed into a sign-in already made
  with a phone code, so a stolen list needs the number too.
- **A code made while a sign-in was limited never opens it,** as for passkeys.
- **Each works once.** Using one trusts that sign-in and ends every other the
  return let in (`return_trust.settle`).
- **A passkey reset still waiting is left to run:** an owner who needs a code
  has probably lost the passkeys too. If they did not ask for it, they can
  cancel it from the sign-in they just proved.
- **80 random bits each** (NIST SP 800-63B-4 section 4.2 asks for 64), so a
  fast keyed hash is enough and guessing is hopeless; tries are limited anyway.
"""

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.export import ExportedSection, allow, build_section
from app.modules.auth import return_service, return_trust, sessions
from app.modules.auth import service as login
from app.modules.auth.exceptions import (
    RecoveryCodeInvalid,
    RecoveryCodeNotNeeded,
    RecoveryCodesNotOpen,
)
from app.modules.auth.models.recovery_code import RecoveryCode

CODES_IN_A_SET = 8
CODE_LENGTH = 16
# Crockford's: no I, L, O or U, so nothing written by hand is misread.
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_MISREAD = str.maketrans("OIL", "011", " -")
_LABEL = b"recovery-code\x00"

EXPORTED_TABLES = frozenset({"recovery_code"})
# When each was made and used, never its hash.
EXPORT_FIELDS = allow("id", "used_at", "created_at", "updated_at")


@dataclass(frozen=True)
class RecoveryCodesState:
    left: int
    # None: none was ever made.
    made_at: datetime | None


def ensure_open() -> None:
    if not settings.recovery_codes_open:
        raise RecoveryCodesNotOpen()


def make_set(db: Session, account_id: uuid.UUID, now: datetime) -> list[str]:
    """Eight new codes, in the only place they are ever readable. The old set
    dies. The caller holds the account's sessions and commits."""
    codes = [_new_code() for _ in range(CODES_IN_A_SET)]
    db.execute(delete(RecoveryCode).where(RecoveryCode.account_id == account_id))
    db.add_all(
        RecoveryCode(
            account_id=account_id,
            code_hash=hash_code(account_id, code),
            created_at=now,
            updated_at=now,
        )
        for code in codes
    )
    db.flush()
    return codes


def state_of(db: Session, account_id: uuid.UUID) -> RecoveryCodesState:
    rows = list(
        db.scalars(select(RecoveryCode).where(RecoveryCode.account_id == account_id))
    )
    return RecoveryCodesState(
        left=sum(1 for row in rows if row.used_at is None),
        made_at=max((row.created_at for row in rows), default=None),
    )


def confirm(
    db: Session, account_id: uuid.UUID, session_id: uuid.UUID, code: str, now: datetime
) -> None:
    """Trust this limited sign-in with one code. The caller commits.

    The account's sessions are locked first, so one code sent twice at once is
    used once. Raises SessionNotFound, RecoveryCodeNotNeeded and
    RecoveryCodeInvalid, which never says why.
    """
    login.lock_sessions_of(db, account_id)
    target = sessions.ensure_live(db, account_id, session_id, now)
    if target.untrusted_return_id is None:
        db.rollback()
        raise RecoveryCodeNotNeeded()
    found = return_service.get(db, target.untrusted_return_id)
    row = db.scalars(
        select(RecoveryCode)
        .where(
            RecoveryCode.account_id == account_id,
            RecoveryCode.code_hash == hash_code(account_id, code),
            RecoveryCode.used_at.is_(None),
        )
        .execution_options(populate_existing=True)
    ).first()
    if row is None or (
        row.created_at >= found.opened_at
        and return_service.limits_someone(db, found, row.created_at)
    ):
        db.rollback()
        raise RecoveryCodeInvalid()
    row.used_at = now
    row.updated_at = now
    return_trust.settle(db, target, found, now, by="code", keep_reset=True)


def hash_code(account_id: uuid.UUID, code: str) -> str:
    """Of the code as we would have written it, however it was typed."""
    tidied = code.upper().translate(_MISREAD)
    key = settings.otp_hash_key.get_secret_value().encode()
    message = _LABEL + account_id.bytes + tidied.encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def _new_code() -> str:
    letters = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
    return "-".join(letters[i : i + 4] for i in range(0, CODE_LENGTH, 4))


def export_for_account(db: Session, account_id: uuid.UUID) -> list[ExportedSection]:
    rows = list(
        db.scalars(
            select(RecoveryCode)
            .where(RecoveryCode.account_id == account_id)
            .order_by(RecoveryCode.id)
        )
    )
    return [
        build_section(
            "recovery_codes",
            table="recovery_code",
            purpose=(
                "The recovery codes you made, so you can prove the account is "
                "yours if you lose your phone: when, and which are used. Never "
                "the codes: we keep only a scrambled copy."
            ),
            objects=rows,
            fields=EXPORT_FIELDS,
        )
    ]
