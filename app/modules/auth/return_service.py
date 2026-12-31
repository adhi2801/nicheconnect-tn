"""Returns, as rows: opening one for a sign-in that could not be trusted (AU1).

`returning.py` is the rule and `models/account_return.py` the tables. This
gathers the rule's facts, opens or joins the return, and records the code
logins that were trusted. Every way into an existing account asks here:
a phone code, a passkey, and refreshing only carries what the login was told.

Nothing opens while `ACCOUNT_RETURNS_ENFORCE` is off, and it stays off until
alerts can be delivered (AU1 decision 8): limiting an owner who is never told
would only lock them out. Turning it off again stops new returns; it never
makes a limited session trusted.
"""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete, exists, func, insert, or_, select, update
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session, aliased

from app.core.config import settings
from app.core.export import ExportedSection, allow, build_section
from app.modules.auth import account_pass, return_link, returning
from app.modules.auth.exceptions import ContinuityRequired, PasskeyInvalid
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import (
    HOLDS_LIFT_AFTER,
    LAST_WARNING,
    SETTLED_BY_NOBODY,
    AccountReturn,
    AccountReturnAlert,
)
from app.modules.auth.models.auth_session import AuthSession
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.brand_team import BrandMember
from app.modules.auth.models.device_token import DeviceToken
from app.modules.auth.models.passkey import Passkey, PasskeyReset
from app.modules.auth.returning_routes import STEP_UP_CLASS, ReturnClass, class_of

EXPORTED_TABLES = frozenset({"account_return", "account_return_alert"})
# Never the lock link's hash: it would help someone who took the file.
RETURN_EXPORT_FIELDS = allow(
    "id",
    "trigger",
    "band",
    "opened_at",
    "last_code_login_before",
    "holds_lift_at",
    "locked_at",
    "closed_at",
    "closed_by",
    "created_at",
    "updated_at",
)
ALERT_EXPORT_FIELDS = allow(
    "id",
    "return_id",
    "channel",
    "kind",
    "due_at",
    "sent_at",
    "failed_at",
    "created_at",
    "updated_at",
)


def on_code_sign_in(
    db: Session, account: Account, now: datetime, *, pass_shown: str | None
) -> uuid.UUID | None:
    """The return that limits this sign-in by a phone code, or None: trusted.

    The caller holds the number's lock and commits. A trusted one is
    recorded as the account's last code login; a limited one never is, so a
    stranger signing in every week stays a stranger.

    The number's code with this account's own pass is its owner's proof (Adhi,
    27 December 2026): it settles an open return, a locked one too.
    """
    _lock(db, account)
    already = open_return(db, account.id)
    if _proved_by_pass(db, account, already, now, pass_shown):
        if already is not None:
            close_as_owners(db, account, already, now, closed_by="pass")
        account.last_code_login_at = now
        return None
    # One already open is honoured with the switch off too: turning it off
    # stops new returns, it never lets a possible stranger in.
    if already is not None or settings.account_returns_enforce:
        found = _judged(db, account, already, now, pass_shown)
        if (
            already is not None
            and found is not None
            and _someone_else_since(db, account, already, now)
        ):
            return _supersede(db, account, already, found, now)
        # Locked by its owner from an alert: every code login is limited
        # until a proof from before it settles whose account this is.
        if already is not None and already.locked_at is not None:
            return already.id
        if found is not None:
            # One per account: a second sign-in joins the first, whatever
            # its own reason was.
            return already.id if already else _open(db, account, found, now)
    account.last_code_login_at = now
    return None


def on_passkey_sign_in(
    db: Session, account: Account, passkey: Passkey, now: datetime
) -> uuid.UUID | None:
    """The return that limits this sign-in by a passkey, or None: trusted.

    A passkey from before the account's open return is the owner's proof, so
    it settles the return: every session the return limited ends, and every
    key added during it goes. A key added while the return was open, by
    whoever was signed in, proves nothing about it and is limited by it. The
    caller holds the key's row and commits.

    One a reset switched off does this and nothing else: with no return for it
    to settle it is refused. Raises PasskeyInvalid for that.
    """
    if passkey.disabled_at is None and open_return(db, account.id) is None:
        return None
    _lock(db, account)
    waiting = open_return(db, account.id)  # settled while we waited, perhaps
    if passkey.disabled_at is not None and (
        waiting is None or passkey.created_in_return_id == waiting.id
    ):
        db.rollback()
        raise PasskeyInvalid()
    if waiting is None:
        return None
    if passkey.created_in_return_id == waiting.id:
        return waiting.id
    close_as_owners(
        db,
        account,
        waiting,
        now,
        closed_by="passkey",
        undo_reset_of=passkey.disabled_at,
    )
    return None


def close_as_owners(
    db: Session,
    account: Account,
    found: AccountReturn,
    now: datetime,
    *,
    closed_by: str,
    undo_reset_of: datetime | None = None,
) -> None:
    """Close a return as the owner's, and clear away what it let in: every
    sign-in it still limits ends. The caller holds the account's row.

    `undo_reset_of` is when the reset to undo took effect: the keys it switched
    off work again, and so does passkey-only sign-in if it was on. Only for a
    proof by one of those keys: whoever holds it did not lose them, so the
    reset was someone else's. Any other proof, a newer passkey too, may come
    from an owner whose phone, with the old keys on it, was stolen; so may
    keys an earlier reset switched off, which stay off.
    """
    end_limited_sign_ins(db, found, now)
    db.execute(delete(Passkey).where(Passkey.created_in_return_id == found.id))
    if undo_reset_of is not None:
        undone = list(
            db.scalars(
                select(Passkey).where(
                    Passkey.account_id == account.id, Passkey.disabled_at == undo_reset_of
                )
            )
        )
        if any(key.was_passkey_only for key in undone) and not account.passkey_only:
            account.passkey_only = True
            account.updated_at = now
        for key in undone:
            key.disabled_at = None
            key.was_passkey_only = False
            key.updated_at = now
    found.closed_at = now
    found.closed_by = closed_by
    found.updated_at = now
    if closed_by != "code":  # that one is told with how many codes are left
        owner_is_told_it_was_proved(db, found.id, now)


def over_if_unused(db: Session, account_id: uuid.UUID, now: datetime) -> None:
    """Close a return whose last sign-in the owner has just ended.

    They answered it, so the next sign-in is a new question: it gets its own
    date, band and warnings. Not when a sign-in only ran out or signed itself
    out: that person may come back, to work they began since. Never a locked
    one, whose owner lifts it. The caller holds the account's row and commits.
    """
    found = open_return(db, account_id)
    if found is None or found.locked_at is not None or limits_someone(db, found, now):
        return
    found.closed_at = now
    found.closed_by = "ended"
    found.updated_at = now


def limits_someone(db: Session, found: AccountReturn, at: datetime) -> bool:
    """Whether the return was in force at that moment: locked by its owner, or
    limiting a sign-in that was live."""
    if found.locked_at is not None and found.locked_at <= at:
        return True
    ended = func.least(AuthSession.used_at, AuthSession.revoked_at)
    return bool(
        db.scalar(
            select(
                exists().where(
                    AuthSession.account_id == found.account_id,
                    AuthSession.untrusted_return_id == found.id,
                    AuthSession.created_at <= at,
                    AuthSession.expires_at > at,
                    or_(ended.is_(None), ended > at),
                )
            )
        )
    )


def number_moved(
    db: Session, account: Account, proven_at: datetime, now: datetime
) -> None:
    """The account has left the number its open return was about, for one its
    owner proved then. Only for the account that asked for the move. The caller
    holds the account's row and commits."""
    account.last_code_login_at = max(account.last_code_login_at or proven_at, proven_at)
    found = open_return(db, account.id)
    if found is not None:
        found.closed_at = now
        found.closed_by = "moved"
        found.updated_at = now


def in_question(db: Session, account: Account, asked_at: datetime) -> bool:
    """Whether no trusted sign-in by code says that whoever held this account's
    number lately owned the account too (D-258). If so, another account on the
    number may not carry it to a new one, whatever the switch says.

    A passkey does not count: it shows the owner is there, not that the number
    is still theirs. Judged as of the day the move was asked for, so a return
    opened since changes nothing, unless its owner has locked the account.
    """
    found = open_return(db, account.id)
    if found is not None and (found.locked_at is not None or found.opened_at <= asked_at):
        return True
    return _judged(db, account, None, asked_at, None) is not None


def owner_is_told_it_was_proved(db: Session, return_id: uuid.UUID, now: datetime) -> None:
    """Leave the notice that somebody proved a sign-in was the owner's. If it
    was not, the owner must hear, above all when it lifted their lock."""
    waiting = {"due_at": now, "sent_at": None, "failed_at": None, "updated_at": now}
    db.execute(
        postgresql.insert(AccountReturnAlert)
        .values(
            return_id=return_id,
            channel="account",
            kind="settled",
            created_at=now,
            **waiting,
        )
        # One earlier device may vouch for a second sign-in: told again.
        .on_conflict_do_update(
            index_elements=["return_id", "kind", "channel", "device_token_id"],
            set_=waiting,
        )
    )


def end_limited_sign_ins(db: Session, found: AccountReturn, now: datetime) -> None:
    """End every sign-in the return limits, and forget the phones they added.

    The caller holds the account's row, as every way of ending a session wants
    (`service.lock_sessions_of`), so no refresh can outlive this.
    """
    limited = (
        AuthSession.account_id == found.account_id,
        AuthSession.untrusted_return_id == found.id,
    )
    db.execute(
        delete(DeviceToken).where(
            DeviceToken.account_id == found.account_id,
            DeviceToken.session_id.in_(select(AuthSession.family_id).where(*limited)),
        )
    )
    db.execute(
        update(AuthSession)
        .where(*limited, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now, updated_at=now)
    )


def _lock(db: Session, account: Account) -> None:
    """The account's row, after the number's lock and before any return's."""
    db.scalars(
        select(Account)
        .where(Account.id == account.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ).one()


# What a limited session reaches. The rest of the table's classes need work a
# later slice builds (the owner's past filtered out of a read, a write kept to
# the session's own things), and are refused
# until it has: a part not built yet closes a door, never leaves one open.
_OPEN_TO_LIMITED = frozenset(
    {ReturnClass.ALLOWED, ReturnClass.OPEN, ReturnClass.CARRY, ReturnClass.PUBLIC}
)

# In an open class, but each can still touch what is the owner's: results
# ranked from their profile, their campaign alerts. Refused until each keeps
# to the session's own.
_NOT_YET = frozenset(
    {
        ("GET", "/api/v1/campaigns/discover/for-me"),
        # Nor made: nothing records which session made one, so confirming could
        # not clear a stranger's away.
        ("POST", "/api/v1/me/campaign-alerts"),
        ("DELETE", "/api/v1/me/campaign-alerts/{alert_id}"),
    }
)


# Routes that keep a limited session to its own things themselves: they take
# `dependencies.LimitedBy` and leave out, or refuse, what is the owner's.
_FILTERED = frozenset(
    {
        ("GET", "/api/v1/auth/me"),
        # Its own record to publish, and the domain creators already see.
        ("GET", "/api/v1/me/returns/confirm/domain"),
        ("GET", "/api/v1/me/sessions"),
        ("DELETE", "/api/v1/me/sessions/{session_id}"),
        ("POST", "/api/v1/auth/logout-all"),
        # Never the owner's phones, which are the ones being alerted.
        ("PUT", "/api/v1/me/devices"),
        ("DELETE", "/api/v1/me/devices/{device_id}"),
        # Only about work begun since the return opened (`LimitedSince`).
        ("GET", "/api/v1/notifications"),
        ("GET", "/api/v1/notifications/unread-count"),
        ("POST", "/api/v1/notifications/read-all"),
        ("POST", "/api/v1/notifications/{notification_id}/read"),
        # Only campaigns begun since, and what hangs from them
        # (`return_seal.began_since`).
        ("GET", "/api/v1/campaigns"),
        ("GET", "/api/v1/campaigns/{campaign_id}"),
        ("GET", "/api/v1/campaigns/{campaign_id}/applications"),
        ("GET", "/api/v1/campaigns/{campaign_id}/summary"),
        ("GET", "/api/v1/campaigns/{campaign_id}/report"),
        ("GET", "/api/v1/campaigns/{campaign_id}/report.csv"),
        ("GET", "/api/v1/applications/me"),
        ("GET", "/api/v1/applications/{application_id}"),
        ("GET", "/api/v1/applications/{application_id}/offers"),
        ("GET", "/api/v1/brief-drafts/{brief_draft_id}"),
        ("GET", "/api/v1/me/campaign-alerts"),
        # Only deals begun since, and what hangs from them (`deal_memo.deal_seal`).
        # Not here: the check on the other side, which counts the pair's
        # earlier deals.
        ("GET", "/api/v1/deal-memos/mine"),
        ("GET", "/api/v1/deal-memos/{memo_id}"),
        ("GET", "/api/v1/deal-memos/{memo_id}/calendar.ics"),
        ("GET", "/api/v1/deal-memos/{memo_id}/drafts"),
        ("GET", "/api/v1/deal-memos/{memo_id}/drafts/{draft_id}/files"),
        ("GET", "/api/v1/deal-memos/{memo_id}/feedback"),
        ("GET", "/api/v1/deal-memos/{memo_id}/notes"),
        ("GET", "/api/v1/deal-memos/{memo_id}/payment"),
        ("GET", "/api/v1/deal-memos/{memo_id}/payment/dispute"),
        ("GET", "/api/v1/deal-memos/{memo_id}/proof"),
        ("GET", "/api/v1/deal-memos/{memo_id}/proof/{proof_id}/files"),
        ("GET", "/api/v1/deal-memos/{memo_id}/record"),
        ("GET", "/api/v1/deal-memos/{memo_id}/record/proof"),
        ("GET", "/api/v1/deal-memos/{memo_id}/shipment"),
        ("GET", "/api/v1/payments/mine"),
        ("GET", "/api/v1/payments/mine/totals"),
        ("GET", "/api/v1/direct-offers"),
        ("GET", "/api/v1/direct-offers/{direct_offer_id}"),
        # Handing in work, on an older deal too while it is due
        # (`deal_memo.dependencies.DeliveryMemo`); the brand sees the badge.
        ("POST", "/api/v1/deal-memos/{memo_id}/drafts"),
        ("POST", "/api/v1/deal-memos/{memo_id}/drafts/uploads"),
        ("POST", "/api/v1/deal-memos/{memo_id}/proof"),
        ("POST", "/api/v1/deal-memos/{memo_id}/proof/uploads"),
        # The other way round: a card for each older deal still open.
        ("GET", "/api/v1/me/older-deals"),
        # Which action the code is for decides: `ensure_action_open`.
        ("POST", "/api/v1/me/step-up"),
    }
)


def ensure_route_open(
    db: Session, return_id: uuid.UUID, method: str, path: str, now: datetime
) -> None:
    """Refuse a limited session a route it may not use yet.

    Denied by default: a route the table does not list is refused. Raises
    ContinuityRequired.
    """
    kind = class_of(method, path)
    if (method, path) in _NOT_YET:
        raise ContinuityRequired()
    if kind in _OPEN_TO_LIMITED or (method, path) in _FILTERED:
        return
    if kind is ReturnClass.HELD and _holds_lifted(db, return_id, now):
        return
    raise ContinuityRequired()


def ensure_action_open(action: str) -> None:
    """Refuse a limited session a code for any change but one kept to its own
    things, before the code is sent. An action the table does not list is
    refused. Raises ContinuityRequired."""
    if STEP_UP_CLASS.get(action) is not ReturnClass.SCOPED:
        raise ContinuityRequired()


def _holds_lifted(db: Session, return_id: uuid.UUID, now: datetime) -> bool:
    """Whether waiting has opened the held routes.

    Only where nobody else could lawfully hold the number yet, 30 days after
    the return opened, while it is open and not locked, and only when no
    trusted session is live: an owner who is still signed in somewhere can
    vouch at once, so their silence is a warning, never a yes.
    """
    trusted = aliased(AuthSession)
    return bool(
        db.scalar(
            select(
                exists().where(
                    AccountReturn.id == return_id,
                    AccountReturn.closed_at.is_(None),
                    AccountReturn.locked_at.is_(None),
                    AccountReturn.holds_lift_at <= now,
                    ~exists().where(
                        trusted.account_id == AccountReturn.account_id,
                        trusted.untrusted_return_id.is_(None),
                        trusted.revoked_at.is_(None),
                        trusted.used_at.is_(None),
                        trusted.expires_at > now,
                    ),
                )
            )
        )
    )


def get(db: Session, return_id: uuid.UUID) -> AccountReturn:
    """The return a limited session belongs to."""
    return db.get_one(AccountReturn, return_id)


def open_return(db: Session, account_id: uuid.UUID) -> AccountReturn | None:
    """The account's open return, if it has one. Never more than one."""
    return db.scalars(
        select(AccountReturn).where(
            AccountReturn.account_id == account_id, AccountReturn.closed_at.is_(None)
        )
    ).first()


def _reset_waits(db: Session, account_id: uuid.UUID) -> bool:
    """A reset nobody has cancelled. A key used since it was asked for cancels
    it, though its row stays until the job settles it (item 79); a key added
    in a return says nothing about whose account this is."""
    return bool(
        db.scalar(
            select(
                exists().where(
                    PasskeyReset.account_id == account_id,
                    ~exists().where(
                        Passkey.account_id == PasskeyReset.account_id,
                        Passkey.created_in_return_id.is_(None),
                        Passkey.last_used_at > PasskeyReset.requested_at,
                    ),
                )
            )
        )
    )


def _proved_by_pass(
    db: Session,
    account: Account,
    already: AccountReturn | None,
    now: datetime,
    pass_shown: str | None,
) -> bool:
    """Whether the app signed in to this account before anything was in question.

    A pass from after the return opened proves nothing about it. While a
    passkey reset waits it proves nothing either: whoever took the owner's
    phone and number could ask for one, and the wait is the owner's to use.
    """
    issued = account_pass.issued_at(account.id, pass_shown, now)
    if issued is None or _reset_waits(db, account.id):
        return False
    # Passes count whole seconds, so one from the same second is not before.
    return already is None or issued + timedelta(seconds=1) <= already.opened_at


def _reset_unsettled(db: Session, account_id: uuid.UUID) -> bool:
    """A reset that switched keys off, with nothing settled since: neither a
    return closed by a proof (`SETTLED_BY_NOBODY` were not), nor
    a code login trusted after it, which its owner's pass proved."""
    return bool(
        db.scalar(
            select(
                exists().where(
                    Passkey.account_id == account_id,
                    Passkey.disabled_at.is_not(None),
                    ~exists().where(
                        Account.id == Passkey.account_id,
                        Account.last_code_login_at >= Passkey.disabled_at,
                    ),
                    ~exists().where(
                        AccountReturn.account_id == Passkey.account_id,
                        AccountReturn.closed_by.not_in(SETTLED_BY_NOBODY),
                        AccountReturn.closed_at >= Passkey.disabled_at,
                    ),
                )
            )
        )
    )


def _judged(
    db: Session,
    account: Account,
    already: AccountReturn | None,
    now: datetime,
    pass_shown: str | None,
) -> returning.Untrusted | None:
    last = account.last_code_login_at or account.created_at
    other_made_at = db.scalar(
        select(Account.created_at).where(
            Account.phone == account.phone, Account.id != account.id
        )
    )
    return returning.judge(
        returning.SignIn(
            now=now,
            by_passkey=False,
            last_code_login_at=last,
            has_account_pass=account_pass.holds(account.id, pass_shown, now),
            # Waiting, or it took effect and nobody has settled whose it is.
            passkey_reset_open=_reset_waits(db, account.id)
            or _reset_unsettled(db, account.id)
            or (
                already is not None
                and already.trigger == returning.ReturnTrigger.PASSKEY_RESET
            ),
            second_side_made=(
                other_made_at is not None
                and other_made_at - last > returning.CODE_GAP_LIMIT
            ),
        )
    )


def _supersede(
    db: Session,
    account: Account,
    already: AccountReturn,
    found: returning.Untrusted,
    now: datetime,
) -> uuid.UUID:
    """Open a new return in the old one's place, when its number may have
    passed on again. Joining the old one would hand this person its date and
    band, and all that those let its sign-ins see.

    A key added during the old one may be the owner's, so it is kept, and may
    not be, so it is limited by the new one and still proves nothing.
    """
    end_limited_sign_ins(db, already, now)
    already.closed_at = now
    already.closed_by = "superseded"
    already.updated_at = now
    db.flush()
    opened = _open(db, account, found, now, locked=already.locked_at is not None)
    db.execute(
        update(Passkey)
        .where(Passkey.created_in_return_id == already.id)
        .values(created_in_return_id=opened, updated_at=now)
    )
    return opened


def _someone_else_since(
    db: Session, account: Account, already: AccountReturn, now: datetime
) -> bool:
    """Whether the number may have passed on again since this return was last
    used: nobody has signed in with a code for as long as a number stays
    unused before it is given out again. Whoever kept signing in kept it."""
    # Each sign-in's first row: a refresh writes a new one, and an app left
    # open refreshes for weeks after its number has gone to someone else.
    signed_in = (
        select(func.min(AuthSession.created_at).label("at"))
        .where(
            AuthSession.account_id == account.id,
            AuthSession.untrusted_return_id == already.id,
        )
        .group_by(AuthSession.family_id)
        .subquery()
    )
    limited = db.scalar(select(func.max(signed_in.c.at)))
    used = [already.opened_at, limited, account.last_code_login_at]
    last = max(moment for moment in used if moment is not None)
    return now - last >= returning.REISSUE_AFTER


def _open(
    db: Session,
    account: Account,
    found: returning.Untrusted,
    now: datetime,
    *,
    locked: bool = False,
) -> uuid.UUID:
    """Open the account's return, and fix who is told. Only one can be open:
    the account's row is locked, and the table's unique index backs it."""
    unlawful = found.band is returning.ReturnBand.STRANGER_UNLAWFUL
    opened = db.scalars(
        insert(AccountReturn)
        .values(
            account_id=account.id,
            trigger=found.trigger.value,
            band=found.band.value,
            opened_at=now,
            last_code_login_before=account.last_code_login_at or account.created_at,
            holds_lift_at=now + HOLDS_LIFT_AFTER if unlawful else None,
            # A lock its owner set stands until they lift it.
            locked_at=now if locked else None,
            created_at=now,
            updated_at=now,
        )
        .returning(AccountReturn.id)
    ).one()
    db.execute(
        update(AccountReturn)
        .where(AccountReturn.id == opened)
        .values(lock_token_hash=return_link.hash_of(return_link.link_for(opened)))
    )
    _owner_is_told(db, opened, "opened", now, now)
    if unlawful:
        # Only here does waiting open anything, so only here is there a day to warn of.
        _owner_is_told(db, opened, "day23", now + HOLDS_LIFT_AFTER - LAST_WARNING, now)
    if _on_a_team(db, account.id):
        db.add(
            AccountReturnAlert(
                return_id=opened,
                channel="team",
                kind="opened",
                due_at=now,
                created_at=now,
                updated_at=now,
            )
        )
    # Who is told is fixed now, before this person can register a phone.
    for phone_id in db.scalars(
        select(DeviceToken.id).where(
            DeviceToken.account_id == account.id, DeviceToken.created_at < now
        )
    ):
        db.add(
            AccountReturnAlert(
                return_id=opened,
                channel="push",
                device_token_id=phone_id,
                kind="opened",
                due_at=now,
                created_at=now,
                updated_at=now,
            )
        )
    return opened


def _owner_is_told(
    db: Session, return_id: uuid.UUID, kind: str, due_at: datetime, now: datetime
) -> None:
    db.add(
        AccountReturnAlert(
            return_id=return_id,
            channel="account",
            kind=kind,
            due_at=due_at,
            created_at=now,
            updated_at=now,
        )
    )


def _on_a_team(db: Session, account_id: uuid.UUID) -> bool:
    """Whether anyone else runs a brand with this person: a live member of
    one, or the owner of one that has a live member."""
    return bool(
        db.scalar(
            select(
                exists().where(
                    BrandMember.removed_at.is_(None),
                    BrandMember.brand_id == Brand.id,
                    or_(
                        BrandMember.account_id == account_id,
                        Brand.account_id == account_id,
                    ),
                )
            )
        )
    )


def export_for_account(db: Session, account_id: uuid.UUID) -> list[ExportedSection]:
    """Every return on the account and who was to be told, oldest first."""
    returns = list(
        db.scalars(
            select(AccountReturn)
            .where(AccountReturn.account_id == account_id)
            .order_by(AccountReturn.opened_at, AccountReturn.id)
        ).all()
    )
    alerts = list(
        db.scalars(
            select(AccountReturnAlert)
            .join(AccountReturn, AccountReturn.id == AccountReturnAlert.return_id)
            .where(AccountReturn.account_id == account_id)
            .order_by(AccountReturnAlert.due_at, AccountReturnAlert.id)
        ).all()
    )
    return [
        build_section(
            "account_returns",
            table="account_return",
            purpose=(
                "Times someone signed in with your number after a long gap, or "
                "while your passkeys were being reset, so we limited what that "
                "sign-in could do until it was proven to be you: why, when, and "
                "how it was settled."
            ),
            objects=returns,
            fields=RETURN_EXPORT_FIELDS,
        ),
        build_section(
            "account_return_alerts",
            table="account_return_alert",
            purpose=(
                "The alerts about those sign-ins: to one of your phones, by "
                "email, or to those who run a brand with you, when each was due, and whether it was sent."
            ),
            objects=alerts,
            fields=ALERT_EXPORT_FIELDS,
        ),
    ]
