"""How long a creator has before a deal is left undelivered (D-272). Pure.

One walk over everything they sent, oldest first, so a deal with hundreds of
rounds costs hundreds of steps. At each thing sent it asks whether the time had
already run out: if so the deal stays lost, whatever was sent or asked for
since, and only approved work undoes it.

The time is the longer of two, and never counts somebody else's delay:

- 14 days past the due date, which the brand's days on a draft move;
- 14 days from the brand's last request, and its days on a new draft since.

Both grow by the whole days our checks took before we sent a file back, or by the
midnights the longest one passed if that is more: a check that is slow or down
must mark nobody (D-255). Quick checks add a day at most, once, however
many broken files are sent.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from app.core.clock import india_date
from app.modules.deal_memo.draft_models import ContentDraft
from app.modules.deal_memo.draft_rules import held_steps
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.proof_models import DeliverableProof
from app.modules.deal_memo.proof_rules import worth_judging

# How long past the agreed date before silence counts as not delivering.
# The same 14 days a brand gets before a late payment becomes unpaid (D-027).
NOT_DELIVERED_AFTER_DUE_DAYS = 14


@dataclass(frozen=True)
class TimeToDeliver:
    ends_on: date
    # Whether it had ended before something they sent: nothing since undoes that.
    had_run_out: bool


@dataclass
class _Checks:
    """Days our checks of files nobody could open took."""

    whole_days: int = 0
    most_midnights: int = 0

    def add(self, sent: datetime, returned: datetime) -> None:
        self.whole_days += (returned - sent).days
        midnights = (india_date(returned) - india_date(sent)).days
        self.most_midnights = max(self.most_midnights, midnights)

    @property
    def days(self) -> int:
        return max(self.whole_days, self.most_midnights)


@dataclass
class _Clock:
    """The creator's time as it stands after what has been sent so far."""

    due_on: date
    held: set[date] = field(default_factory=set)
    checks: _Checks = field(default_factory=_Checks)
    asked_on: date | None = None
    held_since: set[date] = field(default_factory=set)
    checks_since: _Checks = field(default_factory=_Checks)

    def asked(self, on: date | None) -> None:
        self.asked_on, self.held_since, self.checks_since = on, set(), _Checks()

    def holds(self, days: set[date]) -> None:
        self.held |= days
        self.held_since |= days

    def checked(self, sent: datetime, returned: datetime) -> None:
        self.checks.add(sent, returned)
        self.checks_since.add(sent, returned)

    def ends_on(self) -> date:
        ends = self.due_on + timedelta(
            days=NOT_DELIVERED_AFTER_DUE_DAYS + len(self.held) + self.checks.days
        )
        if self.asked_on is None:
            return ends
        since = sum(1 for day in self.held_since if day > self.asked_on)
        return max(
            ends,
            self.asked_on
            + timedelta(
                days=NOT_DELIVERED_AFTER_DUE_DAYS + since + self.checks_since.days
            ),
        )


def time_to_deliver(
    memo: DealMemo,
    proofs: Sequence[DeliverableProof],
    drafts: Sequence[ContentDraft],
    now: datetime,
) -> TimeToDeliver | None:
    """None where the deal has no due date: it is never left undelivered."""
    if memo.content_due_on is None:
        return None
    clock = _Clock(memo.content_due_on)
    brand_days = {draft.id: days for draft, days, _ in held_steps(memo, drafts, now)}
    could_judge = {proof.id for proof in worth_judging(proofs)}
    sent: list[DeliverableProof | ContentDraft] = [*proofs, *drafts]
    for one in sorted(sent, key=lambda s: (s.created_at, s.id)):
        too_late = india_date(one.created_at) >= clock.ends_on()
        if isinstance(one, ContentDraft):
            if too_late:
                return TimeToDeliver(clock.ends_on(), had_run_out=True)
            clock.holds(brand_days[one.id] if memo.draft_review else set())
            if one.status == "changes_requested" and one.answered_at is not None:
                clock.asked(india_date(one.answered_at))
        elif one.id in could_judge:
            if too_late:
                return TimeToDeliver(clock.ends_on(), had_run_out=True)
            asked = one.status == "revision_requested"
            clock.asked(india_date(one.updated_at) if asked else None)
        elif one.status == "revision_requested" and not too_late:
            # Nobody could open it, so it asks nothing and answers nothing.
            clock.checked(one.created_at, one.updated_at)
    return TimeToDeliver(clock.ends_on(), had_run_out=False)
