"""Dispute rules (D-028). We record; we do not judge.

Nothing in this file decides who is right, and that is the design rather than
a gap in it. We hold no money and have no standing, so a finding from us
would be a promise we cannot keep and a liability we cannot carry. What we
can do is keep an honest, dated account that either side can take away and
use wherever it actually counts.

`unresolved` is derived, not stored: nobody does it, it is what thirty days
of nothing looks like. Storing it would need a scheduled job, and a row could
then say `open` long after both parties had walked away.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import india_date
from app.core.export import (
    MAX_ROWS_PER_SECTION,
    ExportedSection,
    allow,
    build_section,
)
from app.modules.deal_memo import record_service as record
from app.modules.deal_memo.models import DealMemo
from app.modules.disputes.event_models import DisputeEvent
from app.modules.disputes.exceptions import (
    DisputeAlreadyClosed,
    DisputeAlreadyOpen,
    DisputeNotFound,
    NotADisputeParty,
    NotYoursToClose,
    OnlyTheCreatorSaysPaid,
    UnknownDisputeOutcome,
)
from app.modules.disputes.models import (
    DISPUTE_OUTCOMES,
    DISPUTE_PARTIES,
    RESPONSE_WINDOW_DAYS,
    UNRESOLVED_AFTER_DAYS,
    Dispute,
)

# Tables this module answers for in a data export. D-028 promises that
# either party can export the timeline, so this is part of the decision
# rather than an addition to it.
EXPORTED_TABLES = frozenset({"dispute", "dispute_event"})

DISPUTE_EXPORT_FIELDS = allow(
    "id",
    "payment_status_id",
    "opened_by",
    "reason",
    "response_due_on",
    "outcome",
    "closed_at",
    "created_at",
    "updated_at",
)

EVENT_EXPORT_FIELDS = allow(
    "id",
    "dispute_id",
    "actor_role",
    "kind",
    "note",
    "evidence_url",
    "created_at",
    "updated_at",
)

PAID = "resolved_paid"
# What the reopened dispute says, on the timeline and in the sealed record.
REOPENED_NOTE = (
    "The creator took back their confirmation that the money arrived, so this "
    "dispute is no longer closed."
)

OPEN = "open"
UNRESOLVED = "unresolved"

DISPUTE_STATES: tuple[str, ...] = (OPEN, UNRESOLVED, *DISPUTE_OUTCOMES)


def response_deadline_for(opened_on: date) -> date:
    """When the other side's window to put their account on the record ends."""
    return opened_on + timedelta(days=RESPONSE_WINDOW_DAYS)


def unresolved_on(dispute: Dispute) -> date:
    """The day silence stops being a wait and is recorded as silence."""
    return india_date(dispute.created_at) + timedelta(days=UNRESOLVED_AFTER_DAYS)


def derive_state(dispute: Dispute, today: date) -> str:
    """What this dispute is, as of today.

    `unresolved` is a fact about the dispute, never a verdict about either
    person. It says thirty days passed and nothing was agreed, which is all
    anybody here knows.
    """
    if dispute.outcome is not None:
        return dispute.outcome
    if today >= unresolved_on(dispute):
        return UNRESOLVED
    return OPEN


def is_open(dispute: Dispute, today: date) -> bool:
    """Still live: raised, not settled, not yet timed out.

    Raised by the creator, this is what holds a payment at `late` instead of
    letting it harden into `unpaid` (D-027, D-263): a payment the creator is
    actively arguing about is not the same as one nobody will discuss.
    """
    return derive_state(dispute, today) == OPEN


def check_party(role: str) -> str:
    if role not in DISPUTE_PARTIES:
        raise NotADisputeParty()
    return role


def check_outcome(outcome: str) -> str:
    if outcome not in DISPUTE_OUTCOMES:
        raise UnknownDisputeOutcome(f"Use one of: {', '.join(DISPUTE_OUTCOMES)}.")
    return outcome


def current_first(disputes: list[Dispute], today: date) -> list[Dispute]:
    """A payment's disputes, at most one from each side, the one being argued
    about now first: open before ended, and the newer before the older."""
    return sorted(
        disputes,
        key=lambda d: (is_open(d, today), d.created_at, d.opened_by),
        reverse=True,
    )


def all_for_payment(db: Session, payment_id: uuid.UUID, today: date) -> list[Dispute]:
    found = db.scalars(select(Dispute).where(Dispute.payment_status_id == payment_id))
    return current_first(list(found), today)


@dataclass(frozen=True)
class OpenDisputes:
    """The payments somebody is arguing about, and those the creator is."""

    payments: frozenset[uuid.UUID] = frozenset()
    # Only these hold an unsent payment short of `unpaid` (D-263): a brand that
    # has not paid would otherwise hold its own record by raising one.
    by_creator: frozenset[uuid.UUID] = frozenset()


def open_on(db: Session, payment_ids: set[uuid.UUID], today: date) -> OpenDisputes:
    """Which of these payments have a live dispute, in one query.

    Used by the payment record and the brand's reliability record, so that
    neither hardens a payment the creator is disputing into non-payment.
    """
    if not payment_ids:
        return OpenDisputes()
    live = [
        dispute
        for dispute in db.scalars(
            select(Dispute).where(
                Dispute.payment_status_id.in_(payment_ids), Dispute.outcome.is_(None)
            )
        )
        if is_open(dispute, today)
    ]
    return OpenDisputes(
        payments=frozenset(d.payment_status_id for d in live),
        by_creator=frozenset(
            d.payment_status_id for d in live if d.opened_by == "creator"
        ),
    )


def _add_event(
    db: Session,
    dispute: Dispute,
    *,
    actor_role: str,
    kind: str,
    now: datetime,
    note: str | None = None,
    evidence_url: str | None = None,
) -> DisputeEvent:
    event = DisputeEvent(
        dispute_id=dispute.id,
        actor_role=actor_role,
        kind=kind,
        note=note,
        evidence_url=evidence_url,
        created_at=now,
        updated_at=now,
    )
    db.add(event)
    return event


def open_for_payment(
    db: Session,
    payment_id: uuid.UUID,
    *,
    opened_by: str,
    reason: str,
    now: datetime,
) -> Dispute:
    """Raise a dispute about a payment. Either side may, once, and not while the
    other side's is open: until then both accounts belong on that one. So nobody
    can use up the other's right to raise one by raising theirs first (D-263).

    The reason is written onto the timeline as its first entry, so the
    record reads as one story from the beginning rather than starting
    halfway through.
    """
    from app.modules.payment_status.models import PaymentStatus

    check_party(opened_by)
    # The payment first, so that two sides raising one at once take turns: the
    # key below stops one side's second, not the other side's first.
    db.scalars(
        select(PaymentStatus.id).where(PaymentStatus.id == payment_id).with_for_update()
    ).one()
    opened_on = india_date(now)
    for earlier in all_for_payment(db, payment_id, opened_on):
        if earlier.opened_by == opened_by:
            db.rollback()
            raise DisputeAlreadyOpen(
                "You have raised yours on this payment already: each side has one."
            )
        if is_open(earlier, opened_on):
            db.rollback()
            raise DisputeAlreadyOpen(
                "The other side's dispute is open. Add your account to it; you can "
                "raise your own once it has ended."
            )
    dispute = Dispute(
        payment_status_id=payment_id,
        opened_by=opened_by,
        reason=reason,
        response_due_on=response_deadline_for(opened_on),
        created_at=now,
        updated_at=now,
    )
    db.add(dispute)
    try:
        # The lock above makes two taps take turns. If one ever got past it,
        # the unique key would stop it, and this keeps its error from reaching
        # the caller as a 500, which is exactly what makes a client retry.
        db.flush()
    except IntegrityError as error:
        db.rollback()
        raise DisputeAlreadyOpen() from error
    _add_event(db, dispute, actor_role=opened_by, kind="opened", note=reason, now=now)
    record.append_for_payment(
        db,
        payment_id,
        kind="dispute_opened",
        actor_role=opened_by,
        now=now,
        facts={
            "dispute_id": str(dispute.id),
            "reason_sha256": record.fingerprint(reason),
        },
    )
    _tell_other_side(db, dispute, opened_by, "dispute_opened", now)
    return dispute


def _tell_other_side(
    db: Session, dispute: Dispute, actor_role: str, notice: str, now: datetime
) -> None:
    """The side that did not act hears of it (D-263)."""
    from app.modules.deal_memo import service as deal_memos
    from app.modules.payment_status.models import PaymentStatus

    payment = db.get_one(PaymentStatus, dispute.payment_status_id)
    memo = db.get_one(DealMemo, payment.deal_memo_id)
    other = "creator" if actor_role == "brand" else "brand"
    deal_memos.notify_party(db, memo, to=other, notification_type=notice, now=now)


def _already_told_today(
    db: Session, dispute: Dispute, actor_role: str, now: datetime
) -> bool:
    """Whether the newest entry is this side's too, from the same day.

    Many entries in a row are one notice a day, or a dispute would be a way
    to ring someone's phone fifty times (trust-and-safety.md, harassment by
    volume). An answer from the other side starts it again.
    """
    newest = db.scalars(
        select(DisputeEvent)
        .where(DisputeEvent.dispute_id == dispute.id)
        .order_by(DisputeEvent.created_at.desc(), DisputeEvent.id.desc())
        .limit(1)
    ).one()
    return newest.actor_role == actor_role and india_date(
        newest.created_at
    ) == india_date(now)


def _lock_and_reread(db: Session, dispute: Dispute) -> None:
    """Lock the dispute's row and read it again, before any check on it.

    Two requests can both read a dispute as open before either writes: two
    closes with different outcomes, or an entry racing a close. Without the
    lock both pass the "already closed?" check, so a dispute is closed twice
    with the last outcome silently winning, or a finished record grows a new
    entry. The lock makes the second request wait for the first to commit;
    `populate_existing` makes it see what the first wrote. The row must be
    fetched, not only selected: the object is refreshed as rows are loaded.
    """
    db.scalars(
        select(Dispute)
        .where(Dispute.id == dispute.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()


def add_entry(
    db: Session,
    dispute: Dispute,
    *,
    actor_role: str,
    now: datetime,
    note: str | None = None,
    evidence_url: str | None = None,
    kind: str = "evidence",
) -> DisputeEvent:
    """Put something on the record.

    Allowed after the response window has passed, and after the dispute has
    timed out: a late account is still an account, and refusing it would
    make the record less true rather than more orderly. It is not allowed
    once the dispute is closed, because that record is finished.
    """
    check_party(actor_role)
    _lock_and_reread(db, dispute)
    if dispute.outcome is not None:
        db.rollback()
        raise DisputeAlreadyClosed()

    event = _put_on_record(
        db,
        dispute,
        actor_role=actor_role,
        kind=kind,
        note=note,
        evidence_url=evidence_url,
        now=now,
    )
    db.commit()
    db.refresh(event)
    return event


def _put_on_record(
    db: Session,
    dispute: Dispute,
    *,
    actor_role: str,
    kind: str,
    note: str | None,
    evidence_url: str | None,
    now: datetime,
    reopened: bool = False,
) -> DisputeEvent:
    """One entry on a locked dispute, sealed in the deal's record, and the
    other side told: of a reopening always, as of a new dispute."""
    told = _already_told_today(db, dispute, actor_role, now)
    event = _add_event(
        db,
        dispute,
        actor_role=actor_role,
        kind=kind,
        note=note,
        evidence_url=evidence_url,
        now=now,
    )
    dispute.updated_at = now
    record.append_for_payment(
        db,
        dispute.payment_status_id,
        kind="dispute_entry_added",
        actor_role=actor_role,
        now=now,
        facts={
            "dispute_id": str(dispute.id),
            "entry_kind": kind,
            "note_sha256": record.fingerprint(note) if note else None,
            "evidence_url_sha256": (
                record.fingerprint(evidence_url) if evidence_url else None
            ),
            **({"reopened": True} if reopened else {}),
        },
    )
    if reopened:
        _tell_other_side(db, dispute, actor_role, "dispute_opened", now)
    elif not told:
        _tell_other_side(db, dispute, actor_role, "dispute_entry_added", now)
    return event


def close(
    db: Session,
    dispute: Dispute,
    *,
    outcome: str,
    actor_role: str,
    now: datetime,
    note: str | None = None,
) -> Dispute:
    """Record how it ended. Only the side that raised it may (D-263).

    Including long after it timed out, because most of these end with a phone
    call and the record should be allowed to catch up with what really
    happened (D-028). If the other side could, a complaint would end when the
    one complained of said so. That the money arrived is the creator's word
    alone, as on the payment itself (D-027).
    """
    check_party(actor_role)
    check_outcome(outcome)
    _lock_and_reread(db, dispute)
    if dispute.outcome is not None:
        db.rollback()
        raise DisputeAlreadyClosed()
    if actor_role != dispute.opened_by:
        db.rollback()
        raise NotYoursToClose(
            "Add your account to the dispute instead: the other side sees it, "
            "and can close it."
        )
    if outcome == PAID and actor_role != "creator":
        db.rollback()
        raise OnlyTheCreatorSaysPaid(
            "Mark the payment as sent, and the creator confirms it. To end your own "
            "dispute, withdraw it or say you settled it between you."
        )
    _end(db, dispute, outcome=outcome, actor_role=actor_role, now=now, note=note)
    db.commit()
    db.refresh(dispute)
    return dispute


def money_arrived(db: Session, payment_id: uuid.UUID, now: datetime) -> None:
    """The creator confirmed the payment, so a dispute they raised about it is
    over. One the brand raised is about something else, and stays. The caller
    commits, with the confirmation.
    """
    dispute = creators_own(db, payment_id)
    if dispute is not None and dispute.outcome is None:
        _end(db, dispute, outcome=PAID, actor_role="creator", now=now, note=None)


def ended_by_confirming(db: Session, payment_id: uuid.UUID) -> Dispute | None:
    """The creator's dispute that ended with the money arriving, locked; else None.

    Apart from `open_again` so that whoever takes a confirmation back locks the
    dispute before the deal's record, in the order every other path does.
    """
    dispute = creators_own(db, payment_id)
    return dispute if dispute is not None and dispute.outcome == PAID else None


def open_again(db: Session, dispute: Dispute, now: datetime) -> None:
    """The creator took their confirmation back, so the dispute it ended is no
    longer closed, or they could never raise it, each side having one for a
    payment. Its thirty days are not started again: they count from when it was
    raised. The caller commits.
    """
    dispute.outcome = dispute.closed_at = None
    _put_on_record(
        db,
        dispute,
        actor_role="creator",
        kind="evidence",
        note=REOPENED_NOTE,
        evidence_url=None,
        now=now,
        reopened=True,
    )


def creators_own(db: Session, payment_id: uuid.UUID) -> Dispute | None:
    """The dispute the creator raised about this payment, locked and read again."""
    dispute = db.scalars(
        select(Dispute).where(
            Dispute.payment_status_id == payment_id, Dispute.opened_by == "creator"
        )
    ).one_or_none()
    if dispute is None:
        return None
    _lock_and_reread(db, dispute)
    return dispute


def _end(
    db: Session,
    dispute: Dispute,
    *,
    outcome: str,
    actor_role: str,
    now: datetime,
    note: str | None,
) -> None:
    """Close a locked, open dispute, seal it, and tell the other side."""
    dispute.outcome = outcome
    dispute.closed_at = now
    dispute.updated_at = now
    record.append_for_payment(
        db,
        dispute.payment_status_id,
        kind="dispute_closed",
        actor_role=actor_role,
        now=now,
        facts={
            "dispute_id": str(dispute.id),
            "outcome": outcome,
            "note_sha256": record.fingerprint(note) if note else None,
        },
    )
    _add_event(
        db,
        dispute,
        actor_role=actor_role,
        kind="closed",
        note=note or outcome.replace("_", " "),
        now=now,
    )
    _tell_other_side(db, dispute, actor_role, "dispute_closed", now)


def timelines(
    db: Session, disputes: list[Dispute]
) -> dict[uuid.UUID, list[DisputeEvent]]:
    """Every entry of each, oldest first, in one query. The order is the point."""
    entries: dict[uuid.UUID, list[DisputeEvent]] = {one.id: [] for one in disputes}
    for event in db.scalars(
        select(DisputeEvent)
        .where(DisputeEvent.dispute_id.in_(entries))
        .order_by(DisputeEvent.created_at, DisputeEvent.id)
    ):
        entries[event.dispute_id].append(event)
    return entries


def for_payment_or_404(db: Session, payment_id: uuid.UUID, today: date) -> list[Dispute]:
    """The payment's disputes, the current one first; at least one."""
    found = all_for_payment(db, payment_id, today)
    if not found:
        raise DisputeNotFound()
    return found


def to_add_to(
    db: Session, payment_id: uuid.UUID, dispute_id: uuid.UUID | None, today: date
) -> Dispute:
    """The one an entry is for: the one named, or else the current one, or the
    other while that one is closed and the other is not."""
    found = for_payment_or_404(db, payment_id, today)
    if dispute_id is None:
        return next((one for one in found if one.outcome is None), found[0])
    for dispute in found:
        if dispute.id == dispute_id:
            return dispute
    raise DisputeNotFound()


def to_close(db: Session, payment_id: uuid.UUID, role: str, today: date) -> Dispute:
    """This side's own, whatever the other side has raised since; or else the
    current one, which `close` refuses to someone who did not raise it."""
    found = for_payment_or_404(db, payment_id, today)
    return next((dispute for dispute in found if dispute.opened_by == role), found[0])


def export_for_account(db: Session, account_id: uuid.UUID) -> list[ExportedSection]:
    """Disputes on this account's deals, and every entry on their timelines.

    D-028 promises either party can export the timeline. This is that
    promise: both sides get the same dated account, including the words the
    other one wrote, because a one-sided record would be no use to anybody
    trying to show what happened.
    """
    from app.modules.deal_memo import service as deal_memos
    from app.modules.payment_status.models import PaymentStatus

    memos = deal_memos.memos_for_account(db, account_id, limit=MAX_ROWS_PER_SECTION + 1)
    memo_ids = {memo.id for memo in memos}

    disputes: list[Dispute] = []
    events: list[DisputeEvent] = []
    if memo_ids:
        payment_ids = set(
            db.scalars(
                select(PaymentStatus.id).where(PaymentStatus.deal_memo_id.in_(memo_ids))
            ).all()
        )
        if payment_ids:
            disputes = list(
                db.scalars(
                    select(Dispute)
                    .where(Dispute.payment_status_id.in_(payment_ids))
                    .order_by(Dispute.created_at, Dispute.id)
                    .limit(MAX_ROWS_PER_SECTION + 1)
                ).all()
            )
        if disputes:
            events = list(
                db.scalars(
                    select(DisputeEvent)
                    .where(DisputeEvent.dispute_id.in_({d.id for d in disputes}))
                    .order_by(DisputeEvent.created_at, DisputeEvent.id)
                    .limit(MAX_ROWS_PER_SECTION + 1)
                ).all()
            )

    return [
        build_section(
            "disputes",
            table="dispute",
            purpose=(
                "Disagreements raised about a payment on one of your deals, "
                "and how each ended. We record these; we never decide who was "
                "right."
            ),
            objects=disputes,
            fields=DISPUTE_EXPORT_FIELDS,
        ),
        build_section(
            "dispute_timeline",
            table="dispute_event",
            purpose=(
                "What each side put on the record and when, in order. Yours "
                "to take anywhere you need it."
            ),
            objects=events,
            fields=EVENT_EXPORT_FIELDS,
        ),
    ]
