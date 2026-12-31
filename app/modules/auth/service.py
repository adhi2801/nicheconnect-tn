"""OTP login rules (D-007, D-008, D-011, D-013).

Each public function is one unit of work and commits once. Callers pass `now`
from an injectable clock so expiry and limits are testable.
"""

import logging
import math
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, NoReturn, cast

from sqlalchemy import (
    CursorResult,
    delete,
    event,
    exists,
    func,
    or_,
    select,
    text,
    union_all,
    update,
)
from sqlalchemy.orm import Session, SessionTransaction, object_session

from app.modules.auth import (
    agent_tokens,
    code_budget,
    known_device,
    phone_changes,
    push_service,
    sides,
)
from app.modules.auth import attribution_service as attribution
from app.modules.auth import device_service as devices
from app.modules.auth import return_service as returns
from app.modules.auth.attribution_service import Arrival
from app.modules.auth.exceptions import (
    AccountSuspended,
    CodesResting,
    InvalidToken,
    OtpInvalid,
    OtpSendLimitReached,
    OtpVerifyLimitReached,
    PasskeyOnly,
    PhoneChangeWaiting,
    RoleMismatch,
)
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_phone_change import AccountPhoneChange
from app.modules.auth.models.auth_session import AuthSession, refresh_token_expiry
from app.modules.auth.models.otp_challenge import (
    DIRECT_OFFER_PURPOSE,
    LOGIN_PURPOSE,
    MAX_OTP_ATTEMPTS,
    OTP_TTL,
    OtpChallenge,
)
from app.modules.auth.models.step_up_challenge import StepUpChallenge
from app.modules.auth.sender import OtpSender
from app.modules.auth.tokens import (
    PASSKEY,
    PHONE_CODE_ONLY,
    TWO_FACTORS,
    create_access_token,
    generate_otp_code,
    hash_otp_code,
    hash_refresh_token,
    new_refresh_token,
    otp_code_matches,
)

logger = logging.getLogger(__name__)

# Per-phone guess limit (security.md section 1): wrong codes allowed for one
# number in a window, counted across all of its codes. The per-code limit
# (MAX_OTP_ATTEMPTS) alone would allow 5 guesses per code, so three codes in
# ten minutes would allow fifteen.
VERIFY_ATTEMPT_WINDOW = timedelta(minutes=10)
MAX_VERIFY_ATTEMPTS_PER_WINDOW = 10

# Per-phone send limits (security.md section 1): (window, max codes in window).
OTP_SEND_LIMITS: tuple[tuple[timedelta, int], ...] = (
    (timedelta(minutes=10), 3),
    (timedelta(days=1), 10),
)
# A direct offer's codes to one number (D-235, the outsider review's DM10):
# 3 in any 24 hours from every creator's offers together, counted apart from
# the limits above, so an offer's codes never use up the number's login
# codes and a harasser holding an offer to someone's number cannot lock them
# out of signing in. The offer's own limits (per offer, per creator) are
# `deal_memo.direct_offer_rules`.
OFFER_CODE_SEND_LIMITS: tuple[tuple[timedelta, int], ...] = ((timedelta(days=1), 3),)
# How long a code is counted by any cap: the longest window above. Older, a
# code counts for nothing (forget_old_codes_of_unheld_numbers).
CODES_COUNTED_FOR = max(
    VERIFY_ATTEMPT_WINDOW,
    *(
        window
        for limits in (OTP_SEND_LIMITS, OFFER_CODE_SEND_LIMITS)
        for window, _ in limits
    ),
)


def send_limits(purpose: str) -> tuple[tuple[timedelta, int], ...]:
    """The caps on sending a code of `purpose` (D-235), read when asked, so
    the measuring script's lifting of a cap for its run takes effect.
    Raises ValueError for a purpose that is neither."""
    if purpose == LOGIN_PURPOSE:
        return OTP_SEND_LIMITS
    if purpose == DIRECT_OFFER_PURPOSE:
        return OFFER_CODE_SEND_LIMITS
    raise ValueError(f"no code has the purpose {purpose!r}")


@dataclass(frozen=True)
class PendingOtp:
    """A code to deliver after the transaction commits."""

    phone: str
    code: str
    expires_at: datetime
    # The code's row, for a caller that records which code it sent (a
    # direct offer's, D-235); None where none is kept (step-up's).
    challenge_id: uuid.UUID | None = None


@dataclass(frozen=True)
class LoginResult:
    account_id: uuid.UUID
    role: str
    is_new_account: bool
    access_token: str
    access_token_expires_at: datetime
    refresh_token: str
    refresh_token_expires_at: datetime
    # This sign-in may be a new holder of the number, and is limited (AU1).
    limited: bool = False
    # The first renewal since this sign-in was proven: it could be given no
    # account pass when it was made, so it is given one now (AU1).
    newly_trusted: bool = False


@dataclass(frozen=True)
class ClientDevice:
    """What the app said it is, at sign-in (D-114). Never checked, only shown."""

    platform: str
    label: str


def phone_of(account: Account) -> str:
    """The number an account logs in with. Raises InvalidToken for a deleted one.

    Only a deleted account has none (D-122), and a deleted account has no
    session, so no request reaches here for one; this says so rather than
    assume it.
    """
    if account.phone is None:
        raise InvalidToken()
    return account.phone


def lock_phone(db: Session, phone: str) -> None:
    """Serialize OTP work per phone until the transaction ends.

    Stops two concurrent requests from both passing a limit or both creating
    an account for the same number.
    """
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"otp:{phone}"},
    )


def lock_phones(db: Session, *phones: str) -> None:
    """`lock_phone` for several numbers, always in sorted order.

    Work that touches two numbers (a phone number change, item 80) takes
    both. Sorted, so two transactions locking the same two numbers take them
    in the same order and can never wait on each other in a circle; taking a
    lock already held in this transaction returns at once.
    """
    for phone in sorted(set(phones)):
        lock_phone(db, phone)


def codes_for_phone(
    db: Session,
    phone: str,
    since: datetime,
    *,
    purpose: str,
    sent_only: bool = False,
) -> list[tuple[datetime, int]]:
    """Every code of `purpose` for `phone` after `since`, with the wrong
    tries each used, as each cap counts them (D-235).

    Login codes come with step-up codes (item 82), so asking for step-up
    codes buys no extra messages and no extra guesses; a direct offer's
    codes come alone, so they never use up the login's, nor the login's
    theirs. `sent_only` leaves out step-up grants a passkey earned (D-113),
    which no message carried; their wrong tries still count.
    """
    send_limits(purpose)  # an unknown purpose is a bug, refused
    login_codes = select(OtpChallenge.created_at, OtpChallenge.attempts).where(
        OtpChallenge.phone == phone,
        OtpChallenge.created_at > since,
        OtpChallenge.purpose == purpose,
    )
    if purpose == DIRECT_OFFER_PURPOSE:
        return [
            (created_at, attempts) for created_at, attempts in db.execute(login_codes)
        ]
    step_up_codes = (
        select(StepUpChallenge.created_at, StepUpChallenge.attempts)
        .join(Account, Account.id == StepUpChallenge.account_id)
        .where(Account.phone == phone, StepUpChallenge.created_at > since)
    )
    if sent_only:
        step_up_codes = step_up_codes.where(StepUpChallenge.method == "phone_code")
    return [
        (created_at, attempts)
        for created_at, attempts in db.execute(union_all(login_codes, step_up_codes))
    ]


def seconds_until_send_allowed(
    db: Session, phone: str, now: datetime, *, purpose: str = LOGIN_PURPOSE
) -> int:
    """0 if a code of `purpose` may be sent now, otherwise whole seconds
    until one may, under that purpose's own caps (D-235)."""
    limits = send_limits(purpose)
    longest = max(window for window, _ in limits)
    sent = sorted(
        created_at
        for created_at, _ in codes_for_phone(
            db, phone, now - longest, sent_only=True, purpose=purpose
        )
    )
    wait = 0
    for window, max_codes in limits:
        sent_at = [created_at for created_at in sent if created_at > now - window]
        if len(sent_at) >= max_codes:
            # The window reopens when enough of the oldest codes fall out of it.
            reopens_at = sent_at[len(sent_at) - max_codes] + window
            wait = max(wait, math.ceil((reopens_at - now).total_seconds()))
    return wait


def request_otp(
    db: Session,
    phone: str,
    now: datetime,
    *,
    address: str | None,
    device_pass: str | None = None,
) -> PendingOtp:
    """Create a login code for `phone` and return it for delivery.

    Behaves the same whether or not the phone has an account. `address` is
    the caller's, for the budget's per-network cap, or None where no
    caller's address applies; a `device_pass` made for this number skips
    the budget's shared caps (code_budget.py, known_device.py).
    Raises OtpSendLimitReached if a per-phone send limit is reached, and
    CodesResting if the budget across everyone is (D-227).
    """
    pending = _make_code(
        db, phone, now, purpose=LOGIN_PURPOSE, address=address, device_pass=device_pass
    )
    db.commit()
    return pending


def request_offer_code(
    db: Session, phone: str, now: datetime, *, address: str | None
) -> PendingOtp:
    """Create a direct offer's code for `phone` (D-235) and return it for delivery.

    Its purpose lets it accept an offer to the number and nothing else, and
    it is sent under the offer codes' own cap on the number
    (`OFFER_CODE_SEND_LIMITS`), never the login's, so it uses up none of the
    number's login codes (the outsider review's DM10). It spends the budget
    across every number as a login code does (D-227), with the caller's
    address for the network cap; no device pass applies, since the person
    asking holds a link, not a sign-in. Flushed, not committed: the caller
    records which code it sent (`PendingOtp.challenge_id`) in the same
    transaction, then commits, so a code is never made without its record.
    Raises OtpSendLimitReached and CodesResting, having rolled back.
    """
    pending = _make_code(
        db, phone, now, purpose=DIRECT_OFFER_PURPOSE, address=address, device_pass=None
    )
    db.flush()
    return pending


def _make_code(
    db: Session,
    phone: str,
    now: datetime,
    *,
    purpose: str,
    address: str | None,
    device_pass: str | None,
) -> PendingOtp:
    """A code of `purpose` for `phone`, under that purpose's caps and the
    budget, added to the session; the caller commits."""
    lock_phone(db, phone)
    retry_after = seconds_until_send_allowed(db, phone, now, purpose=purpose)
    if retry_after > 0:
        db.rollback()
        raise OtpSendLimitReached(headers={"Retry-After": str(retry_after)})
    # The row's id is chosen here so the budget counts the code under it.
    challenge_id = uuid.uuid4()
    if not known_device.holds(phone, device_pass, now):
        try:
            code_budget.reserve(phone, address, now, code_id=str(challenge_id))
        except CodesResting:
            db.rollback()
            raise

    code = generate_otp_code()
    challenge = OtpChallenge(
        id=challenge_id,
        phone=phone,
        purpose=purpose,
        code_hash=hash_otp_code(code),
        expires_at=now + OTP_TTL,
        # Set from the same clock the limits use.
        created_at=now,
        updated_at=now,
    )
    db.add(challenge)
    return PendingOtp(
        phone=phone, code=code, expires_at=challenge.expires_at, challenge_id=challenge_id
    )


def forget_old_codes_of_unheld_numbers(db: Session, now: datetime, *, limit: int) -> int:
    """Delete up to `limit` codes older than every cap's window
    (`CODES_COUNTED_FOR`, 24 hours), oldest first: those of numbers no
    account holds, and a direct offer's codes whoever holds the number
    (D-235); return how many. The caller commits.

    A code that old is counted by no cap on sending or guessing, and was
    good for 5 minutes, so for a number no account holds it has no purpose
    left (D-207, "purge after 24 h"), whether or not an offer to the number
    still waits (D-207, 3 December 2026). A code inside the window is never
    touched, so every cap holds exactly. The login codes of a number an
    account holds are its own and are left alone, with one edge: an account
    created for the number while this statement runs, not yet committed
    when it looks, does not stop it, so that number can lose codes older
    than 24 hours, which count for nothing. Each row is asked both
    conditions inside the one statement that deletes it; rows another
    transaction holds are skipped, for the next run. It takes no phone
    lock, so it may run after row locks the login's lock order puts last.
    """
    old = (
        select(OtpChallenge.id)
        .where(
            OtpChallenge.created_at <= now - CODES_COUNTED_FOR,
            or_(
                ~exists().where(Account.phone == OtpChallenge.phone),
                OtpChallenge.purpose == DIRECT_OFFER_PURPOSE,
            ),
        )
        .order_by(OtpChallenge.created_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
        # Chosen once (D-226): as a plain `IN (subquery)`, Postgres may plan
        # a nested-loop semi join that runs the subquery again per row it
        # scans; each run passes over rows this statement already deleted
        # and takes the next oldest, so one run deleted past its limit
        # (1,001 of 1,000 on CI, 10 December 2026). A materialized CTE runs
        # once.
        .cte("old_codes")
        .prefix_with("MATERIALIZED")
    )
    deleted = cast(
        "CursorResult[Any]",
        db.execute(delete(OtpChallenge).where(OtpChallenge.id.in_(select(old.c.id)))),
    ).rowcount
    return deleted


def deliver_otp(sender: OtpSender, pending: PendingOtp) -> None:
    """Send a code after the response. Failures are logged, never raised.

    The user can simply request a new code (D-013). The log line carries no
    phone number or code.
    """
    try:
        sender.send_code(pending.phone, pending.code)
    except Exception as exc:
        # Provider errors can echo the phone or code, so never log the
        # exception text or traceback: only the error type.
        logger.error("otp.send_failed error_type=%s", type(exc).__name__)


def seconds_until_verify_allowed(
    db: Session, phone: str, now: datetime, *, purpose: str = LOGIN_PURPOSE
) -> int:
    """0 if another guess at a code of `purpose` is allowed for this number,
    else seconds to wait.

    Counts wrong guesses across every code of that kind sent to the phone in
    the window: login codes with step-up codes, or a direct offer's codes
    alone (D-235, the outsider review's DM10), so wrong guesses at a link
    never lock the number out of signing in. An offer's codes are bounded
    beside it: 3 a day to the number, 5 tries each.
    """
    rows = codes_for_phone(db, phone, now - VERIFY_ATTEMPT_WINDOW, purpose=purpose)
    used = sum(attempts for _, attempts in rows)
    if used < MAX_VERIFY_ATTEMPTS_PER_WINDOW:
        return 0
    # Free again when the oldest counted code leaves the window.
    oldest = min(created_at for created_at, _ in rows)
    return max(1, math.ceil((oldest + VERIFY_ATTEMPT_WINDOW - now).total_seconds()))


def verify_otp(
    db: Session,
    phone: str,
    code: str,
    role: str,
    now: datetime,
    arrival: Arrival | None = None,
    device: ClientDevice | None = None,
    account_pass: str | None = None,
) -> LoginResult:
    """Check a code and log the phone in, creating the account if it is new.

    Only the latest code for the phone counts. A wrong code uses up one of
    MAX_OTP_ATTEMPTS attempts. `device` is what the app said it is (D-114).
    `account_pass` is this app's proof that it signed in to the account
    before; without it, a code long after the last one is limited (AU1).
    Raises OtpInvalid (wrong, expired, used, exhausted or no code),
    RoleMismatch (the number is an admin's; a brand and a creator account
    may share a number, D-126), AccountSuspended, and PhoneChangeWaiting
    (no account has the number but one is waiting to move onto it, item 80); for those the code
    stays usable.
    """
    challenge = check_phone_code(db, phone, code, now, purpose=LOGIN_PURPOSE)

    if role == "admin":
        # An admin logs in with two factors, at /auth/admin/login (D-105);
        # here, never. Login never creates an admin either, and must not
        # reveal who is one: so for anyone, admin or not, this is answered
        # exactly as a wrong code, attempt used and all (D-061).
        refuse_phone_code(db, challenge)
    on_number = sides.on_number(db, phone)
    account = next((found for found in on_number if found.role == role), None)
    if account is None and phone_changes.is_waiting_to_move(db, phone):
        # A new account here would take the number from under the change.
        db.rollback()
        raise PhoneChangeWaiting()
    if account is None and on_number:
        ensure_second_side_allowed(db, on_number)
    if account is not None and account.suspended_at is not None:
        # The code is right, so the person is told; it stays unused (D-061).
        db.rollback()
        raise AccountSuspended.because(account.suspension_reason)
    if account is not None and account.passkey_only:
        # A phone code no longer logs this account in (D-113). The code stays
        # unused, so the same one can start a passkey reset.
        db.rollback()
        raise PasskeyOnly()

    is_new_account = account is None
    if account is None:
        account = Account(phone=phone, role=role)
        db.add(account)
        db.flush()
        # How they arrived, in this same transaction, and only now: a
        # returning login never gets here, so it cannot rewrite it (D-080).
        attribution.record_arrival(db, account, arrival, now)

    spend_code(challenge, now)
    # A fresh login starts its own rotation family.
    # A new account's first code is trusted: there is no owner before it.
    untrusted_return_id = None
    if is_new_account:
        account.last_code_login_at = now
    else:
        untrusted_return_id = returns.on_code_sign_in(
            db, account, now, pass_shown=account_pass
        )
    result = issue_session(
        db,
        account,
        uuid.uuid4(),
        now,
        device=device,
        untrusted_return_id=untrusted_return_id,
    )
    db.commit()
    return replace(result, is_new_account=is_new_account)


def ensure_second_side_allowed(db: Session, on_number: list[Account]) -> None:
    """Refuse a second side on a number already in use, where it cannot be (D-126).

    An admin's number holds the admin alone, refused as a role mismatch was
    before, so nothing reveals who is an admin. A suspended side cannot be
    stepped round by starting the other. A side waiting to move away stops
    nothing: the number may have passed to someone new, and the move never
    takes an account made after it was asked for (D-258).
    Public for the one other place that makes an account on a proven
    number: accepting a direct offer (D-189). Raises RoleMismatch
    and AccountSuspended.
    """
    if any(found.role not in sides.SIDES for found in on_number):
        db.rollback()
        raise RoleMismatch()
    suspended = next(
        (found for found in on_number if found.suspended_at is not None), None
    )
    if suspended is not None:
        db.rollback()
        raise AccountSuspended.because(suspended.suspension_reason)


def check_phone_code(
    db: Session,
    phone: str,
    code: str,
    now: datetime,
    *,
    purpose: str,
    challenge_id: uuid.UUID | None = None,
) -> OtpChallenge:
    """The challenge `code` must match, if it is right. The caller commits.

    Only a code made for `purpose` can match (D-235): a direct offer's code
    signs nobody in through login and proves no number elsewhere, and a login code accepts
    no offer. For a login, the phone's latest login code. For a direct
    offer, exactly `challenge_id`, the latest code the offer recorded, or
    none if it recorded none, so a code asked at one link never accepts,
    or spoils, another offer to the number. A code of another kind or
    another offer sent since neither replaces nor spends it. Locks the phone
    for the rest of the transaction, so the same number's checks run one at
    a time. A wrong code uses up an attempt, committed here since the
    request then fails; wrong guesses are capped per number for each kind
    apart (`seconds_until_verify_allowed`).
    Raises OtpVerifyLimitReached (too many wrong tries for this phone) and
    OtpInvalid (wrong, expired, used, exhausted or no code).
    """
    send_limits(purpose)  # an unknown purpose is a bug, refused before anything
    lock_phone(db, phone)
    retry_after = seconds_until_verify_allowed(db, phone, now, purpose=purpose)
    if retry_after > 0:
        db.rollback()
        raise OtpVerifyLimitReached(headers={"Retry-After": str(retry_after)})

    query = select(OtpChallenge).where(
        OtpChallenge.phone == phone, OtpChallenge.purpose == purpose
    )
    if purpose == DIRECT_OFFER_PURPOSE:
        query = query.where(OtpChallenge.id == challenge_id)
    challenge = (
        None
        if purpose == DIRECT_OFFER_PURPOSE and challenge_id is None
        else db.scalars(query.order_by(OtpChallenge.created_at.desc()).limit(1)).first()
    )

    if (
        challenge is None
        or challenge.consumed_at is not None
        or now >= challenge.expires_at
        or challenge.attempts >= MAX_OTP_ATTEMPTS
    ):
        db.rollback()
        raise OtpInvalid()

    if not otp_code_matches(code, challenge.code_hash):
        refuse_phone_code(db, challenge)
    return challenge


def spend_code(challenge: OtpChallenge, now: datetime) -> None:
    """Mark a login code used, once every check after its match has passed.

    Counted as used for the budget's alarm from here and only here, once
    the session commits, so a right code a later check refuses (and leaves
    usable) is never counted, and a code counts once however often it is
    tried (D-227).
    """
    challenge.consumed_at = now
    session = object_session(challenge)
    if session is not None:
        spent = session.info.setdefault(_SPENT_CODES, {})
        spent[str(challenge.id)] = now


# Codes spent in a session, counted used once it commits (`spend_code`):
# never for a sign-in rolled back after its spend (a phone change refused
# as PhoneInUse), and after the phone lock is let go, so counting a use
# never holds it.
_SPENT_CODES = "auth.codes_spent"


@event.listens_for(Session, "after_commit")
def _count_spent_codes(session: Session) -> None:
    for code_id, spent_at in session.info.pop(_SPENT_CODES, {}).items():
        code_budget.note_used(code_id, spent_at)


@event.listens_for(Session, "after_transaction_end")
def _forget_spent_codes(session: Session, transaction: SessionTransaction) -> None:
    """Forget what the outermost transaction spent once it ends, by commit
    (already counted), rollback or close; a savepoint ending forgets
    nothing. No path that spends a code opens a savepoint (`begin_nested`):
    a test holds that, since a savepoint released would count early."""
    if transaction.parent is None:
        session.info.pop(_SPENT_CODES, None)


def refuse_phone_code(db: Session, challenge: OtpChallenge) -> NoReturn:
    """Answer exactly as a wrong code: an attempt used, committed, OtpInvalid."""
    count_failed_attempt(challenge)
    db.commit()
    raise OtpInvalid()


def count_failed_attempt(challenge: OtpChallenge) -> None:
    """Use up one of the code's attempts, as a wrong code does. The caller commits."""
    challenge.attempts += 1


def lock_sessions_of(db: Session, account_id: uuid.UUID) -> None:
    """Hold the account's sessions still until the transaction ends (D-114).

    Every refresh and every way of ending a session takes this lock first,
    so they run one at a time per account. Without it, a refresh holding its
    token's row while a logout waited on it would add the session's next row
    after the logout's statement began, and read committed isolation would
    hide that row from the logout: the logged-out phone kept a working
    session. `FOR NO KEY UPDATE` on the account row, so rows that only point
    at the account (a new session's own foreign key) are never held up by it.
    """
    db.execute(
        select(Account.id).where(Account.id == account_id).with_for_update(key_share=True)
    )


def end_sessions(
    db: Session,
    account_id: uuid.UUID,
    now: datetime,
    *,
    family_id: uuid.UUID | None = None,
) -> int:
    """End the account's sessions, or one login's (`family_id`). The caller commits.

    Returns how many rows were still active. Locks first (`lock_sessions_of`),
    so the update, a statement of its own, sees any row a refresh added while
    it waited. The phones those sessions registered for push are forgotten
    with them (D-116), so a phone logged out from elsewhere is told nothing
    more.
    """
    lock_sessions_of(db, account_id)
    statement = update(AuthSession).where(
        AuthSession.account_id == account_id, AuthSession.revoked_at.is_(None)
    )
    if family_id is not None:
        statement = statement.where(AuthSession.family_id == family_id)
    # SQLAlchemy types Session.execute() as Result[Any], which has no rowcount.
    # An UPDATE returns a CursorResult at runtime, and that is where rowcount
    # lives; the cast is type-checker-only and emits no runtime code.
    result = cast(
        "CursorResult[Any]", db.execute(statement.values(revoked_at=now, updated_at=now))
    )
    devices.forget_session(db, account_id, family_id)
    push_service.forget_session(db, account_id, family_id)
    return result.rowcount


def _revoke_family(db: Session, auth_session: AuthSession, now: datetime) -> None:
    """End every session in one login's rotation chain."""
    end_sessions(db, auth_session.account_id, now, family_id=auth_session.family_id)


def issue_session(
    db: Session,
    account: Account,
    family_id: uuid.UUID,
    now: datetime,
    *,
    second_factor_at: datetime | None = None,
    authenticated_at: datetime | None = None,
    passkey_at: datetime | None = None,
    device: ClientDevice | None = None,
    sign_in_acknowledged_at: datetime | None = None,
    holds_until: datetime | None = None,
    untrusted_return_id: uuid.UUID | None = None,
    vouch_failures: int = 0,
    domain_check_requested_at: datetime | None = None,
) -> LoginResult:
    """Create one session in `family_id` and return its tokens. The caller commits.

    `second_factor_at` is when the login proved a second factor; it is kept
    on every session of the family, and makes its access tokens say `mfa`.
    `authenticated_at` is when the family's login was proven, `now` for a
    new login; its access tokens carry it as `auth_time` (D-109).
    `passkey_at` is when a passkey proved the login, kept on every session
    of the family, and makes its access tokens say so (D-113).
    `device` is what the app said it is, kept on every session of the
    family, so its owner can tell it from the others (D-114). Every access
    token carries the family as `sid`, so ending it ends them at once.
    `sign_in_acknowledged_at` is carried the same way (D-120).
    `holds_until` keeps a brand's or creator's login past its 30 days while
    a change waits that its owner must be able to cancel (D-176).
    `untrusted_return_id` is the return that limits the login, kept on every
    session of the family (AU1); None means trusted. `vouch_failures`, the
    wrong numbers typed when vouching for it, and `domain_check_requested_at`,
    a check of the brand's website still waiting, are carried the same way.
    """
    refresh_token = new_refresh_token()
    if authenticated_at is None:
        authenticated_at = now
    refresh_expires_at = refresh_token_expiry(
        account.role, now, second_factor_at, authenticated_at, holds_until
    )
    db.add(
        AuthSession(
            account_id=account.id,
            family_id=family_id,
            token_hash=hash_refresh_token(refresh_token),
            expires_at=refresh_expires_at,
            second_factor_at=second_factor_at,
            passkey_at=passkey_at,
            sign_in_acknowledged_at=sign_in_acknowledged_at,
            untrusted_return_id=untrusted_return_id,
            vouch_failures=vouch_failures,
            domain_check_requested_at=domain_check_requested_at,
            client_platform=None if device is None else device.platform,
            client_label=None if device is None else device.label,
            created_at=now,
            updated_at=now,
        )
    )
    if second_factor_at is not None:
        methods = TWO_FACTORS
    elif passkey_at is not None:
        methods = PASSKEY
    else:
        methods = PHONE_CODE_ONLY
    access_token, access_expires_at = create_access_token(
        account.id,
        account.role,
        now,
        methods=methods,
        # The login's own limit binds its last access token too (D-105, D-174).
        not_after=refresh_expires_at,
        authenticated_at=authenticated_at,
        session_id=family_id,
    )
    return LoginResult(
        account_id=account.id,
        role=account.role,
        is_new_account=False,
        access_token=access_token,
        access_token_expires_at=access_expires_at,
        refresh_token=refresh_token,
        refresh_token_expires_at=refresh_expires_at,
        limited=untrusted_return_id is not None,
    )


# How long after a refresh its old token is still taken for a lost reply rather
# than a copy (item 168). Okta's and WorkOS's default.
REFRESH_RETRY_WINDOW = timedelta(seconds=30)


def _unread_replacement(
    db: Session, spent: AuthSession, now: datetime
) -> AuthSession | None:
    """What a just-used token was swapped for, if its reply may have been lost.

    Only within REFRESH_RETRY_WINDOW, and only while that is the one session
    made since: a second retry, or one after the new token was used, finds two,
    which is two people holding one login. A token spent by a retry is marked
    ended, and earns no window of its own, or retries could follow each other
    for ever. The caller has the account's sessions locked, and refuses this
    one if it was ended.
    """
    if spent.used_at is None or spent.revoked_at is not None:
        return None
    # Either way round: of two sent together, the later may be answered first.
    if abs(now - spent.used_at) > REFRESH_RETRY_WINDOW:
        return None
    since = db.scalars(
        select(AuthSession)
        .where(
            AuthSession.family_id == spent.family_id,
            AuthSession.created_at >= spent.used_at,
            AuthSession.id != spent.id,
        )
        .limit(2)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    return since[0] if len(since) == 1 else None


def refresh_session(db: Session, refresh_token: str, now: datetime) -> LoginResult:
    """Swap a refresh token for a new pair of tokens (D-008).

    Rotation: the old token is marked used and a new one joins the same family.
    Presenting an already-used token means it was copied, so the whole family
    is revoked and the caller must log in again. Except once, straight after,
    and never for an admin:
    the reply was probably lost, so the token nobody received is swapped in its
    place, and is spent too: whoever does hold it ends the login by using it.
    Raises InvalidToken for unknown, expired, revoked or reused tokens.
    """
    token_hash = hash_refresh_token(refresh_token)
    account_id = db.scalar(
        select(AuthSession.account_id).where(AuthSession.token_hash == token_hash)
    )
    if account_id is None:
        db.rollback()
        raise InvalidToken()
    # The account's sessions first, as everything that ends one does, then
    # this token's row, read again under the lock: a logout that ran while
    # this waited is seen, and two callers cannot rotate one token at once.
    lock_sessions_of(db, account_id)
    auth_session = db.scalars(
        select(AuthSession)
        .where(AuthSession.token_hash == token_hash)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if auth_session is None:  # pragma: no cover - its account went meanwhile
        db.rollback()
        raise InvalidToken()

    account = db.get_one(Account, account_id)
    presented_at_first = auth_session.created_at
    # Never for an admin: a copy of theirs does the most harm (D-264).
    unread = (
        None if account.role == "admin" else _unread_replacement(db, auth_session, now)
    )
    if unread is not None:
        logger.info("auth.refresh_token_retried family_id=%s", unread.family_id)
        auth_session = unread

    if auth_session.used_at is not None:
        # Token reuse: assume theft and end every session in the family.
        _revoke_family(db, auth_session, now)
        db.commit()
        logger.warning("auth.refresh_token_reused family_id=%s", auth_session.family_id)
        raise InvalidToken()

    if auth_session.revoked_at is not None:
        db.rollback()
        raise InvalidToken()

    authenticated_at = logged_in_at(db, auth_session.family_id)
    # When this token ends on its own: as it was issued, never past the
    # login's 30 days (D-174), which rows issued before the limit can.
    alive_until = min(
        auth_session.expires_at,
        refresh_token_expiry(
            account.role,
            auth_session.created_at,
            auth_session.second_factor_at,
            authenticated_at,
        ),
    )
    # And, while a change its owner may cancel waits, until it takes effect
    # (D-176), for a login the hold may keep: never the one that asked, and
    # only one already alive when it was asked.
    holds_until = (
        None
        if account.role == "admin"
        else cancel_window_end(
            db, account, auth_session.family_id, authenticated_at, alive_until, now
        )
    )
    ends_at = alive_until if holds_until is None else max(alive_until, holds_until)
    if now >= ends_at:
        if now < auth_session.expires_at:
            # Cut short by the login's limit, not by its own expiry: ended,
            # so the list of sessions stops showing it as live.
            _revoke_family(db, auth_session, now)
            db.commit()
        else:
            db.rollback()
        raise InvalidToken()

    auth_session.used_at = now
    auth_session.updated_at = now
    if unread is not None:
        auth_session.revoked_at = now  # no retry of a retry
    if account.suspended_at is not None:
        # A suspension ends every session; this catches any it missed.
        _revoke_family(db, auth_session, now)
        db.commit()
        raise AccountSuspended.because(account.suspension_reason)
    if account.role == "admin" and auth_session.second_factor_at is None:
        # An admin session from before D-105, or made any way but the
        # two-factor login: the migration ended them all, and this ends any
        # that slipped past it.
        _revoke_family(db, auth_session, now)
        db.commit()
        raise InvalidToken()
    result = issue_session(
        db,
        account,
        auth_session.family_id,
        now,
        second_factor_at=auth_session.second_factor_at,
        authenticated_at=authenticated_at,
        holds_until=holds_until,
        passkey_at=auth_session.passkey_at,
        sign_in_acknowledged_at=auth_session.sign_in_acknowledged_at,
        # Limited stays limited: only settling the return trusts a session.
        untrusted_return_id=auth_session.untrusted_return_id,
        vouch_failures=auth_session.vouch_failures,
        domain_check_requested_at=auth_session.domain_check_requested_at,
        device=_device_of(auth_session),
    )
    db.commit()
    proven_at = auth_session.sign_in_acknowledged_at
    return replace(
        result,
        newly_trusted=(
            not result.limited
            and proven_at is not None
            and presented_at_first <= proven_at
        ),
    )


# A deletion held past its date by an unfinished deal has no moment to hold
# until, so its hold is renewed a day at a time, at each refresh, until it is
# cancelled or done (D-176).
HELD_DELETION_RENEWAL = timedelta(days=1)


def cancel_window_end(
    db: Session,
    account: Account,
    family_id: uuid.UUID,
    logged_in_at: datetime,
    alive_until: datetime,
    now: datetime,
) -> datetime | None:
    """How long a waiting change keeps this login alive, or None (D-176).

    A phone change and the account's deletion are each cancelled from any of
    the owner's sessions, with no code, so a SIM swapper's request is undone
    in time (D-109, D-122); a login ending at its 30 days meanwhile would
    leave the owner nothing to cancel from, since a new login's code goes to
    whoever holds the number. So a waiting change keeps a login alive until
    it takes effect, but only a login that:

    - did not ask for it, so a thief holding a stolen session gains nothing
      by asking, or by asking again to restart the wait;
    - existed when it was asked for, and was still alive then, so no token
      that had already run out comes back.

    A phone change cancelled by a login with its current number
    (`phone_changes.is_void`) keeps nothing alive. Two queries at most.
    """
    waiting: list[tuple[datetime, uuid.UUID | None, datetime]] = []
    if account.deletion_requested_at is not None and account.deleted_at is None:
        due = account.deletion_takes_effect_at
        end = due if due is not None and due > now else now + HELD_DELETION_RENEWAL
        waiting.append(
            (account.deletion_requested_at, account.deletion_requested_by_session, end)
        )
    change = db.scalars(
        select(AccountPhoneChange).where(AccountPhoneChange.account_id == account.id)
    ).first()
    if (
        change is not None
        and change.takes_effect_at > now
        and not phone_changes.is_void(db, change)
    ):
        waiting.append(
            (change.requested_at, change.requested_by_session, change.takes_effect_at)
        )
    return max(
        (
            end
            for requested_at, asked_by, end in waiting
            if asked_by != family_id
            and logged_in_at < requested_at
            and alive_until > requested_at
        ),
        default=None,
    )


def _device_of(auth_session: AuthSession) -> ClientDevice | None:
    """The device a session's sign-in named, to carry to its next row."""
    if auth_session.client_platform is None or auth_session.client_label is None:
        return None
    return ClientDevice(
        platform=auth_session.client_platform, label=auth_session.client_label
    )


def logged_in_at(db: Session, family_id: uuid.UUID) -> datetime:
    """When this login was proven: its family's first session (D-109).

    Rotation adds a row to the family and never removes one, so the
    earliest row is the login itself.
    """
    return db.execute(
        select(func.min(AuthSession.created_at)).where(AuthSession.family_id == family_id)
    ).scalar_one()


def logout(
    db: Session, refresh_token: str, now: datetime, *, device_token: str | None = None
) -> None:
    """End the login this refresh token belongs to.

    Revokes the whole rotation chain, so older copies stop working too.
    With the phone's push token, its notifications stop as well, but only
    if the token is the same account's (D-095). Unknown tokens are ignored:
    logout always looks the same to the caller.
    """
    auth_session = db.scalars(
        select(AuthSession).where(
            AuthSession.token_hash == hash_refresh_token(refresh_token)
        )
    ).first()
    if auth_session is not None:
        _revoke_family(db, auth_session, now)
        if device_token is not None:
            devices.forget_token(
                db,
                auth_session.account_id,
                device_token,
                limited_by=auth_session.untrusted_return_id,
            )
    db.commit()


def logout_all_sessions(db: Session, account_id: uuid.UUID, now: datetime) -> int:
    """End every session of one account. Returns how many were still active.

    The caller commits, after spending the code that allowed it (item 82).
    """
    ended = end_sessions(db, account_id, now)
    # Logged out everywhere means told nowhere: every phone's push stops.
    devices.forget_all(db, account_id)
    # And every assistant's token ends with the sessions (D-138): whoever
    # made one while holding the account loses it here too.
    agent_tokens.revoke_all(db, account_id, now)
    return ended
