"""Sending what the in-app list holds to the browsers a person chose (E1, D-254).

Two steps, run every minute, one run at a time (`delivery_jobs`):

1. **Plan.** Every new notice of someone with a browser turned on gets one row
   per browser, with the moment `preference_service.decide` gives it.
2. **Send.** Rows whose moment has come go out, urgent ones first; a deal's
   updates go as one alert.

**Nothing is held open while a push service is called:** the try is counted
and committed first, so a crash in the middle is a try spent, never a loop,
and at worst a second copy, which replaces one not delivered yet (`topic`).

**One alert that goes wrong is that alert's trouble**, whatever went wrong: it
is put off, told to us, and the run carries on (`_send_safely`). Locks are
taken in one order everywhere: a browser, then what was sent to it.

**An alert says little.** What it is about and which deal, so the website can
open the right page; never a name, an amount or anything a person typed. It
shows on a locked screen, and nobody may write to a stranger's.
"""

import hashlib
import json
import logging
import random
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from urllib.parse import urlsplit

import httpx2
from sqlalchemy import and_, delete, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core import web_push
from app.core.deadline import Deadline
from app.core.job_runs import within_budget
from app.modules.auth import push_service
from app.modules.auth.models.account import Account
from app.modules.auth.models.push_subscription import PushSubscription
from app.modules.notifications import preference_service
from app.modules.notifications.delivery_models import MAX_TRIES, NotificationDelivery
from app.modules.notifications.models import Notification
from app.modules.notifications.preference_models import URGENT_TYPES

logger = logging.getLogger(__name__)

JOB = "alerts"
# A notice older than this is not news: it stays in the app.
NEWS_FOR = timedelta(hours=24)
# However often it was held or put off, nothing older than this goes out.
OLDEST = timedelta(hours=48)
# How many rows one run plans; how many it takes up to send at a time, and how
# many times, so rows for a service that is down never fill a whole run.
PLAN_AT_MOST = 1_000
SEND_AT_MOST = 1_000
ROUNDS = 10
# One call, its connect and read included (backend.md section 6).
CALL_SECONDS = 15.0
# The wait before a second and a third try, with jitter.
FIRST_WAIT = timedelta(minutes=1)
LONGEST_WAIT = timedelta(hours=1)
# One account's alerts failing this often in a row, or costing this much of a
# run in waiting, rest for a while. A push service rests for everyone only once
# this many accounts have had that trouble with it: everyone on Chrome shares
# one address, and one person's trouble must never silence them all.
FAILURES_BEFORE_REST = 3
LOST_BEFORE_REST = timedelta(seconds=10)
ACCOUNTS_BEFORE_ALL_FAIL = 3
ACCOUNTS_BEFORE_ALL_HANG = 2
REST_FOR = timedelta(minutes=5)
# Warn when, of the last hour's tries, at least this many ended and at least
# this share failed.
WARN_WINDOW = timedelta(hours=1)
WARN_FROM = 10
WARN_SHARE = 0.2

PUSH = "push"
DIGEST_KEY = "digest"


@dataclass(frozen=True)
class SendingRun:
    planned: int
    sent: int
    waiting: int
    failed: int
    dropped: int


# --- planning --------------------------------------------------------------------------


def plan(db: Session, now: datetime) -> int:
    """One row for each new notice and browser. Commits. Returns how many.

    Only what happened after the browser was turned on: turning alerts on
    never replays the past. Found by what has no row yet, not by a mark of
    how far we got, so a notice committed late is never passed over.
    """
    found = db.execute(
        select(Notification, PushSubscription.id)
        .join(PushSubscription, PushSubscription.account_id == Notification.account_id)
        .where(
            Notification.created_at > now - NEWS_FOR,
            Notification.created_at >= PushSubscription.created_at,
            ~exists().where(
                NotificationDelivery.notification_id == Notification.id,
                NotificationDelivery.channel == PUSH,
                NotificationDelivery.subscription_id == PushSubscription.id,
            ),
        )
        # Urgent first: news of one campaign can go to thousands.
        .order_by(
            Notification.notification_type.in_(URGENT_TYPES).desc(),
            Notification.created_at,
            Notification.id,
            PushSubscription.id,
        )
        .limit(PLAN_AT_MOST)
        # Held until the rows are in: one deleted meanwhile, by a logout or an
        # account's end, would fail the whole plan. One being deleted now is
        # passed over.
        .with_for_update(
            read=True,
            key_share=True,
            skip_locked=True,
            of=[Notification, PushSubscription],
        )
    ).all()
    if not found:
        db.rollback()
        return 0
    prefs = preference_service.get_many(db, {n.account_id for n, _ in found})
    rows = []
    for notice, subscription_id in found:
        how = preference_service.decide(
            prefs[notice.account_id], notice.notification_type, now
        )
        muted = how.how == preference_service.IN_APP_ONLY
        rows.append(
            {
                "notification_id": notice.id,
                "channel": PUSH,
                "subscription_id": subscription_id,
                "urgent": notice.notification_type in URGENT_TYPES,
                "collapse_key": (
                    DIGEST_KEY
                    if how.how == preference_service.DIGEST
                    else collapse_key(notice)
                ),
                "state": "dropped" if muted else "waiting",
                "reason": "muted" if muted else None,
                "send_at": how.send_at or now,
                "created_at": now,
                "updated_at": now,
            }
        )
    db.execute(insert(NotificationDelivery).values(rows).on_conflict_do_nothing())
    db.commit()
    return len(rows)


def collapse_key(notice: Notification) -> str:
    """One deal's updates share a key; a notice about the account has its own,
    so a second security alert never hides the first."""
    if notice.application_id is not None:
        return f"deal:{notice.application_id}"
    if notice.campaign_id is not None:
        return f"campaign:{notice.campaign_id}"
    return f"notice:{notice.id}"


# --- sending ---------------------------------------------------------------------------


def message_for(notices: list[Notification], key: str) -> bytes:
    """What the browser is told: what it is about, which one, and how many."""
    newest = max(notices, key=lambda notice: (notice.created_at, notice.id))
    about, _, _ = key.partition(":")
    told: dict[str, object] = {
        "v": 1,
        "about": "account" if about == "notice" else about,
        "count": len(notices),
        "urgent": any(n.notification_type in URGENT_TYPES for n in notices),
    }
    if key != DIGEST_KEY:
        if newest.application_id is not None:
            told["application_id"] = str(newest.application_id)
        if newest.campaign_id is not None:
            told["campaign_id"] = str(newest.campaign_id)
    return json.dumps(told, separators=(",", ":")).encode()


def topic_for(subscription_id: uuid.UUID, key: str, urgent: bool) -> str:
    """32 characters that mean nothing to the push service, the same for the
    same browser and key. Urgent ones apart: the service drops an undelivered
    message for a newer one of its topic, and the other side of a deal must
    not be able to do that to an urgent one by writing a note."""
    digest = hashlib.sha256(f"{subscription_id}|{key}|{urgent}".encode()).digest()
    return web_push.encode(digest[:24])


def send_due(
    db: Session,
    client: httpx2.Client,
    signer: web_push.Signer,
    clock: Callable[[], datetime],
    *,
    budget: Deadline | None = None,
    jitter: Callable[[], float] = random.random,
) -> Counter[str]:
    """Send every alert whose moment has come. Commits as it goes."""
    done: Counter[str] = Counter()
    now = clock()
    done["dropped"] += _safely(db, "drop", lambda: _drop_turned_off(db, now)) or 0
    db.commit()
    trouble = _Trouble()
    for _ in range(ROUNDS):
        due = db.execute(
            select(
                NotificationDelivery.id,
                NotificationDelivery.subscription_id,
                NotificationDelivery.collapse_key,
                NotificationDelivery.urgent,
                NotificationDelivery.tries,
            )
            .where(
                NotificationDelivery.channel == PUSH,
                NotificationDelivery.state == "waiting",
                NotificationDelivery.send_at <= now,
                # Turned off since: the next run drops it.
                NotificationDelivery.subscription_id.is_not(None),
            )
            .order_by(
                NotificationDelivery.urgent.desc(),
                NotificationDelivery.send_at,
                NotificationDelivery.id,
            )
            .limit(SEND_AT_MOST)
        ).all()
        db.commit()
        # Each alert's rows, with how often each has been tried.
        alerts: dict[tuple[uuid.UUID, str, bool], dict[uuid.UUID, int]] = {}
        for row_id, subscription_id, key, urgent, tries in due:
            if subscription_id is not None:
                alerts.setdefault((subscription_id, key, urgent), {})[row_id] = tries
        handled = 0
        for alert, rows in within_budget(alerts.items(), budget, JOB):
            done.update(
                _send_safely(db, client, signer, clock, alert, rows, trouble, jitter)
            )
            handled += 1
        if handled < len(alerts) or len(due) < SEND_AT_MOST:
            break
    return done


@dataclass
class _Trouble:
    """Whose alerts went wrong, and where, in this run."""

    # In a row, by account.
    in_a_row: Counter[uuid.UUID] = field(default_factory=Counter)
    lost: dict[uuid.UUID, timedelta] = field(default_factory=dict)
    # Accounts it failed since it last answered, by host; and those that
    # waited too long, by push service, whichever of its hosts it was.
    failed: dict[str, set[uuid.UUID]] = field(default_factory=dict)
    hung: dict[str, set[uuid.UUID]] = field(default_factory=dict)

    def rests(self, account_id: uuid.UUID, host: str) -> bool:
        hung = self.hung.get(web_push.service_of(host), set())
        return (
            self.in_a_row[account_id] >= FAILURES_BEFORE_REST
            or self.lost.get(account_id, timedelta()) >= LOST_BEFORE_REST
            or len(self.failed.get(host, set())) >= ACCOUNTS_BEFORE_ALL_FAIL
            or len(hung) >= ACCOUNTS_BEFORE_ALL_HANG
        )

    def after(
        self, account_id: uuid.UUID, host: str, answer: web_push.Answer, took: timedelta
    ) -> None:
        if answer.outcome != web_push.Outcome.TRY_LATER:
            self.in_a_row[account_id] = 0
            self.failed.pop(host, None)
            return
        self.in_a_row[account_id] += 1
        self.lost[account_id] = self.lost.get(account_id, timedelta()) + took
        if self.lost[account_id] >= LOST_BEFORE_REST:
            self.hung.setdefault(web_push.service_of(host), set()).add(account_id)
        # "Too many" is about that one browser (RFC 8030 section 8.4).
        if answer.status != 429:
            self.failed.setdefault(host, set()).add(account_id)


def _send_safely(
    db: Session,
    client: httpx2.Client,
    signer: web_push.Signer,
    clock: Callable[[], datetime],
    alert: tuple[uuid.UUID, str, bool],
    rows: dict[uuid.UUID, int],
    trouble: _Trouble,
    jitter: Callable[[], float],
) -> Counter[str]:
    """`_send_one`, with anything it raises kept to this alert: told to us by
    its kind only, since its text can hold the address, and put off."""
    found = _safely(
        db,
        "one",
        lambda: _send_one(db, client, signer, clock, alert, list(rows), trouble, jitter),
    )
    if found is not None:
        return found
    put_off = _safely(
        db, "put_off", lambda: _put_off(db, alert[0], rows, clock(), jitter)
    )
    return put_off if put_off is not None else Counter()


def _safely[T](db: Session, what: str, work: Callable[[], T]) -> T | None:
    """What `work` returns, or None once it failed, which we are told."""
    try:
        return work()
    except Exception as error:
        db.rollback()
        logger.error("alerts.%s_failed kind=%s", what, type(error).__name__)
        return None


def _put_off(
    db: Session,
    subscription_id: uuid.UUID,
    rows: dict[uuid.UUID, int],
    now: datetime,
    jitter: Callable[[], float],
) -> Counter[str]:
    """After an alert broke: a try, even if it never got as far as calling, so
    that one which always breaks ends after three."""
    _lock_browser(db, subscription_id)
    done: Counter[str] = Counter()
    for row in _locked(db, list(rows)):
        if row.state != "waiting":
            continue
        if row.tries == rows[row.id]:
            # Never past the last: one cut off in its third call has had it.
            row.tries = min(row.tries + 1, MAX_TRIES)
        _settle(row, web_push.Answer(web_push.Outcome.TRY_LATER, 0), now, jitter)
        done[row.state] += 1
    db.commit()
    return done


def _lock_browser(db: Session, subscription_id: uuid.UUID) -> None:
    """Before what was sent to it, as a logout takes them."""
    db.execute(
        select(PushSubscription.id)
        .where(PushSubscription.id == subscription_id)
        .with_for_update()
    )


def _locked(db: Session, row_ids: list[uuid.UUID]) -> list[NotificationDelivery]:
    """The rows as they are now, those still there, locked in one order."""
    return list(
        db.scalars(
            select(NotificationDelivery)
            .where(NotificationDelivery.id.in_(row_ids))
            .order_by(NotificationDelivery.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )


def _drop_turned_off(db: Session, now: datetime) -> int:
    """Rows still waiting for a browser since turned off, or logged out."""
    ended = db.scalars(
        update(NotificationDelivery)
        .where(
            NotificationDelivery.state == "waiting",
            NotificationDelivery.channel == PUSH,
            NotificationDelivery.subscription_id.is_(None),
        )
        .values(state="dropped", reason="turned_off", updated_at=now)
        .returning(NotificationDelivery.id)
    ).all()
    return len(ended)


def _send_one(
    db: Session,
    client: httpx2.Client,
    signer: web_push.Signer,
    clock: Callable[[], datetime],
    alert: tuple[uuid.UUID, str, bool],
    row_ids: list[uuid.UUID],
    trouble: _Trouble,
    jitter: Callable[[], float],
) -> Counter[str]:
    """One alert, for the rows that still deserve it. What became of each row."""
    now = clock()
    subscription_id, key, urgent = alert
    # Read afresh: the person may have opened the app, muted this, logged out
    # or been suspended since the run began.
    browser = push_service.to_alert(db, subscription_id, now)
    rows = db.execute(
        select(NotificationDelivery, Notification, Account)
        .join(Notification, Notification.id == NotificationDelivery.notification_id)
        .join(Account, Account.id == Notification.account_id)
        .where(
            NotificationDelivery.id.in_(row_ids), NotificationDelivery.state == "waiting"
        )
    ).all()
    if browser is None or not rows:
        db.commit()  # The next run drops what waits for it.
        return Counter()
    prefs = preference_service.get(db, browser.account_id)
    done: Counter[str] = Counter()
    live: list[tuple[NotificationDelivery, Notification]] = []
    for row, notice, account in rows:
        reason = _no_longer(row, notice, account, browser, prefs, now)
        if reason is None:
            quiet_until = preference_service.quiet_until(prefs, now)
            if (
                quiet_until is not None
                and not urgent
                and (key != DIGEST_KEY or preference_service.digest_is_late(prefs, now))
            ):
                # A retry, or a run that came late, in their quiet hours.
                row.send_at = quiet_until
                row.updated_at = now
                done["waiting"] += 1
                continue
            live.append((row, notice))
            continue
        row.state = "failed" if reason == "tries_spent" else "dropped"
        row.reason = reason
        row.updated_at = now
        done[row.state] += 1
    if not live:
        db.commit()
        return done
    host = urlsplit(browser.endpoint).hostname or ""
    if trouble.rests(browser.account_id, host):
        for row, _ in live:  # No try is spent, and they make room for others.
            row.send_at = now + REST_FOR
            row.updated_at = now
        db.commit()
        done["waiting"] += len(live)
        return done
    account_id = browser.account_id
    to = web_push.Subscription(browser.endpoint, browser.public_key, browser.auth_secret)
    message = message_for([notice for _, notice in live], key)
    tried = [row.id for row, _ in live]
    for row, _ in live:
        row.tries += 1
        row.updated_at = now
    db.commit()

    answer = _call(
        client,
        to,
        message,
        signer,
        now,
        urgent,
        topic_for(subscription_id, key, urgent),
    )

    trouble.after(account_id, host, answer, clock() - now)
    now = clock()
    # The browser first, as a logout takes them; then its rows, read again:
    # while the service was answering, any of them may have been deleted.
    _lock_browser(db, subscription_id)
    for row in _locked(db, tried):
        _settle(row, answer, now, jitter)
        done[row.state] += 1
    if answer.outcome == web_push.Outcome.GONE:
        # After the rows are settled, and only this address: the person may
        # have turned the browser on again meanwhile, with a new one.
        db.flush()
        db.execute(
            delete(PushSubscription).where(
                PushSubscription.id == subscription_id,
                PushSubscription.endpoint == to.endpoint,
            )
        )
    db.commit()
    return done


def _no_longer(
    row: NotificationDelivery,
    notice: Notification,
    account: Account,
    browser: PushSubscription,
    prefs: preference_service.Preferences,
    now: datetime,
) -> str | None:
    """Why this row should not go out after all, or None."""
    if (
        notice.account_id != browser.account_id  # the browser changed hands
        or account.suspended_at is not None
        or account.deleted_at is not None
    ):
        return "turned_off"
    if notice.read_at is not None:
        return "already_seen"
    if notice.notification_type in prefs.muted_types:
        return "muted"
    if row.tries >= MAX_TRIES:
        return "tries_spent"
    if now - row.send_at > NEWS_FOR or now - notice.created_at > OLDEST:
        return "too_late"
    return None


def _call(
    client: httpx2.Client,
    to: web_push.Subscription,
    message: bytes,
    signer: web_push.Signer,
    now: datetime,
    urgent: bool,
    topic: str,
) -> web_push.Answer:
    """One try. A line that failed is a service to try later; never raises for one."""
    try:
        return web_push.send(
            client,
            to,
            message,
            signer,
            Deadline(CALL_SECONDS),
            now,
            keep_for=NEWS_FOR,
            urgent=urgent,
            topic=topic,
        )
    except httpx2.TransportError as error:
        # The kind only: its text can hold the address.
        logger.warning("alerts.call_failed kind=%s", type(error).__name__)
        return web_push.Answer(web_push.Outcome.TRY_LATER, 0)
    except web_push.BadSubscription:
        return web_push.Answer(web_push.Outcome.GONE, 0)


def _settle(
    row: NotificationDelivery,
    answer: web_push.Answer,
    now: datetime,
    jitter: Callable[[], float],
) -> None:
    row.updated_at = now
    match answer.outcome:
        case web_push.Outcome.ACCEPTED:
            row.state, row.sent_at = "sent", now
        case web_push.Outcome.GONE:
            row.state, row.reason = "failed", "browser_gone"
        case web_push.Outcome.REFUSED:
            logger.error("alerts.refused status=%d", answer.status)
            row.state, row.reason = "failed", "refused"
        case web_push.Outcome.TRY_LATER if row.tries >= MAX_TRIES:
            row.state, row.reason = "failed", "tries_spent"
        case web_push.Outcome.TRY_LATER:
            row.send_at = now + _wait(row.tries, answer.retry_after, jitter())


def _wait(tries: int, asked: int | None, jitter: float) -> timedelta:
    """At least what the service asked for, never past LONGEST_WAIT."""
    ours = FIRST_WAIT * 2 ** (tries - 1) * (1 + jitter)
    theirs = min(asked or 0, int(LONGEST_WAIT.total_seconds()))
    return min(max(ours, timedelta(seconds=theirs)), LONGEST_WAIT)


def warn_if_failing(db: Session, now: datetime) -> bool:
    """Tell us when alerts stop arriving; nobody else would notice silence.

    A browser that is gone is ordinary, so it does not count. How many people
    it reaches is said too: one person's broken browsers are not an outage.
    """
    broken = and_(
        NotificationDelivery.state == "failed",
        NotificationDelivery.reason != "browser_gone",
    )
    sent, failed, people = db.execute(
        select(
            func.count().filter(NotificationDelivery.state == "sent"),
            func.count().filter(broken),
            func.count(Notification.account_id.distinct()).filter(broken),
        )
        .join(Notification, Notification.id == NotificationDelivery.notification_id)
        .where(
            NotificationDelivery.state.in_(("sent", "failed")),
            NotificationDelivery.updated_at > now - WARN_WINDOW,
        )
    ).one()
    db.rollback()
    if sent + failed < WARN_FROM or failed < WARN_SHARE * (sent + failed):
        return False
    logger.error("alerts.failing sent=%d failed=%d people=%d", sent, failed, people)
    return True


def _left(db: Session, now: datetime) -> tuple[int, int]:
    """How many alerts are due and unsent, and by how many seconds the oldest."""
    count, oldest = db.execute(
        select(func.count(), func.min(NotificationDelivery.send_at)).where(
            NotificationDelivery.channel == PUSH,
            NotificationDelivery.state == "waiting",
            NotificationDelivery.send_at <= now,
        )
    ).one()
    db.commit()
    return count, int((now - oldest).total_seconds()) if oldest is not None else 0


def run(
    db: Session,
    client: httpx2.Client,
    signer: web_push.Signer,
    clock: Callable[[], datetime],
    *,
    budget: Deadline | None = None,
    jitter: Callable[[], float] = random.random,
) -> SendingRun:
    # Each step on its own: what is planned already goes out though planning
    # fails, and we are warned whatever failed. One browser whose login is
    # over is never sent to, forgotten yet or not (`to_alert`).
    _safely(db, "forget", lambda: push_service.forget_expired(db, clock()))
    planned = _safely(db, "plan", lambda: plan(db, clock())) or 0
    done = (
        _safely(
            db,
            "send",
            lambda: send_due(db, client, signer, clock, budget=budget, jitter=jitter),
        )
        or Counter()
    )
    _safely(db, "warning", lambda: warn_if_failing(db, clock()))
    result = SendingRun(
        planned, done["sent"], done["waiting"], done["failed"], done["dropped"]
    )
    left, late = _safely(db, "left", lambda: _left(db, clock())) or (0, 0)
    if planned or left or done.total():
        # `left` and `late_s` say when one sender is no longer enough
        # (ARCHITECTURE_SCALE.md, S11).
        logger.info(
            "alerts.run planned=%d sent=%d waiting=%d failed=%d dropped=%d "
            "left=%d late_s=%d",
            result.planned, result.sent, result.waiting, result.failed, result.dropped,
            left, late,
        )  # fmt: skip
    return result
