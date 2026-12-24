"""Approving, on time, what a brand left unanswered (D-244).

D-025's rule is that silence approves: a proof, or a draft, the brand does
not answer inside the memo's window is approved at its deadline. Reading or
acting on one already settles it, but a deal nobody opened stayed as it was:
the creator was not told, and no payment was opened, so the brand had no
"pay" to-do for work it owed money for. This finds every one that is due and
settles it through the same functions a read uses, so there is one rule, one
lock order and one record, whichever comes first.

Each is settled in its own transaction. One that fails is logged by its id
and left for the next run, and the rest go on. If one kind cannot even be
looked for, the other still is, and the run then ends as failed.

The time is read as each is settled, never once for the run: the deal record
says when an approval was noticed, and a run replayed after a crash must not
write an entry beneath a checkpoint already sealed over it (D-060).
"""

import logging
import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased

from app.modules.deal_memo import draft_service, proof_service
from app.modules.deal_memo.draft_models import ContentDraft
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.proof_models import DeliverableProof

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], AbstractContextManager[Session]]
Clock = Callable[[], datetime]
# Ids read at a time. Every page is read each run, so work that is not due
# yet can never stand in front of work that is.
PAGE = 500


@dataclass(frozen=True)
class ClockRun:
    """What one run found approved by the clock once it had settled each, and what
    it could not settle. One a reader settled at the same moment counts too."""

    proofs: int
    drafts: int
    failed: int


@dataclass(frozen=True)
class _Settled:
    approved: int
    failed: int
    # What stopped the search itself; what it had found was still settled.
    stopped_by: Exception | None = None


def approve_overdue(session_factory: SessionFactory, clock: Clock) -> ClockRun:
    """Approve every proof and draft whose window has closed.

    Safe to run twice: an approved one is no longer waiting, so nobody is
    told twice and no payment is opened twice. Raises what stopped a search,
    once the other kind has been settled.
    """
    proofs = _approve_each(session_factory, DeliverableProof, _settle_proof, clock)
    drafts = _approve_each(session_factory, ContentDraft, _settle_draft, clock)
    run = ClockRun(
        proofs=proofs.approved,
        drafts=drafts.approved,
        failed=proofs.failed + drafts.failed,
    )
    logger.info(
        "review_clock.run proofs=%d drafts=%d failed=%d",
        run.proofs,
        run.drafts,
        run.failed,
    )
    stopped = proofs.stopped_by or drafts.stopped_by
    if stopped is not None:
        raise stopped
    return run


def _approve_each[S: (DeliverableProof, ContentDraft)](
    session_factory: SessionFactory,
    model: type[S],
    settle: Callable[[Session, uuid.UUID, datetime], bool],
    clock: Clock,
) -> _Settled:
    approved = failed = 0
    ids = _maybe_due(session_factory, model, clock())
    while True:
        try:
            submission_id = next(ids, None)
        except Exception as error:
            logger.error(
                "review_clock.search_failed kind=%s error_type=%s",
                model.__tablename__,
                type(error).__name__,
            )
            return _Settled(approved, failed, stopped_by=error)
        if submission_id is None:
            return _Settled(approved, failed)
        with session_factory() as db:
            try:
                approved += settle(db, submission_id, clock())
            except Exception as error:
                db.rollback()
                failed += 1
                # The type only: a database error's text can carry the row.
                logger.error(
                    "review_clock.failed kind=%s id=%s error_type=%s",
                    model.__tablename__,
                    submission_id,
                    type(error).__name__,
                )


def _maybe_due[S: (DeliverableProof, ContentDraft)](
    session_factory: SessionFactory, model: type[S], now: datetime
) -> Iterator[uuid.UUID]:
    """Ids of waiting submissions that could be due, a page at a time.

    Wider than the rule on purpose, never narrower. A resubmission may run on
    the clock an earlier one started (`review_clock_start`), so what is asked
    here is whether the memo's first submission is at least one window old;
    the deadline is always later than that. Whether each is really due is
    decided by the settling functions, in one place.
    """
    earlier = aliased(model)
    first_sent = (
        select(func.min(earlier.created_at))
        .where(earlier.deal_memo_id == DealMemo.id)
        .correlate(DealMemo)
        .scalar_subquery()
    )
    window = func.make_interval(0, 0, 0, DealMemo.approval_window_days)
    last: uuid.UUID | None = None
    while True:
        page = (
            select(model.id)
            .join(DealMemo, DealMemo.id == model.deal_memo_id)
            .where(
                model.status == "submitted",
                first_sent + window <= now,
                # A deal cancelled before the deadline never reaches it (D-146).
                or_(
                    DealMemo.status == "accepted",
                    DealMemo.cancelled_at >= first_sent + window,
                ),
            )
            .order_by(model.id)
            .limit(PAGE)
        )
        if last is not None:
            page = page.where(model.id > last)
        with session_factory() as db:
            ids = list(db.scalars(page))
        yield from ids
        if len(ids) < PAGE:
            return
        last = ids[-1]


def _settle_proof(db: Session, proof_id: uuid.UUID, now: datetime) -> bool:
    proof = db.get(DeliverableProof, proof_id)
    if proof is None:
        return False
    memo = db.get_one(DealMemo, proof.deal_memo_id)
    return proof_service.settle_if_overdue(db, memo, proof, now).auto_approved


def _settle_draft(db: Session, draft_id: uuid.UUID, now: datetime) -> bool:
    draft = db.get(ContentDraft, draft_id)
    if draft is None:
        return False
    memo = db.get_one(DealMemo, draft.deal_memo_id)
    return draft_service.settle_if_overdue(db, memo, draft, now).auto_approved
