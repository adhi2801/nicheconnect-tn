"""When a submission the brand has not answered approves itself (D-025). Pure.

The same clock for proof (D-024) and for a draft (item 27): the brand has
the memo's agreed window to answer, and silence approves. Anything with a
`created_at` and an `id` is a submission here, so one rule serves both.

Whatever clock it runs on, the brand has at least MIN_ANSWER_DAYS whole days
after a submission arrives (D-252). Without that, one sent once an earlier
clock had run out was approved the moment it arrived, and dated before it.
"""

import uuid
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Protocol

from app.core.clock import india_date
from app.modules.deal_memo.models import DealMemo

MIN_ANSWER_DAYS = 2


class Submission(Protocol):
    """One proof or one draft, as the clock reads it."""

    @property
    def id(self) -> uuid.UUID: ...

    @property
    def created_at(self) -> datetime: ...


def review_clock_start(submission: Submission, history: Sequence[Submission]) -> datetime:
    """When this submission's review clock started (D-025).

    The first submission starts a clock, and so does the one that follows
    the brand's first request for changes. Any later resubmission runs on
    the clock that first request restarted: asking again does not buy the
    brand more time. `history` is every submission of its kind on the memo,
    in any order.
    """
    key = (submission.created_at, submission.id)
    earlier = sorted(
        (s for s in history if (s.created_at, s.id) < key),
        key=lambda s: (s.created_at, s.id),
    )
    if len(earlier) <= 1:
        return submission.created_at
    return earlier[1].created_at


def approval_last_day(
    memo: DealMemo, submission: Submission, history: Sequence[Submission]
) -> date:
    """The last whole day the brand has to decide, in Tamil Nadu (D-025, D-252).

    Whole Tamil Nadu calendar days, so something sent at 23:00 loses nothing
    to something sent at 00:30 the same day. What a person is told ("decide
    by 24 Sep"): the deadline itself is the midnight that ends this day,
    which would read as the day after. `history` is required on purpose:
    without it a resubmission cannot be told from a first one.
    """
    return max(
        agreed_last_day(memo, submission, history),
        india_date(submission.created_at) + timedelta(days=MIN_ANSWER_DAYS),
    )


def agreed_last_day(
    memo: DealMemo, submission: Submission, history: Sequence[Submission]
) -> date:
    """The last day of the window the two sides agreed, on the clock this
    submission runs on: before any day added so the brand can look at it."""
    first_day = india_date(review_clock_start(submission, history))
    return first_day + timedelta(days=memo.approval_window_days)
