"""A creator's delivery record: did they deliver, on time, as they said?

The mirror of a brand's payment record (D-034), built to the same three
rules, for the same reasons (D-038):

1. **Silence must not launder a bad record.** A creator who accepts a deal
   and then simply never delivers is the least likely person to report it,
   and a brand that was let down usually just leaves. So once the date the
   work was due by is 14 days past with nothing delivered, the deal counts
   as not delivered whether or not anybody complained: the calendar reports
   it. On a deal with a draft review that date is the agreed one moved by
   the brand's time on drafts shown in time, and the 14 days grow by the
   brand's time on late ones, since proof waits for the brand's answer
   (`draft_rules`, item 27). Once D-272 is switched on, the 14 days also never
   end sooner than 14 after the brand's last request, and only approved work
   takes the deal off again (`time_to_deliver`).
2. **"New" must not be a hiding place.** `currently_overdue` is reported
   always, below the three-deal floor as well as above it.
3. **Nothing is smoothed.** The counts travel with the figures, and below
   three completed deals the figures are withheld rather than dressed up.

Only what the creator did is counted. A cancellation by the brand (unless, once
D-272 is switched on, the creator had already left the deal undelivered), one
recorded as `withdrawn_early` (D-026, D-255), and the brand asking for
changes are not the creator's failures and are left out. Barter is never scored (D-026): its outcomes are shown as their own
counts, so a free-product trial that fell through is not weighed like a
broken paid deal, and a creator cannot hide behind barter either.

Every date is read on Tamil Nadu's calendar (D-030 point 1).

**Where the deals came from** is shown as two counts (D-189, Adhi's
decision of 18 November 2026): completed deals from campaigns, and from
direct offers. A direct offer's brand is made at its link, by whoever holds
the number the creator typed, so a creator holding a second number could
build a record of deals with brands that are themselves. The counts do not
stop that; they make a record resting on direct offers alone read as
exactly that, beside `distinct_brands`.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import india_date
from app.core.config import settings
from app.modules.auth.models.creator import Creator
from app.modules.campaigns.models import DIRECT_CAMPAIGN_TYPE, Application, Campaign
from app.modules.deal_memo.draft_models import ContentDraft
from app.modules.deal_memo.draft_rules import (
    agreed_at,
    delivery_due_on,
    due_and_late_days,
)
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.proof_models import DeliverableProof
from app.modules.deal_memo.proof_rules import (
    answer_deadline,
    first_sent_at,
)
from app.modules.deal_memo.time_to_deliver import (
    NOT_DELIVERED_AFTER_DUE_DAYS,
    time_to_deliver,
)
from app.modules.safety.blocks import not_blocked

# Below this, the figures are withheld (the same floor as D-027).
MIN_DEALS_FOR_HISTORY = 3

NO_HISTORY_YET = "new_creator_no_history_yet"
HAS_HISTORY = "has_delivery_history"


class Outcome(StrEnum):
    """Where one accepted deal stands, from the creator's side."""

    DELIVERED = "delivered"
    NOT_DELIVERED = "not_delivered"
    # Past the agreed date with nothing delivered, but inside the 14 days.
    OVERDUE = "overdue"
    IN_PROGRESS = "in_progress"
    # Not the creator's doing: withdrawn before work, or cancelled by the brand
    # before the creator had left it undelivered (D-272).
    NOT_COUNTED = "not_counted"


@dataclass(frozen=True)
class DeliveryRecord:
    """What we can honestly say about how a creator delivers."""

    creator_id: uuid.UUID
    status: str
    # Scored deals (not barter) that reached an outcome. The denominator.
    deals_completed: int
    deals_delivered: int
    # Walked away after starting, or silent 14 days past the agreed date.
    deals_not_delivered: int
    # Owed right now and past its date. Always reported.
    currently_overdue: int
    # Withheld below the floor: None means "not enough to say", never zero.
    delivered_on_time_share: float | None
    # Of delivered deals that required an ad disclosure, the share where the
    # creator confirmed it was on the post. Their statement, not our judgement
    # of compliance (D-024). None below the floor, or if none required one.
    disclosure_confirmed_share: float | None
    # Barter, shown and never scored (D-026).
    barter_deals_delivered: int
    barter_deals_not_delivered: int
    # How many different brands the completed deals were with (item 61).
    # Twelve deals with one brand say less than twelve across nine, and two
    # accounts run by one person can only ever make it one.
    distinct_brands: int
    # The completed deals, by where they came from (D-189): the two add up
    # to `deals_completed`.
    deals_completed_from_campaigns: int
    deals_completed_from_direct_offers: int


def is_approved(
    memo: DealMemo,
    proof: DeliverableProof,
    history: list[DeliverableProof],
    now: datetime,
) -> bool:
    """Approved, including by the clock (D-025).

    Auto-approval is written when somebody next reads the proof, or by the
    hourly job (D-244), whichever is first, so a submission whose window has passed is approved here even if the row
    still says `submitted`. Otherwise the record would depend on whether
    anyone happened to look.
    """
    if proof.status == "approved":
        return True
    if proof.status != "submitted":
        return False
    deadline = answer_deadline(memo, proof, history)
    # never on a deal that had ended before the window closed (D-146)
    return deadline is not None and now >= deadline and agreed_at(memo, deadline)


def classify(
    memo: DealMemo,
    proofs: list[DeliverableProof],
    now: datetime,
    drafts: Sequence[ContentDraft] = (),
    *,
    cancelling_hides_nothing: bool = False,
) -> Outcome:
    """Where this accepted deal stands for the creator, as of `now`.

    `cancelling_hides_nothing`: a deal already left undelivered when it was
    cancelled stays so, whoever cancelled it; and the 14 days never end sooner
    than 14 after the brand last asked for a change; once they have, only
    approved work takes it off (D-272).

    On a deal with a draft review, the due date moves by every calendar day
    the brand held a draft shown in time, its answer day included
    (`draft_rules.delivery_due_on`, item 27).
    """
    if memo.status == "cancelled":
        if memo.cancellation_kind == "cancelled_by_creator":
            return Outcome.NOT_DELIVERED
        if (
            cancelling_hides_nothing
            and memo.cancelled_at is not None
            and left_undelivered(memo, proofs, drafts, memo.cancelled_at)
        ):
            return Outcome.NOT_DELIVERED
        return Outcome.NOT_COUNTED
    return _standing(memo, proofs, drafts, now, wait_for_fix=cancelling_hides_nothing)


def left_undelivered(
    memo: DealMemo,
    proofs: list[DeliverableProof],
    drafts: Sequence[ContentDraft],
    at: datetime,
) -> bool:
    """Whether, at that moment, the creator had let the deal go undelivered."""
    standing = _standing(memo, proofs, drafts, at, wait_for_fix=True)
    return standing is Outcome.NOT_DELIVERED


def _standing(
    memo: DealMemo,
    proofs: list[DeliverableProof],
    drafts: Sequence[ContentDraft],
    now: datetime,
    *,
    wait_for_fix: bool,
) -> Outcome:
    """Where the work stands, whatever became of the deal since."""
    if any(is_approved(memo, proof, proofs, now) for proof in proofs):
        return Outcome.DELIVERED
    today = india_date(now)
    time = time_to_deliver(memo, proofs, drafts, now) if wait_for_fix else None
    if time is not None and time.had_run_out:
        # Late work does not undo it, nor does a brand kind enough to answer:
        # only approved work does (D-272).
        return Outcome.NOT_DELIVERED
    if any(proof.status == "submitted" for proof in proofs):
        # Waiting on the brand's review, not on the creator.
        return Outcome.IN_PROGRESS

    due_on, held_late = due_and_late_days(memo, drafts, now)
    if due_on is None or today <= due_on:
        return Outcome.IN_PROGRESS
    # The brand's days on a late draft wait for proof too: they extend the
    # limit, never the date (Adhi's choice, the sixth review of item 27).
    limit = NOT_DELIVERED_AFTER_DUE_DAYS + held_late
    ends_on = due_on + timedelta(days=limit) if time is None else time.ends_on
    if today >= ends_on:
        return Outcome.NOT_DELIVERED
    return Outcome.OVERDUE


def _on_time(
    memo: DealMemo,
    proofs: list[DeliverableProof],
    drafts: Sequence[ContentDraft] = (),
) -> bool:
    """Delivered by the agreed date, judged by when the creator first submitted.

    The brand's review time is the brand's, not the creator's: its proof
    review and, on a deal with a draft review, every day it held a draft
    shown in time (`draft_rules.delivery_due_on`). A deal with no agreed
    date cannot have been late. Only called for delivered deals, which always
    have an approved submission.
    """
    first_submitted = first_sent_at(proofs)
    if first_submitted is None:  # pragma: no cover - an approved one is always sent
        raise RuntimeError(f"deal {memo.id} was delivered with nothing sent")
    due_on = delivery_due_on(memo, drafts, first_submitted)
    if due_on is None:
        return True
    return india_date(first_submitted) <= due_on


def _disclosure_confirmed(
    memo: DealMemo, proofs: list[DeliverableProof], now: datetime
) -> bool:
    approved = [proof for proof in proofs if is_approved(memo, proof, proofs, now)]
    return all(proof.disclosure_confirmed for proof in approved)


def build_record(
    deals: list[tuple[DealMemo, str]],
    proofs_by_memo: dict[uuid.UUID, list[DeliverableProof]],
    creator_id: uuid.UUID,
    now: datetime,
    brand_of: dict[uuid.UUID, uuid.UUID],
    drafts_by_memo: dict[uuid.UUID, list[ContentDraft]] | None = None,
    *,
    cancelling_hides_nothing: bool = False,
) -> DeliveryRecord:
    """Work the record out from rows. Pure, so it is easy to trust.

    `deals` holds each accepted memo with its campaign type; `brand_of`
    maps each memo to the brand it was with.
    """
    delivered: list[DealMemo] = []
    not_delivered = 0
    overdue_now = 0
    barter_delivered = 0
    barter_not_delivered = 0
    completed_with: set[uuid.UUID | None] = set()
    completed_from_direct_offers = 0
    drafts_of = drafts_by_memo or {}
    for memo, campaign_type in deals:
        proofs = proofs_by_memo.get(memo.id, [])
        outcome = classify(
            memo,
            proofs,
            now,
            drafts_of.get(memo.id, ()),
            cancelling_hides_nothing=cancelling_hides_nothing,
        )
        if campaign_type == "barter":
            if outcome is Outcome.DELIVERED:
                barter_delivered += 1
            elif outcome is Outcome.NOT_DELIVERED:
                barter_not_delivered += 1
            continue
        if outcome in (Outcome.DELIVERED, Outcome.NOT_DELIVERED):
            completed_with.add(brand_of.get(memo.id))
            if campaign_type == DIRECT_CAMPAIGN_TYPE:
                completed_from_direct_offers += 1
        if outcome is Outcome.DELIVERED:
            delivered.append(memo)
        elif outcome is Outcome.NOT_DELIVERED:
            not_delivered += 1
            # A silent no-show still owes the work; a cancelled deal does not.
            if memo.status != "cancelled":
                overdue_now += 1
        elif outcome is Outcome.OVERDUE:
            overdue_now += 1

    completed = len(delivered) + not_delivered
    enough = completed >= MIN_DEALS_FOR_HISTORY
    on_time_share: float | None = None
    disclosure_share: float | None = None
    if enough:
        # Over every completed deal, not just the delivered ones: a creator
        # who delivered none of three reads 0.0, not "no figure".
        on_time_share = (
            sum(
                1
                for memo in delivered
                if _on_time(
                    memo, proofs_by_memo.get(memo.id, []), drafts_of.get(memo.id, ())
                )
            )
            / completed
        )
        required = [memo for memo in delivered if memo.disclosure_required]
        if required:
            disclosure_share = sum(
                1
                for memo in required
                if _disclosure_confirmed(memo, proofs_by_memo.get(memo.id, []), now)
            ) / len(required)

    return DeliveryRecord(
        creator_id=creator_id,
        status=HAS_HISTORY if enough else NO_HISTORY_YET,
        deals_completed=completed,
        deals_delivered=len(delivered),
        deals_not_delivered=not_delivered,
        currently_overdue=overdue_now,
        delivered_on_time_share=on_time_share,
        disclosure_confirmed_share=disclosure_share,
        barter_deals_delivered=barter_delivered,
        barter_deals_not_delivered=barter_not_delivered,
        distinct_brands=len(completed_with - {None}),
        deals_completed_from_campaigns=completed - completed_from_direct_offers,
        deals_completed_from_direct_offers=completed_from_direct_offers,
    )


def creator_exists(
    db: Session, creator_id: uuid.UUID, viewer_account_id: uuid.UUID
) -> bool:
    """Whether the creator exists for this reader: not across a block, either
    way, so a blocked brand reads every record of theirs as of nobody (D-175)."""
    return (
        db.scalar(
            select(Creator.id).where(
                Creator.id == creator_id,
                not_blocked(viewer_account_id, Creator.account_id),
            )
        )
        is not None
    )


def creator_id_for_account(db: Session, account_id: uuid.UUID) -> uuid.UUID | None:
    return db.scalar(select(Creator.id).where(Creator.account_id == account_id))


def for_creator(db: Session, creator_id: uuid.UUID, now: datetime) -> DeliveryRecord:
    """This creator's delivery record as of `now`, in two queries."""
    return for_creators(db, [creator_id], now)[creator_id]


def for_creators(
    db: Session, creator_ids: list[uuid.UUID], now: datetime
) -> dict[uuid.UUID, DeliveryRecord]:
    """Each creator's delivery record as of `now`, in two queries however many.

    For a page of creators (a saved list, D-129): never a query per creator.
    A third reads drafts, only when a deal has a draft review (item 27).
    """
    rows = (
        list(
            db.execute(
                select(
                    DealMemo,
                    Campaign.campaign_type,
                    Campaign.brand_id,
                    Application.creator_id,
                )
                .join(Application, Application.id == DealMemo.application_id)
                .join(Campaign, Campaign.id == Application.campaign_id)
                .where(
                    Application.creator_id.in_(creator_ids),
                    # Only deals the creator agreed to: a memo they declined, or
                    # one withdrawn before they answered, promised nothing.
                    DealMemo.accepted_at.is_not(None),
                )
                .order_by(DealMemo.accepted_at, DealMemo.id)
            ).all()
        )
        if creator_ids
        else []
    )
    deals_of: dict[uuid.UUID, list[tuple[DealMemo, str]]] = defaultdict(list)
    for memo, campaign_type, _, creator_id in rows:
        deals_of[creator_id].append((memo, campaign_type))
    brand_of = {memo.id: brand_id for memo, _, brand_id, _ in rows}
    proofs_by_memo: dict[uuid.UUID, list[DeliverableProof]] = defaultdict(list)
    if rows:
        for proof in db.scalars(
            select(DeliverableProof)
            .where(DeliverableProof.deal_memo_id.in_([memo.id for memo, *_ in rows]))
            .order_by(DeliverableProof.created_at, DeliverableProof.id)
        ):
            proofs_by_memo[proof.deal_memo_id].append(proof)
    drafts_by_memo: dict[uuid.UUID, list[ContentDraft]] = defaultdict(list)
    reviewed = [memo.id for memo, *_ in rows if memo.draft_review]
    if reviewed:
        for draft in db.scalars(
            select(ContentDraft).where(ContentDraft.deal_memo_id.in_(reviewed))
        ):
            drafts_by_memo[draft.deal_memo_id].append(draft)
    return {
        creator_id: build_record(
            deals_of.get(creator_id, []),
            proofs_by_memo,
            creator_id,
            now,
            brand_of,
            drafts_by_memo,
            cancelling_hides_nothing=settings.brand_cancellations_counted,
        )
        for creator_id in creator_ids
    }
