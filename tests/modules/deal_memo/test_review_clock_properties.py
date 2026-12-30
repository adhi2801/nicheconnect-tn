"""When unanswered proof approves itself, for any history (D-025, D-252)."""

import uuid
from datetime import UTC, datetime, time, timedelta

from hypothesis import example, given
from hypothesis import strategies as st

from app.core.clock import IST, india_date
from app.modules.deal_memo.models import MAX_WINDOW_DAYS, DealMemo
from app.modules.deal_memo.proof_models import DeliverableProof
from app.modules.deal_memo.proof_rules import answer_deadline, may_ask_for_changes
from app.modules.deal_memo.review_clock import (
    MIN_ANSWER_DAYS,
    agreed_last_day,
)

START = datetime(2026, 9, 1, tzinfo=UTC)
windows = st.integers(min_value=1, max_value=MAX_WINDOW_DAYS)
# Minutes from one submission to the next.
gaps = st.lists(st.integers(min_value=1, max_value=60 * 24 * 60), max_size=8)


def memo(window: int) -> DealMemo:
    return DealMemo(id=uuid.uuid4(), status="accepted", approval_window_days=window)


def proof(at: datetime, status: str = "submitted") -> DeliverableProof:
    return DeliverableProof(id=uuid.uuid4(), status=status, created_at=at, updated_at=at)


@given(gaps=gaps, window=windows)
def test_the_brand_always_has_two_whole_days_and_its_agreed_window(gaps, window):
    at, history = START, [proof(START)]
    for gap in gaps:
        at += timedelta(minutes=gap)
        history.append(proof(at))
    deal = memo(window)

    for sent in history:
        deadline = answer_deadline(deal, sent, history)
        two_days_on = india_date(sent.created_at) + timedelta(days=MIN_ANSWER_DAYS + 1)
        assert deadline > sent.created_at
        assert deadline >= datetime.combine(two_days_on, time.min, tzinfo=IST)
        assert india_date(deadline) > agreed_last_day(deal, sent, history)


@given(
    window=windows,
    # Days until the creator sends, then how far into its time the brand asks.
    turns=st.lists(
        st.tuples(st.integers(0, 40), st.floats(0, 1, exclude_max=True)),
        min_size=1,
        max_size=20,
    ),
)
@example(window=1, turns=[(0, 0.99), (0, 0.99), (0, 0.99)])
def test_a_brand_that_always_asks_again_runs_out(window, turns):
    """However it times its requests, at most one comes after the agreed window."""
    deal, now, history = memo(window), START, []
    late_requests = 0
    for wait, share in turns:
        now += timedelta(days=wait, minutes=1)
        sent = proof(now)
        history.append(sent)
        now += (answer_deadline(deal, sent, history) - now) * share
        if not may_ask_for_changes(deal, sent, history, now):
            break
        late_requests += india_date(now) > agreed_last_day(deal, sent, history)
        sent.status, sent.updated_at = "revision_requested", now

    assert late_requests <= 1
