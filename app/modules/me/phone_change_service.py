"""Changing the phone number an account logs in with (item 80, D-108).

The phone is the whole login, so moving the account onto another number is
binding a new authenticator (NIST SP 800-63B-4 sections 3.1.3.3 and
4.1.2.1): it needs proof of both numbers, and the owner is told. Here, in
`me` rather than `auth`, because the owner is told and notifications sit a
layer above auth (D-099). The table and what login needs of it are in auth
(`models.account_phone_change`, `phone_changes`).

Threat model (security.md section 4):

- **A stolen session** cannot start a change: it needs a code from the
  current number, asked for to move onto this exact new number
  (`step_up_service`, action `change_phone`), and a login code from the new
  number. Both caps per phone apply, for sending and for guessing.
- **A SIM swap of the current number** gets the first code, but not an old
  login: a change needs a login at least 7 days old (D-109), and a SIM
  swapper's is made the day they take the number. Even with one, it cannot
  make it stick: the change waits PHONE_CHANGE_WAIT, the old
  number still logs in meanwhile, and the owner, once their carrier gives
  the number back, logs in and cancels with no code. The owner is told by a
  notification nobody can mute, and it is first on their attention list.
  What is left is an owner who never opens the app for those 72 hours:
  nothing yet reaches them outside it (E1).
- **A recycled number** (TRAI: reissued after 90 days): once the change is
  made the old number is let go, so its next holder logging in gets a new
  account, never this one. The other way round, a new holder who opens a
  second account on the number and moves it takes only that one: the first
  stays unless a code proved the current number and its owner signed in to it
  by code, trusted, in the last 30 days (`_left_behind`).
- **The new number taken meanwhile**: login refuses a new account on a
  number some account is waiting for, and the move checks again under
  both numbers' locks; if it is taken anyway (an admin made by the script),
  the change is dropped and the owner told.
- **A current number already lost** (D-110): the change may be asked
  without its code, from a login at least 14 days old, and waits 7 days. A
  thief holding only an old session can try this; the owner, who still has
  the number, cancels it by logging in once, with no tap needed, and is
  told. There is no other way round a lost number: admins never move one
  (`docs/standards/security.md`), so a help desk cannot be talked round.
- **Learning who has an account**: "already on an account" is said only
  after the new number's code was right, so only its holder learns it.

When it is made, every session ends, the one that asked included, so the
new number is proven once more, by logging in with it, at the moment it
takes over. The pending row is deleted when the change is made or
cancelled: no past number is kept.
"""

import logging
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from typing import Literal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.export import ExportedSection, allow, build_section
from app.core.job_runs import on_its_own
from app.modules.auth import login_age, passkeys, phone_changes, return_service, sides
from app.modules.auth import service as login
from app.modules.auth import step_up_service as step_ups
from app.modules.auth.exceptions import (
    DeletionWaitingOnNumber,
    PhoneChangeTakingEffect,
    PhoneInUse,
    PhoneUnchanged,
    RoleNotAllowed,
    StepUpRequired,
)
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_phone_change import (
    AccountPhoneChange,
    wait_for,
)
from app.modules.auth.models.otp_challenge import LOGIN_PURPOSE
from app.modules.notifications import service as notifications

logger = logging.getLogger(__name__)

EXPORTED_TABLES = frozenset({"account_phone_change"})
EXPORT_FIELDS = allow(
    "new_phone",
    "requested_at",
    "takes_effect_at",
    "without_current_number",
    "proved_by",
    "created_at",
    "updated_at",
)
# An admin's number changes only through scripts/make_admin.py, as their
# authenticator does: no route, so no help desk to talk round (D-105).
CHANGE_ROLES = ("brand", "creator")
# Changes made in one run of the job; any more are made a minute later.
MAX_CHANGES_PER_RUN = 50

Outcome = Literal["made", "dropped", "voided"]


@dataclass(frozen=True)
class PhoneChangeState:
    """The number an account logs in with, and a new one waiting, if any."""

    phone: str
    waiting: AccountPhoneChange | None
    # The number's other account, when a move would leave it behind (D-258).
    stays_behind: str | None = None


@dataclass(frozen=True)
class ChangeRun:
    """What one run of the job did."""

    due: int
    made: int
    dropped: int
    # Made without the current number, which logged in since (D-110).
    voided: int = 0


def ensure_new_phone(account: Account, new_phone: str) -> None:
    """Refuse a change this account may not ask for, before any code is sent.

    Raises RoleNotAllowed (an admin) and PhoneUnchanged (its own number).
    """
    if account.role not in CHANGE_ROLES:
        raise RoleNotAllowed("An admin's number is changed by the founders' script.")
    if new_phone == account.phone:
        raise PhoneUnchanged()


def get_for_account(db: Session, account: Account, now: datetime) -> PhoneChangeState:
    """The account's number, and a new one still waiting to replace it.

    A change made without the current number, which that number has logged
    in since, is off (D-110) and not shown; the job removes it. The other
    account that would stay behind is read as the move itself will read it.
    """
    waiting = db.scalars(
        select(AccountPhoneChange)
        .where(AccountPhoneChange.account_id == account.id)
        .execution_options(populate_existing=True)
    ).first()
    if waiting is not None and phone_changes.is_void(db, waiting):
        waiting = None
    phone = login.phone_of(account)
    asked_at = now if waiting is None else waiting.requested_at
    left = _left_behind(
        db,
        account,
        sides.on_number(db, phone),
        asked_at,
        by_code=_by_code(db, account, waiting),
    )
    return PhoneChangeState(phone=phone, waiting=waiting, stays_behind=left)


def _by_code(db: Session, account: Account, waiting: AccountPhoneChange | None) -> bool:
    """Whether a code from the current number proves this move, or would prove
    one asked for now. An account with a passkey is asked for that instead."""
    if waiting is None:
        return not passkeys.has_any(db, account.id)
    return waiting.proved_by == "code"


def _left_behind(
    db: Session,
    moving: Account,
    on_number: list[Account],
    asked_at: datetime,
    *,
    by_code: bool,
) -> str | None:
    """The role of the number's other account when it does not move too.

    A number passes to someone new, and then its two accounts are two people's.
    So the other moves only when a code proved the current number and a code
    sign-in to it was trusted lately (D-258, which amends D-126). One that is
    itself leaving, to another number or for good, stays for its own.
    """
    for account in on_number:
        if account.id == moving.id:
            continue
        # Whoever holds the number now may have made it since.
        made_since = account.created_at > asked_at
        leaving = account.deletion_requested_at is not None or phone_changes.any_waiting(
            db, [account.id]
        )
        if (
            not by_code
            or made_since
            or leaving
            or return_service.in_question(db, account, asked_at)
        ):
            return account.role
    return None


def _has_room(db: Session, new_phone: str, moving: list[Account]) -> bool:
    """Whether these accounts fit on the new number. It may hold the mover's
    other side, moved there first: its holder has just proved it by code, and
    could open that side there themselves. Never an admin's number, nor one
    beside a suspended account, which nobody may step round (D-126)."""
    there = sides.on_number(db, new_phone)
    roles = [account.role for account in [*there, *moving]]
    return (
        all(role in CHANGE_ROLES for role in roles)
        and len(set(roles)) == len(roles)
        and all(account.suspended_at is None for account in there)
    )


def request_change(
    db: Session,
    account: Account,
    new_phone: str,
    new_phone_code: str,
    step_up_code: str | None,
    authenticated_at: datetime | None,
    now: datetime,
    *,
    session_id: uuid.UUID | None = None,
) -> PhoneChangeState:
    """Start moving the account onto `new_phone`, which takes over in 72 hours.

    Needs both codes: `step_up_code` from the current number, asked for to
    move onto exactly `new_phone`, and `new_phone_code`, a login code sent to
    `new_phone`, which this uses up so it cannot also log anyone in. A change
    already waiting is replaced, and its 72 hours start again.

    Both numbers are locked first, in sorted order, so a login, a code and a
    move on the same numbers run one at a time. The new number's code is
    checked before the current number's: a wrong one commits only its own
    attempt, never the other code's use.

    The login asking must be at least a week old (`login_age`, D-109): a
    SIM swapper's never is.

    Raises RoleNotAllowed, PhoneUnchanged, LoginTooRecent, StepUpRequired,
    PhoneChangeTakingEffect (the change waiting is past its 72 hours),
    PhoneInUse (the new number has an account, or another is waiting for
    it), what service.check_phone_code raises for the new number's code, and
    what step_up_service.consume raises for the current number's.
    """
    ensure_new_phone(account, new_phone)
    login_age.ensure_established_unless_passkey(db, account.id, authenticated_at, now)
    if step_up_code is None:
        raise StepUpRequired()
    return _claim(
        db,
        account,
        new_phone,
        new_phone_code,
        step_up_code,
        now,
        without_current_number=False,
        session_id=session_id,
    )


def request_change_without_current_number(
    db: Session,
    account: Account,
    new_phone: str,
    new_phone_code: str,
    authenticated_at: datetime | None,
    now: datetime,
    step_up_code: str | None = None,
    *,
    session_id: uuid.UUID | None = None,
) -> PhoneChangeState:
    """Start moving the account onto `new_phone` when its current number is lost (D-110).

    No code from the current number can be had, so the login is the proof:
    it must be at least LOST_NUMBER_LOGIN (14 days) old, and the change waits
    PHONE_CHANGE_WAIT_WITHOUT_CURRENT (7 days). If anyone logs in with the
    current number meanwhile, it was not lost, and the change is off
    (`phone_changes.is_void`); the job then drops it and tells the account.
    Otherwise as `request_change`, with a login code to `new_phone`.

    An account with a passkey proves it with the passkey instead of the
    login's age: `step_up_code` is then a passkey's grant for `change_phone`
    to exactly `new_phone`, so a stolen session cannot use this path around
    the passkey (D-113).

    Raises RoleNotAllowed, PhoneUnchanged, LoginTooRecent, StepUpRequired,
    PhoneChangeTakingEffect, PhoneInUse, what service.check_phone_code raises
    for the new number's code, and what step_up_service.consume raises.
    """
    ensure_new_phone(account, new_phone)
    if passkeys.has_any(db, account.id):
        if step_up_code is None:
            raise StepUpRequired()
    else:
        login_age.ensure_established(authenticated_at, now, login_age.LOST_NUMBER_LOGIN)
        step_up_code = None
    return _claim(
        db,
        account,
        new_phone,
        new_phone_code,
        step_up_code,
        now,
        without_current_number=True,
        session_id=session_id,
    )


def _claim(
    db: Session,
    account: Account,
    new_phone: str,
    new_phone_code: str,
    step_up_code: str | None,
    now: datetime,
    *,
    without_current_number: bool,
    session_id: uuid.UUID | None,
) -> PhoneChangeState:
    """Both locks, the codes, the checks and the waiting row. Commits.

    `session_id` is the login asking, kept with the row so the wait never
    keeps that login alive (D-176): asking again from it restarts the wait
    and holds nothing.

    `step_up_code` is spent when given: a code from the current number, or a
    passkey's grant (D-113). Without the current number and no passkey,
    there is none (D-110).
    """
    login.lock_phones(db, login.phone_of(account), new_phone)
    waiting = _locked_change(db, account.id)
    if waiting is not None and phone_changes.is_due(waiting, now):
        db.rollback()
        raise PhoneChangeTakingEffect()
    # Only its own: the number's other account may be someone else's, and must
    # not be able to keep this one there (D-258).
    if account.deletion_requested_at is not None:
        db.rollback()
        raise DeletionWaitingOnNumber()

    new_number = login.check_phone_code(
        db, new_phone, new_phone_code, now, purpose=LOGIN_PURPOSE
    )
    proved_by = "login"
    if step_up_code is not None:
        method = step_ups.consume(
            db, account, "change_phone", new_phone, step_up_code, now
        )
        proved_by = "code" if method == "phone_code" else "passkey"
    if not _has_room(db, new_phone, [account]):
        db.rollback()
        raise PhoneInUse()

    login.spend_code(new_number, now)
    takes_effect_at = now + wait_for(without_current_number)
    values = {
        "new_phone": new_phone,
        "requested_at": now,
        "takes_effect_at": takes_effect_at,
        "without_current_number": without_current_number,
        "proved_by": proved_by,
        "requested_by_session": session_id,
        "updated_at": now,
    }
    try:
        db.execute(
            insert(AccountPhoneChange)
            .values(account_id=account.id, role=account.role, created_at=now, **values)
            .on_conflict_do_update(
                index_elements=[AccountPhoneChange.account_id], set_=values
            )
        )
    except IntegrityError:
        # Another account of this role is already waiting for this number: the
        # database's own rule (uq_account_phone_change_new_phone) is the check.
        db.rollback()
        raise PhoneInUse() from None
    details: dict[str, object] = {"takes_effect_at": takes_effect_at.isoformat()}
    if without_current_number:
        details["without_current_number"] = True
    notifications.record(
        db,
        account_id=account.id,
        notification_type="phone_change_requested",
        now=now,
        details=details,
    )
    db.commit()
    return get_for_account(db, account, now)


def cancel(db: Session, account: Account, now: datetime) -> None:
    """Drop a new number still waiting, so the account keeps the one it has.

    No code is asked for: cancelling only keeps the number the account
    already logs in with, and the owner must be able to do it from any of
    their sessions, even while someone else holds their number. Nothing
    waiting is fine, and safe to repeat. Raises PhoneChangeTakingEffect once
    the 72 hours are over.
    """
    waiting = _locked_change(db, account.id)
    if waiting is None:
        # Nothing written: this only ends the transaction and its lock.
        db.commit()
        return
    if phone_changes.is_due(waiting, now):
        db.rollback()
        raise PhoneChangeTakingEffect()
    db.delete(waiting)
    notifications.record(
        db, account_id=account.id, notification_type="phone_change_cancelled", now=now
    )
    db.commit()


def run_changes(
    session_factory: Callable[[], AbstractContextManager[Session]], now: datetime
) -> ChangeRun:
    """One run of the job: make every change whose wait is over.

    It also looks at every change made without the current number, due or
    not, and drops any that number has logged in since (D-110), so the
    account hears of it within a minute. Each in its own transaction, so one
    that fails leaves the rest made.
    """
    with session_factory() as db:
        due = list(
            db.scalars(
                select(AccountPhoneChange.id)
                .where(
                    (AccountPhoneChange.takes_effect_at <= now)
                    | AccountPhoneChange.without_current_number
                )
                .order_by(AccountPhoneChange.takes_effect_at, AccountPhoneChange.id)
                .limit(MAX_CHANGES_PER_RUN)
            ).all()
        )
    outcomes: list[Outcome | None] = []
    for change_id in due:
        with session_factory() as db:
            outcomes.append(
                on_its_own(
                    "phone_change",
                    change_id,
                    partial(make_change, db, change_id, now),
                    None,
                )
            )
    run = ChangeRun(
        due=len(due),
        made=outcomes.count("made"),
        dropped=outcomes.count("dropped"),
        voided=outcomes.count("voided"),
    )
    logger.info(
        "phone_change.run due=%d made=%d dropped=%d voided=%d",
        run.due,
        run.made,
        run.dropped,
        run.voided,
    )
    return run


def make_change(db: Session, change_id: uuid.UUID, now: datetime) -> Outcome | None:
    """Move one account onto its new number, if its 72 hours are over. Commits.

    Both numbers are locked first, as for asking, then the change and the
    account, and the change is read again under the locks: one already made
    by another run, or not yet due, is left alone (None). One made without
    the current number, which that number has logged in since, is dropped
    and the account told ("voided", D-110); the lock on the current number
    means a login with it lands wholly before or wholly after the move. Once
    due, a change can be neither cancelled nor replaced, so its numbers
    cannot change between the first read and the locks.
    If the new number no longer has room for it (`_has_room`), the change is
    dropped and the owner told ("dropped"). Otherwise the account takes the new number,
    every session ends and every push token is forgotten, and the owner is
    told when they next log in ("made"). The old number is let go.
    """
    found = db.execute(
        select(Account.phone, AccountPhoneChange.new_phone)
        .join(Account, Account.id == AccountPhoneChange.account_id)
        .where(AccountPhoneChange.id == change_id)
    ).first()
    # A deleted account has no number, and its waiting change was erased
    # with it (D-122); either way there is nothing to make.
    old_phone, new_phone = (None, None) if found is None else found
    if old_phone is None or new_phone is None:
        db.commit()
        return None
    login.lock_phones(db, old_phone, new_phone)
    change = db.scalars(
        select(AccountPhoneChange)
        .where(AccountPhoneChange.id == change_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if change is None:
        db.commit()
        return None
    if phone_changes.is_void(db, change):
        db.delete(change)
        notifications.record(
            db,
            account_id=change.account_id,
            notification_type="phone_change_cancelled",
            now=now,
            details={"reason": "logged_in_with_current_number"},
        )
        db.commit()
        logger.info("phone_change.voided change_id=%s", change_id)
        return "voided"
    if not phone_changes.is_due(change, now):
        db.commit()
        return None
    # The number's other account moves too only when it is known to be the
    # same person's (`_left_behind`).
    accounts = list(
        db.scalars(
            select(Account)
            .where(Account.phone == old_phone)
            .order_by(Account.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    )

    moving = next(account for account in accounts if account.id == change.account_id)
    left = _left_behind(
        db,
        moving,
        accounts,
        change.requested_at,
        by_code=_by_code(db, moving, change),
    )
    # The asking account comes first: it moves alone if only it has room.
    going = [account for account in accounts if account.role != left]
    if not _has_room(db, new_phone, going):
        going = [moving]
    db.delete(change)
    if not _has_room(db, new_phone, going):
        notifications.record(
            db,
            account_id=change.account_id,
            notification_type="phone_change_failed",
            now=now,
        )
        db.commit()
        logger.warning("phone_change.dropped change_id=%s", change_id)
        return "dropped"

    # One left behind keeps its number, its sign-ins and its question.
    for account in going:
        account.phone = new_phone
        account.updated_at = now
        # The code to the new number was right when the change was asked for.
        # It says so of the account that asked, never of the other side: a
        # stranger holding this number can open that side themselves (AU1).
        if account.id == change.account_id:
            return_service.number_moved(db, account, change.requested_at, now)
        ended = login.logout_all_sessions(db, account.id, now)
        notifications.record(
            db,
            account_id=account.id,
            notification_type="phone_changed",
            now=now,
            details={"sessions_ended": ended},
        )
    db.commit()
    return "made"


def export_for_account(db: Session, account_id: uuid.UUID) -> list[ExportedSection]:
    """A new number the account is waiting to move onto, if any."""
    waiting = db.scalars(
        select(AccountPhoneChange).where(AccountPhoneChange.account_id == account_id)
    ).first()
    return [
        build_section(
            "phone_change",
            table="account_phone_change",
            purpose=(
                "A new phone number you asked to log in with, and when it "
                "takes over: a new number waits 72 hours, so someone who took "
                "over your current number cannot move your account before you "
                "notice. Until then you log in with your current number. Once "
                "the change is made or cancelled this is deleted; we keep no "
                "earlier numbers."
            ),
            objects=[waiting] if waiting is not None else [],
            fields=EXPORT_FIELDS,
        )
    ]


def _locked_change(db: Session, account_id: uuid.UUID) -> AccountPhoneChange | None:
    return db.scalars(
        select(AccountPhoneChange)
        .where(AccountPhoneChange.account_id == account_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
