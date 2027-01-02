"""A brand's payment record, as a fact rather than a rating (D-027).

A creator deciding whether to spend a week filming for someone has one
question: does this brand actually pay? This answers it from what happened,
never from an opinion.

Six things shape the design, and all six are about not misleading
somebody who is about to risk a week of work.

**1. Silence must not launder a bad record.** The strongest finding in the
marketplace reputation literature is that people who have a bad experience
leave and never report it, so bad actors' reputations go unharmed. Here that
bites hardest: a creator who was never paid is exactly the person least
likely to come back and tick a box. So a brand's record is not built only
from deals that ended happily. A payment that ran past its deadline and
stayed there counts against the record whether or not anybody complained,
because the calendar reports it and nobody has to.

**2. "New brand" must not be a hiding place.** Reputation systems get gamed
by starting again, and a floor of three deals is exactly the kind of rule
somebody can sit behind. So `currently_overdue` is reported *always* — below
the floor, above it, and for a brand with no completed deals at all. A brand
owing two creators right now can never read as simply "new".

**3. No smoothing, no shrinkage.** The usual fix for small samples is to
pull an average toward the global mean. That is right for star ratings,
where the number is an opinion, and wrong here, where it is a record of
what happened: shrinking would report a number that is not true of this
brand. Instead the count is always published beside the figures, and below
three completed deals the figures are withheld rather than dressed up
(D-027). People do ignore sample size when it is not in front of them, so
it is put in front of them.

**4. A brand's word is not a record of payment (D-249).** The figures rest on
deals the creator answered for, or whose deadline passed before the brand even
said it paid. A payment only the brand says it sent, and one the creator says never arrived, are
counted apart and always shown: until 25 December 2026 a brand that marked
every payment sent, and sent none, read as paying everyone on time. Nor can a
brand take an old debt off its record by disputing it, or have a payment the
creator denied for months read as on time (`late_confirmation`).

A creator who says less than agreed arrived (D-257) is shown apart and always,
and marks nobody, however many say it: a brand that held back tax, or whose bank
took a charge, sends less and does nothing wrong. Whether it can ever count
waits for the accountant's answer (Adhi, 31 December 2026).

**5. Debts follow the person, not only the brand (D-250).** An owner could
hand an indebted brand to an account of their own and open a clean one the same
minute. So a brand also counts the deals its present owner agreed while they
owned a brand they have handed over, until the creator confirms each one was
paid. The brand handed over keeps its own record whole.

**6. A clean record can be bought with one-rupee deals (D-268).** The least a
deal can be for is one paisa, so three of them with friends read as three paid
on time. No count or share changes, since each is true; `mostly_very_small`
says what the record rests on.

Beside these, and never mixed into them: how many deals the brand cancelled after
the creator had started (`deal_memo.brand_cancellations`, D-272).
"""

import statistics
import uuid
from collections.abc import Collection
from dataclasses import dataclass, replace
from datetime import date

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, aliased

from app.core.clock import india_date
from app.core.config import settings
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.brand_team import BrandHandover
from app.modules.campaigns.models import Application, Campaign
from app.modules.deal_memo import brand_cancellations
from app.modules.deal_memo.brand_cancellations import BrandCancellations
from app.modules.deal_memo.models import DealMemo
from app.modules.disputes import service as disputes
from app.modules.payment_status import late_confirmation
from app.modules.payment_status.models import PaymentStatus
from app.modules.payment_status.paid_dates import (
    marked_on_time,
    rest_sent_late,
    sent_in_full_on,
)
from app.modules.payment_status.service import (
    CONFIRMED,
    LATE,
    NOT_RECEIVED,
    PAID,
    RECEIVED_LESS,
    UNCONFIRMED,
    UNPAID,
    derive_state,
    unpaid_date_for,
)
from app.modules.profiles import brand_domain_service as brand_domains
from app.modules.profiles import brand_name_service
from app.modules.profiles.brand_domain_models import BrandDomain
from app.modules.profiles.brand_names import NameFlag
from app.modules.safety.blocks import not_blocked_with_brand

# Below this, the figures are withheld rather than shown with a caveat
# nobody reads (D-027).
MIN_DEALS_FOR_HISTORY = 3

# Under a thousand rupees. Our own figure, with no source: to be set again from
# what real deals are worth (D-268).
VERY_SMALL_DEAL_PAISE = 1_000_00

# A record that has reached a settled outcome. `late` is missing on purpose:
# it is still live, and counting a payment that is four days overdue as a
# failure would be as unfair as pretending it is fine. It shows up in
# `currently_overdue` instead, which is reported separately and always.
#
# `paid` and `unconfirmed` are missing on purpose too (D-249): nobody but the
# brand has said that money moved. One the brand itself dates after the
# deadline does count, as not on time (`_is_settled`): otherwise marking an old
# debt "sent" would wipe it off the record.
SETTLED_STATES = frozenset({CONFIRMED, NOT_RECEIVED, UNPAID})
ONLY_THE_BRANDS_WORD = frozenset({PAID, UNCONFIRMED})

# What the caller should say when there is not enough to report. The words
# themselves belong to the frontend, which has to say them in Tamil as well
# as English (ux.md section 6).
NO_HISTORY_YET = "new_brand_no_history_yet"
HAS_HISTORY = "has_payment_history"


@dataclass(frozen=True)
class ReliabilityRecord:
    """What we can honestly say about how a brand pays."""

    brand_id: uuid.UUID
    status: str
    # Deals that reached a settled outcome, paid or not. The denominator.
    deals_completed: int
    # Of those, how many the creator confirmed were paid.
    deals_paid: int
    # Of those, how many it never said it paid. The number that matters most.
    deals_unpaid: int
    # Of those, how many the brand says it paid and the creator says never
    # arrived. Always reported, as is the next.
    deals_not_received: int
    # Every payment the creator says came to less than agreed. Always reported.
    deals_received_less: int
    # Every payment first marked sent on time whose rest the brand sent after the
    # due date. No late mark, always reported.
    deals_rest_sent_late: int
    # Every payment only the brand says it sent. Those it dates after the due
    # date are among `deals_completed`, as not on time; the rest are not.
    deals_paid_unconfirmed: int
    # Payments owed right now and past their date. Always reported, even
    # when there is no history to speak of.
    currently_overdue: int
    # Withheld below the floor: None means "not enough to say", which is not
    # the same as zero and must never be rendered as zero.
    paid_on_time_share: float | None
    median_days_to_pay: float | None
    # How many different creators the settled deals were with (item 61):
    # many deals with one creator say less than the same number across many.
    distinct_creators: int
    # Whether more than half the settled deals were for very little. One paid by
    # commission is never called small. None when fewer than three are not.
    mostly_very_small: bool | None
    # None while the count is switched off, which is not "none cancelled".
    cancellations: BrandCancellations | None = None

    @property
    def has_history(self) -> bool:
        return self.status == HAS_HISTORY


def _is_settled(
    payment: PaymentStatus, state: str, today: date, *, denied: bool = False
) -> bool:
    """Whether this deal counts in the record.

    One unsent past the day it would read as `unpaid`, and held short of that
    only by a dispute, counts as not on time: nobody says it was paid. It is
    never called unpaid while they argue (D-027).

    A payment the brand marked sent after its due date counts, as not on time,
    before the creator answers: the brand's own date says it was late, and a
    long-unpaid deal must not leave the record because the brand marked it.

    One the creator says came to less counts the same way, and for no other
    reason: the brand's own date marks it, never the creator's word. Except one
    they had said never came (`denied`), which counted already (D-249), or one
    rupee would clear it. Nor does taking a late confirmation back clear one.
    """
    if denied and (state == RECEIVED_LESS or state in ONLY_THE_BRANDS_WORD):
        return True
    if state == RECEIVED_LESS or state in ONLY_THE_BRANDS_WORD:
        return not marked_on_time(payment)
    if state == LATE:
        return today >= unpaid_date_for(payment.due_on)
    return state in SETTLED_STATES


def _carried_payments(
    db: Session, brand_ids: set[uuid.UUID]
) -> list[tuple[uuid.UUID, PaymentStatus, uuid.UUID, str]]:
    """(brand, payment, creator, campaign type) for deals each brand's present owner agreed
    for a brand they have since handed over, in one query, each once.

    Only those agreed while the brand was theirs: an earlier owner's deals and
    the next one's are not their debts. One person's times as its owner never
    overlap, so no deal is found twice. Not the brand's own, if handed back.
    All but the confirmed ones: `build_record` counts each as it would for the
    brand that agreed it, and one not yet due counts nowhere.
    """
    owned = aliased(Brand)
    rows = db.execute(
        select(owned.id, PaymentStatus, Application.creator_id, Campaign.campaign_type)
        .join(BrandHandover, BrandHandover.former_owner_account_id == owned.account_id)
        .join(Campaign, Campaign.brand_id == BrandHandover.brand_id)
        .join(Application, Application.campaign_id == Campaign.id)
        .join(DealMemo, DealMemo.application_id == Application.id)
        .join(PaymentStatus, PaymentStatus.deal_memo_id == DealMemo.id)
        .where(
            owned.id.in_(brand_ids),
            BrandHandover.brand_id != owned.id,
            or_(
                BrandHandover.owned_from.is_(None),
                DealMemo.accepted_at > BrandHandover.owned_from,
            ),
            DealMemo.accepted_at <= BrandHandover.created_at,
            PaymentStatus.confirmed_at.is_(None),
        )
        .order_by(PaymentStatus.due_on, PaymentStatus.id)
    ).tuples()
    return list(rows)


def _days_to_pay(payment: PaymentStatus) -> int:
    """Days from the work being approved to the brand saying it paid.

    Counted from when the record was opened, which is the moment approval
    started the clock, so it answers the question a creator actually asks:
    how long does this brand take?
    """
    return (sent_in_full_on(payment) - india_date(payment.created_at)).days


def _paid_on_time(payment: PaymentStatus) -> bool:
    return sent_in_full_on(payment) <= payment.due_on


def _mostly_very_small(whole_fees_paise: list[int], settled: int) -> bool | None:
    """Whether more than half of all the settled deals were very small. None when
    fewer than three have a fee we know to be the whole of it."""
    if len(whole_fees_paise) < MIN_DEALS_FOR_HISTORY:
        return None
    small = sum(1 for fee in whole_fees_paise if fee < VERY_SMALL_DEAL_PAISE)
    return small * 2 > settled


def build_record(
    payments: list[PaymentStatus],
    brand_id: uuid.UUID,
    today: date,
    disputed: Collection[uuid.UUID] | None = None,
    creator_of: dict[uuid.UUID, uuid.UUID] | None = None,
    denied_until_late: set[uuid.UUID] | None = None,
    day_unknown: set[uuid.UUID] | None = None,
    fee_is_part: Collection[uuid.UUID] = (),
) -> ReliabilityRecord:
    """Work the record out from payment rows. Pure, so it is easy to trust.

    `disputed` holds the payments the creator is actively arguing about, which
    are held short of `unpaid`: a payment under dispute is not the same as a
    payment nobody will discuss, and marking a brand as a non-payer while the
    matter is live would be us taking a side (D-028). It still counts among
    the deals not paid on time once it is that old, or a brand could clear its
    record by disputing every debt.

    `denied_until_late` holds the payments confirmed only long after the
    creator said they never came (`late_confirmation`): paid, but on no day
    we can state, so neither on time nor part of the usual days to pay.

    `day_unknown` holds those `late_confirmation` marks NO_DAY: they
    leave the share paid on time altogether, unless the brand's own date was
    already late. So does one whose rest was sent after the due date.

    `fee_is_part` holds the payments of commission deals: the fee we hold is only
    the fixed part, so it says nothing of how large the deal was (D-268).
    """
    argued_about = disputed or set()
    denied_ids = denied_until_late or set()
    states = [
        (
            payment,
            derive_state(payment, today, creator_disputes=payment.id in argued_about),
        )
        for payment in payments
    ]

    creators = creator_of or {}
    settled = [
        payment
        for payment, state in states
        if _is_settled(payment, state, today, denied=payment.id in denied_ids)
    ]
    paid = [payment for payment, state in states if state == CONFIRMED]
    undated = {
        payment.id
        for payment in paid
        if (payment.id in (day_unknown or set()) or rest_sent_late(payment))
        and marked_on_time(payment)
        and payment.id not in denied_ids
    }
    no_day = undated | denied_ids
    dated = [payment for payment in paid if payment.id not in no_day]
    judged = len(settled) - len(undated)
    unpaid = [payment for payment, state in states if state == UNPAID]
    # Both count as owed right now: `late` is running out of time, `unpaid`
    # has run out. Neither is hidden by the floor below.
    overdue_now = [payment for payment, state in states if state in (LATE, UNPAID)]

    enough = len(settled) >= MIN_DEALS_FOR_HISTORY
    # The figures rest on the deals with a day we can state, so the floor is
    # theirs: a share of one deal is no share (D-027).
    can_say = judged >= MIN_DEALS_FOR_HISTORY
    on_time_share: float | None = None
    median_days: float | None = None
    if can_say:
        # Deliberately over every settled deal, not just the paid ones. A
        # brand that paid none of three gets 0.0, loudly — dividing by the
        # paid ones would have let it report no figure at all, and the brand
        # that pays nobody is the one this record exists to show.
        on_time_share = sum(1 for payment in dated if _paid_on_time(payment)) / judged
        # Undefined rather than zero when they have never paid: "pays in 0
        # days" would be a lie in the brand's favour.
        median_days = (
            statistics.median(_days_to_pay(payment) for payment in dated)
            if dated
            else None
        )

    return ReliabilityRecord(
        brand_id=brand_id,
        status=HAS_HISTORY if enough else NO_HISTORY_YET,
        deals_completed=len(settled),
        deals_paid=len(paid),
        deals_unpaid=len(unpaid),
        deals_not_received=sum(1 for _, state in states if state == NOT_RECEIVED),
        deals_received_less=sum(1 for _, state in states if state == RECEIVED_LESS),
        deals_rest_sent_late=sum(1 for payment in payments if rest_sent_late(payment)),
        deals_paid_unconfirmed=sum(
            1 for _, state in states if state in ONLY_THE_BRANDS_WORD
        ),
        currently_overdue=len(overdue_now),
        paid_on_time_share=on_time_share,
        median_days_to_pay=median_days,
        distinct_creators=len({creators.get(payment.id) for payment in settled} - {None}),
        mostly_very_small=_mostly_very_small(
            [
                payment.amount_paise
                for payment in settled
                if payment.id not in fee_is_part
            ],
            len(settled),
        ),
    )


def for_brand(db: Session, brand_id: uuid.UUID, today: date) -> ReliabilityRecord:
    """This brand's payment record as of today."""
    return for_brands(db, {brand_id}, today)[brand_id]


def for_brands(
    db: Session, brand_ids: set[uuid.UUID], today: date
) -> dict[uuid.UUID, ReliabilityRecord]:
    """Several brands' records at once, for a list that shows one per row.

    Five queries whatever the number of brands: every payment, those that
    follow a brand's owner from one they handed over, their live disputes, and
    those confirmed long after the creator denied them, or said less came; and
    those of `brand_cancellations.for_brands`, once that count is on. Calling
    `for_brand` per row would be one query per brand, the N+1 that backend.md
    rules out. Each record is built by the same
    `build_record`, so a brand reads identically here and on its own.
    """
    if not brand_ids:
        return {}
    rows = db.execute(
        select(
            Campaign.brand_id,
            PaymentStatus,
            Application.creator_id,
            Campaign.campaign_type,
        )
        .join(Application, Application.campaign_id == Campaign.id)
        .join(DealMemo, DealMemo.application_id == Application.id)
        .join(PaymentStatus, PaymentStatus.deal_memo_id == DealMemo.id)
        .where(Campaign.brand_id.in_(brand_ids))
        .order_by(PaymentStatus.due_on, PaymentStatus.id)
    ).tuples()
    by_brand: dict[uuid.UUID, list[PaymentStatus]] = {
        brand_id: [] for brand_id in brand_ids
    }
    creator_of: dict[uuid.UUID, uuid.UUID] = {}
    fee_is_part: set[uuid.UUID] = set()
    for brand_id, payment, creator_id, campaign_type in [
        *rows,
        *_carried_payments(db, brand_ids),
    ]:
        by_brand[brand_id].append(payment)
        creator_of[payment.id] = creator_id
        if campaign_type == "commission":
            fee_is_part.add(payment.id)
    disputed = disputes.open_on(db, set(creator_of), today).by_creator
    denied, no_day = late_confirmation.confirmed_late(db, set(creator_of))
    cancellations = (
        brand_cancellations.for_brands(db, brand_ids)
        if settings.brand_cancellations_counted
        else {}
    )
    return {
        brand_id: replace(
            build_record(
                payments,
                brand_id,
                today,
                disputed,
                creator_of,
                denied,
                no_day,
                fee_is_part,
            ),
            cancellations=cancellations.get(brand_id),
        )
        for brand_id, payments in by_brand.items()
    }


def brand_exists(db: Session, brand_id: uuid.UUID, viewer_account_id: uuid.UUID) -> bool:
    """Whether the brand exists for this reader: not across a block, either
    way, so a blocked creator reads every record of the brand's as of
    nobody, as the brand reads theirs (D-175)."""
    return (
        db.scalar(
            select(Brand.id).where(
                Brand.id == brand_id, not_blocked_with_brand(viewer_account_id, Brand.id)
            )
        )
        is not None
    )


def verified_domain_of(db: Session, brand_id: uuid.UUID) -> BrandDomain | None:
    """The brand's verified domain (item 74), shown beside how it pays."""
    return brand_domains.verified_for_brands(db, [brand_id]).get(brand_id)


def name_flag_of(db: Session, brand_id: uuid.UUID) -> NameFlag | None:
    """Whether the brand's name looks like another brand's (item 75)."""
    return brand_name_service.flags_for(db, [brand_id]).get(brand_id)
