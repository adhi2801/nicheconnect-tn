"""The brand's website domain, proven again, for a limited sign-in (AU1).

A brand back after a long time away, with no passkey and no older sign-in left,
can still show the account is theirs: they control the website domain it had
verified. They add one TXT record, and the job that checks domains looks for it.

- **Only a domain verified before the return opened**, and still verified. One
  claimed since says nothing about who the owner was. Only for the brand's own
  account: a team member's sign-in is not the brand's.
- **Each sign-in has a code of its own**, an HMAC-SHA256 of the sign-in, its
  return and the domain, keyed by `OTP_HASH_KEY` under a label of its own. It is
  never stored, a second sign-in cannot replace or cancel the first one's, and
  reading it in public DNS helps nobody: it works only for the sign-in it is for.
- **The record already in DNS proves nothing**: a stranger who reached this page
  did not put it there, and the new one starts with words of its own.
- **Found by both resolvers** (`brand_domains.classify`), it trusts the sign-in
  that asked, and ends every other the return let in (`return_trust.settle`).
"""

import base64
import hashlib
import hmac
import logging
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from functools import partial

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deadline import Deadline
from app.core.job_runs import on_its_own, within_budget
from app.modules.auth import return_service, return_trust, sessions
from app.modules.auth import service as login
from app.modules.auth.exceptions import SessionNotFound
from app.modules.auth.models.account_return import AccountReturn
from app.modules.auth.models.auth_session import AuthSession
from app.modules.auth.models.brand import Brand
from app.modules.profiles import brand_domains as rules
from app.modules.profiles.brand_domain_models import BrandDomain
from app.modules.profiles.domain_lookup import DomainLookup
from app.modules.profiles.exceptions import (
    DomainProofNotNeeded,
    DomainProofUnavailable,
)

logger = logging.getLogger(__name__)

# Sign-ins one run looks up; the rest wait a minute for the next.
BATCH_SIZE = 20
VALUE_PREFIX = "nicheconnect-account-proof="
_LABEL = b"return-domain\x00"


@dataclass(frozen=True)
class DomainProof:
    domain: str
    record_name: str
    record_value: str
    # A check waits for the job. Not waiting, and still limited: not seen yet.
    check_waiting: bool


@dataclass(frozen=True)
class Asked:
    """One sign-in to look up, as it stood when the run began."""

    account_id: uuid.UUID
    session_id: uuid.UUID
    return_id: uuid.UUID
    domain: str


def value_for(session_id: uuid.UUID, return_id: uuid.UUID, domain: str) -> str:
    """What this sign-in's TXT record says: 128 bits of the HMAC, in base32."""
    key = settings.otp_hash_key.get_secret_value().encode()
    message = _LABEL + session_id.bytes + return_id.bytes + domain.encode()
    mac = hmac.new(key, message, hashlib.sha256).digest()[:16]
    return VALUE_PREFIX + base64.b32encode(mac).decode().rstrip("=").lower()


def read(
    db: Session, account_id: uuid.UUID, session_id: uuid.UUID, now: datetime
) -> DomainProof:
    """The record this sign-in would publish, and whether a check waits.

    Raises SessionNotFound, DomainProofNotNeeded and DomainProofUnavailable.
    """
    target, found = _limited(db, account_id, session_id, now)
    return _proof(target, found, _domain_before(db, account_id, found))


def request_check(
    db: Session, account_id: uuid.UUID, session_id: uuid.UUID, now: datetime
) -> DomainProof:
    """Ask for the record to be looked up; the job does it within a minute.
    Asking again before it runs changes nothing. Raises as `read`. Commits."""
    login.lock_sessions_of(db, account_id)
    target, found = _limited(db, account_id, session_id, now)
    domain = _domain_before(db, account_id, found)
    if target.domain_check_requested_at is None:
        target.domain_check_requested_at = now
        target.updated_at = now
    proof = _proof(target, found, domain)
    db.commit()
    return proof


def run_checks(
    session_factory: Callable[[], AbstractContextManager[Session]],
    lookup: DomainLookup,
    now: datetime,
    *,
    budget: Deadline | None = None,
) -> int:
    """Look up every sign-in that asked, with no transaction open. Returns how
    many were proven. One not reached before `budget` is spent, or lost to a
    crash, still asks and is looked up by the next run."""
    with session_factory() as db:
        asked = _waiting(db, now)
    proven = 0
    for one in within_budget(asked, budget, "return_domain.check"):
        proven += on_its_own(
            "return_domain",
            one.return_id,
            partial(_check_one, session_factory, lookup, one, now),
            False,
        )
    if asked:
        logger.info("return_domain.checks asked=%d proven=%d", len(asked), proven)
    return proven


def _check_one(
    session_factory: Callable[[], AbstractContextManager[Session]],
    lookup: DomainLookup,
    one: Asked,
    now: datetime,
) -> bool:
    answers = lookup.txt(rules.record_name(one.domain))
    value = value_for(one.session_id, one.return_id, one.domain)
    seen = rules.classify_value(answers, value).result == "found"
    with session_factory() as db:
        return _apply(db, one, seen, now)


def _limited(
    db: Session, account_id: uuid.UUID, session_id: uuid.UUID, now: datetime
) -> tuple[AuthSession, AccountReturn]:
    target = sessions.ensure_live(db, account_id, session_id, now)
    if target.untrusted_return_id is None:
        db.rollback()
        raise DomainProofNotNeeded()
    return target, return_service.get(db, target.untrusted_return_id)


def _domain_before(db: Session, account_id: uuid.UUID, found: AccountReturn) -> str:
    domain = _verified_before(db, account_id, found)
    if domain is None:
        db.rollback()
        raise DomainProofUnavailable()
    return domain


def _verified_before(
    db: Session, account_id: uuid.UUID, found: AccountReturn
) -> str | None:
    return db.scalar(
        select(BrandDomain.domain)
        .join(Brand, Brand.id == BrandDomain.brand_id)
        .where(
            Brand.account_id == account_id,
            BrandDomain.status == "verified",
            BrandDomain.verified_at < found.opened_at,
        )
    )


def _proof(target: AuthSession, found: AccountReturn, domain: str) -> DomainProof:
    return DomainProof(
        domain=domain,
        record_name=rules.record_name(domain),
        record_value=value_for(target.family_id, found.id, domain),
        check_waiting=target.domain_check_requested_at is not None,
    )


def _waiting(db: Session, now: datetime) -> list[Asked]:
    rows = db.execute(
        select(
            AuthSession.account_id,
            AuthSession.family_id,
            AuthSession.untrusted_return_id,
            BrandDomain.domain,
        )
        .join(Brand, Brand.account_id == AuthSession.account_id)
        .join(BrandDomain, BrandDomain.brand_id == Brand.id)
        .where(
            AuthSession.untrusted_return_id.is_not(None),
            AuthSession.domain_check_requested_at.is_not(None),
            sessions.is_live(now),
        )
        .order_by(AuthSession.domain_check_requested_at, AuthSession.id)
        .limit(BATCH_SIZE)
    ).tuples()
    return [
        Asked(account_id, session_id, return_id, domain)
        for account_id, session_id, return_id, domain in rows
        if return_id is not None
    ]


def _apply(db: Session, asked: Asked, seen: bool, now: datetime) -> bool:
    """What the lookup found, if everything it rested on still stands: the
    sign-in is live and limited by the same return, and the domain is still the
    one verified before it. Returns whether the sign-in is now trusted."""
    login.lock_sessions_of(db, asked.account_id)
    try:
        target = sessions.ensure_live(db, asked.account_id, asked.session_id, now)
    except SessionNotFound:
        return False
    if target.untrusted_return_id != asked.return_id:
        db.rollback()
        return False
    found = return_service.get(db, asked.return_id)
    proven = seen and _verified_before(db, asked.account_id, found) == asked.domain
    if proven:
        return_trust.settle(db, target, found, now, by="domain")
    else:
        target.domain_check_requested_at = None
        target.updated_at = now
    db.commit()
    return proven
