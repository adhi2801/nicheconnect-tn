"""When a brand can see a proof, and so when silence can approve it (D-252).

The review clock (`review_clock`) counts from when a submission was sent. A
proof can be files alone, and only a cleaned file can be opened. So the two
whole days a brand always has are counted from when there was something to
open, and silence never approves a proof with nothing to open.

Pure: a proof with its files, a memo and its history in, dates out.
"""

from collections.abc import Sequence
from datetime import date, datetime, time, timedelta

from app.core.clock import IST, india_date
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.proof_models import DeliverableProof
from app.modules.deal_memo.review_clock import (
    MIN_ANSWER_DAYS,
    agreed_last_day,
    approval_last_day,
)

# Whole days a creator has to send the fix a brand asked for, before the
# brand may end the deal.
FIX_DAYS = 7


def openable_at(proof: DeliverableProof) -> datetime | None:
    """When the brand could first open something: at once with a link, else
    when the first file was cleaned. None while there is nothing to open."""
    if proof.content_url is not None or not proof.files:
        return proof.created_at
    cleaned = [
        file.cleaned_at
        for file in proof.files
        if file.status == "cleaned" and file.cleaned_at is not None
    ]
    # Two servers' clocks can differ by a moment: never before it was sent.
    return max(min(cleaned), proof.created_at) if cleaned else None


def cannot_be_opened(proof: DeliverableProof) -> bool:
    """Whether it can never be seen: no link, and every file was refused.

    Such a proof goes back to its creator by itself
    (`proof_service.send_back_unopenable`). Files still being checked do not
    count: a brand that sends those back has used a request like any other.
    """
    return (
        proof.content_url is None
        and bool(proof.files)
        and all(file.status == "rejected" for file in proof.files)
    )


def _is_work(proof: DeliverableProof) -> bool:
    """Whether the brand judged it, or could have. One it approved before its
    files were checked counts, whatever the check then found."""
    return proof.status == "approved" or not cannot_be_opened(proof)


def any_work(history: Sequence[DeliverableProof]) -> bool:
    """Whether the brand could ever open something it was sent, or approved it.

    Files we have not finished checking are not work yet: the brand never saw
    them, and a check of ours that is slow or down must not mark it (D-255).
    """
    return any(
        proof.status == "approved"
        or proof.content_url is not None
        or any(file.status == "cleaned" for file in proof.files)
        for proof in history
    )


def _seen(history: Sequence[DeliverableProof]) -> list[DeliverableProof]:
    """The submissions that count towards the clock and the last request.

    One nobody could ever open is as if it was never sent, unless the brand
    asked for a change while its files were being checked: that is a request.
    """
    return [
        proof for proof in history if proof.revision_note is not None or _is_work(proof)
    ]


def first_sent_at(history: Sequence[DeliverableProof]) -> datetime | None:
    """When the creator first sent work, for whether it came on time.

    Something nobody could ever open is not work, or one broken file sent
    early would make late work count as on time.
    """
    return min((proof.created_at for proof in history if _is_work(proof)), default=None)


def answer_last_day(
    memo: DealMemo, proof: DeliverableProof, history: Sequence[DeliverableProof]
) -> date | None:
    """The last whole day, in Tamil Nadu, the brand has to answer this proof.

    None while there is nothing to open, so the clock cannot approve it.
    """
    opened = openable_at(proof)
    if opened is None:
        return None
    return max(
        approval_last_day(memo, proof, _seen(history)),
        india_date(opened) + timedelta(days=MIN_ANSWER_DAYS),
    )


def answer_deadline(
    memo: DealMemo, proof: DeliverableProof, history: Sequence[DeliverableProof]
) -> datetime | None:
    """When an unanswered proof approves itself: midnight after its last day.

    None while there is nothing to open.
    """
    last_day = answer_last_day(memo, proof, history)
    if last_day is None:
        return None
    return datetime.combine(last_day + timedelta(days=1), time.min, tzinfo=IST)


def may_ask_for_changes(
    memo: DealMemo,
    proof: DeliverableProof,
    history: Sequence[DeliverableProof],
    now: datetime,
) -> bool:
    """Whether the brand can still send this submission back.

    Freely inside the agreed window. Once it is over, one more time only:
    every submission gets the brand MIN_ANSWER_DAYS to look, so without a
    last one it could ask again each time and never owe the payment (D-252).
    """
    if proof.status != "submitted" or memo.status != "accepted":
        return False
    seen = _seen(history)
    if india_date(now) <= agreed_last_day(memo, proof, seen):
        return True
    # Each earlier request is judged by the window it was made in, so a clock
    # started since never wipes out a late one. A submission sent back is
    # never written again, so its last change is when the brand asked.
    return not any(
        earlier.status == "revision_requested"
        and india_date(earlier.updated_at) > agreed_last_day(memo, earlier, seen)
        for earlier in seen
        if earlier.id != proof.id
    )


def worth_judging(history: Sequence[DeliverableProof]) -> list[DeliverableProof]:
    """Every submission the brand could open or asked about, oldest first."""
    return _seen(sorted(history, key=lambda proof: (proof.created_at, proof.id)))


def fix_asked_on(history: Sequence[DeliverableProof]) -> date | None:
    """The day work was last asked for again, if nothing has come since: by the
    brand, or by us where all there ever was could not be opened."""
    until = fix_awaited_until(history)
    return None if until is None else until - timedelta(days=FIX_DAYS)


def fix_awaited_until(history: Sequence[DeliverableProof]) -> date | None:
    """The last day the brand must leave the creator to send a proof it can
    judge, or None when nothing is awaited.

    Counted once: from the brand's own last request, or, where it never had
    anything to judge, from the first broken proof we sent back. More broken
    ones never add a day, or a creator could hold a brand in the deal for ever.
    """
    ordered = sorted(history, key=lambda proof: (proof.created_at, proof.id))
    seen = _seen(ordered)
    if seen:
        since = seen[-1]
    elif ordered:
        since = ordered[0]
    else:
        return None
    if since.status != "revision_requested":
        return None
    return india_date(since.updated_at) + timedelta(days=FIX_DAYS)
