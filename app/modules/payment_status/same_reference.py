"""One UPI reference on more than one of a brand's payments (D-260).

A UPI payment goes to one person, so the same reference on two creators'
payments is a slip or untrue. The brand is asked to check before it is
recorded, and the creator is told to look in their bank app. It is never
refused for good: two creators can be paid through one manager's UPI ID, and a
reference is not promised to stay unique for ever.

Only the brand's own payments are compared, and only UPI: a bank's bulk
transfer may give one reference for many people. Nothing is stored, so what a
creator reads stays right when the other payment changes, and when two
payments are marked at the same moment and neither could see the other.
"""

import re
import uuid
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, NamedTuple

from sqlalchemy import (
    ColumnElement,
    String,
    and_,
    literal,
    literal_column,
    or_,
    select,
    union_all,
)
from sqlalchemy.orm import Session

from app.modules.campaigns.models import Application, Campaign
from app.modules.deal_memo.deal_seal import deal_began_since
from app.modules.deal_memo.models import DealMemo
from app.modules.payment_status.exceptions import (
    ReferenceAlreadyUsed,
    SameAsAnEarlierPayment,
)
from app.modules.payment_status.models import (
    UPI_DIGITS_AT_ALL,
    UPI_DIGITS_IN_A_ROW,
    UPI_DIGITS_IN_GROUPS,
    PaymentStatus,
    upi_number_sql,
)
from app.modules.payment_status.sent_again_models import PaymentSentAgain
from app.modules.payment_status.sent_again_reads import for_payments

ANOTHER_CREATOR = "another_creator"
THIS_PAYMENT = "this_payment"
YOUR_OTHER_DEALS = "your_other_deals"
# Which of them is told when more than one is true: the most serious first.
ALSO_FOR: tuple[str, ...] = (ANOTHER_CREATOR, THIS_PAYMENT, YOUR_OTHER_DEALS)

# A bank's reference has 12 or more; a date written in numbers has 8 at most.
DIGITS_THAT_IDENTIFY = 10

# In this order: the first that finds one decides.
_NUMBERS = tuple(
    re.compile(one)
    for one in (UPI_DIGITS_IN_A_ROW, UPI_DIGITS_IN_GROUPS, UPI_DIGITS_AT_ALL)
)


@dataclass(frozen=True)
class SameReference:
    """What else the brand gave this payment's reference for. `deals` and
    `amount_paise` are this creator's own, this one included, and never say
    anything of another creator's."""

    also_for: str
    deals: int
    amount_paise: int


class Use(NamedTuple):
    """One reference the brand gave for one payment."""

    number: str
    payment_id: uuid.UUID
    brand_id: uuid.UUID
    creator_id: uuid.UUID
    amount_paise: int


def upi_number(method: str | None, reference: str | None) -> str | None:
    """The number in a UPI reference, however it was spaced, dashed or labelled,
    and whatever stands beside it.

    `None` for anything else: another method, or a note with no such number,
    which two honest payments may share.
    """
    if method != "upi" or reference is None:
        return None
    for pattern in _NUMBERS:
        if found := pattern.search(reference):
            return re.sub("[^0-9]", "", found[0])
    return None


def same(one: tuple[str, str], other: tuple[str, str]) -> bool:
    """Whether two references (method, text) on one payment are one, whatever each
    was called: the text however spaced, dashed or cased, a long one with words put
    beside it, or the same UPI number when either was called UPI. Between two bank
    transfers the long number may be the account's own, and honestly the same. Cash
    has no reference, and two honest notes of it may read alike."""
    if one[0] == other[0] == "cash":
        return False
    plain = [re.sub(r"[\W_]", "", text.casefold()) for _, text in (one, other)]
    short, long = sorted(plain, key=len)
    if short == long != "" or (
        len(re.findall("[0-9]", short)) >= DIGITS_THAT_IDENTIFY and short in long
    ):
        return True
    if "upi" not in (one[0], other[0]):
        return False
    numbers = [upi_number("upi", text) for _, text in (one, other)]
    return numbers[0] is not None and numbers[0] == numbers[1]


def refuse_if_sent_again(
    db: Session, payment: PaymentStatus, method: str, reference: str
) -> None:
    """Money sent again was sent apart, so its reference cannot come to stand for
    the first payment, nor for the rest of it, as well."""
    if any(
        one.method is not None
        and one.reference is not None
        and same((method, reference), (one.method, one.reference))
        for one in for_payments(db, [payment]).get(payment.id, [])
    ):
        raise SameAsAnEarlierPayment()


def _numbers_of(payment: PaymentStatus, answers: Iterable[PaymentSentAgain]) -> list[str]:
    """The UPI numbers on a payment: the first, the rest's, and those of the money
    the brand says it sent again."""
    given = (
        upi_number(payment.method, payment.reference),
        upi_number(payment.rest_method, payment.rest_reference),
        *(upi_number(one.method, one.reference) for one in answers),
    )
    return [number for number in given if number is not None]


def _has_number(
    prefix: str, numbers: Collection[str], table: str = "payment_status"
) -> ColumnElement[bool]:
    """Narrows the rows read; `upi_number` then decides. Written exactly as the
    indexes on the two tables are, or Postgres reads every payment."""
    number = upi_number_sql(f"{table}.{prefix}reference")
    is_upi: ColumnElement[bool] = literal_column(f"{table}.{prefix}method = 'upi'")
    return and_(is_upi, literal_column(number, String).in_(numbers))


def _uses(
    db: Session, brands: ColumnElement[bool], numbers: Collection[str]
) -> list[Use]:
    """Every time these brands gave one of these numbers, in one query."""
    if not numbers:
        return []
    none = literal(None, String)
    first = (
        select(
            PaymentStatus.id,
            Campaign.brand_id,
            Application.creator_id,
            PaymentStatus.amount_paise,
            PaymentStatus.method,
            PaymentStatus.reference,
            PaymentStatus.rest_method,
            PaymentStatus.rest_reference,
        )
        .join(DealMemo, DealMemo.id == PaymentStatus.deal_memo_id)
        .join(Application, Application.id == DealMemo.application_id)
        .join(Campaign, Campaign.id == Application.campaign_id)
        .where(
            brands,
            or_(
                _has_number("", numbers),
                _has_number("rest_", numbers),
            ),
        )
    )
    again = (
        select(
            PaymentStatus.id,
            Campaign.brand_id,
            Application.creator_id,
            PaymentStatus.amount_paise,
            PaymentSentAgain.method,
            PaymentSentAgain.reference,
            none,
            none,
        )
        .select_from(PaymentSentAgain)
        .join(PaymentStatus, PaymentStatus.id == PaymentSentAgain.payment_id)
        .join(DealMemo, DealMemo.id == PaymentStatus.deal_memo_id)
        .join(Application, Application.id == DealMemo.application_id)
        .join(Campaign, Campaign.id == Application.campaign_id)
        .where(brands, _has_number("", numbers, "payment_sent_again"))
    )
    rows: Sequence[Any] = db.execute(union_all(first, again)).all()
    # Read again here, so one rule decides what a number is.
    return [
        Use(number, row.id, row.brand_id, row.creator_id, row.amount_paise)
        for row in rows
        for number in (
            upi_number(row.method, row.reference),
            upi_number(row.rest_method, row.rest_reference),
        )
        if number is not None and number in numbers
    ]


def _brands_of(payment_ids: Collection[uuid.UUID]) -> ColumnElement[bool]:
    return Campaign.brand_id.in_(
        select(Campaign.brand_id)
        .join(Application, Application.campaign_id == Campaign.id)
        .join(DealMemo, DealMemo.application_id == Application.id)
        .join(PaymentStatus, PaymentStatus.deal_memo_id == DealMemo.id)
        .where(PaymentStatus.id.in_(payment_ids))
    )


# --- asking the brand ----------------------------------------------------------


def ask_if_used(
    db: Session,
    payment: PaymentStatus,
    *,
    method: str,
    reference: str,
    checked: bool,
    beside: tuple[str | None, str | None] | None = None,
) -> None:
    """Refuse a reference the brand already gave for another creator, or for
    this payment before, until it says it has checked. `beside`: the payment's
    one other reference, when this replaces the first or the rest's (D-261)."""
    number = upi_number(method, reference)
    if number is None or checked:
        return
    answers = for_payments(db, [payment]).get(payment.id, [])
    if beside is None:
        given = _numbers_of(payment, answers)
    else:
        again = (upi_number(one.method, one.reference) for one in answers)
        given = [n for n in (upi_number(*beside), *again) if n is not None]
    if number in given:
        raise ReferenceAlreadyUsed(
            "You gave this same UPI reference for this payment before. A second "
            "payment has a reference of its own. Check it in your UPI app; if it "
            "is right, send it again with `reference_checked`."
        )
    creator_id = db.scalar(
        select(Application.creator_id)
        .join(DealMemo, DealMemo.application_id == Application.id)
        .where(DealMemo.id == payment.deal_memo_id)
    )
    uses = _uses(db, _brands_of([payment.id]), [number])
    if any(use.creator_id != creator_id for use in uses):
        raise _for_another_creator()


def _for_another_creator() -> ReferenceAlreadyUsed:
    return ReferenceAlreadyUsed(
        "You gave this UPI reference for another creator's payment too. One UPI "
        "payment goes to one person. Check it in your UPI app; if it is right, "
        "send it again with `reference_checked`."
    )


@dataclass(frozen=True)
class Batch:
    """Who each number in a bulk marking is given for: in the batch itself, and
    on the brand's payments already marked."""

    creators_by_number: dict[str, set[uuid.UUID]]

    def ask_if_used(
        self, creator_id: uuid.UUID, *, method: str, reference: str, checked: bool
    ) -> None:
        number = upi_number(method, reference)
        if number is None or checked:
            return
        if self.creators_by_number.get(number, set()) - {creator_id}:
            raise _for_another_creator()


def batch(
    db: Session,
    brand_id: uuid.UUID,
    given: Iterable[tuple[uuid.UUID, str, str]],
) -> Batch:
    """The batch's rows as (creator, method, reference). Two creators' rows with
    one number are both asked about: either may be the slip."""
    creators: dict[str, set[uuid.UUID]] = {}
    for creator_id, method, reference in given:
        number = upi_number(method, reference)
        if number is not None:
            creators.setdefault(number, set()).add(creator_id)
    for use in _uses(db, Campaign.brand_id == brand_id, list(creators)):
        creators[use.number].add(use.creator_id)
    return Batch(creators)


# --- telling the creator ----------------------------------------------------------


def on_payments(
    db: Session,
    payments: Iterable[PaymentStatus],
    *,
    answers: Mapping[uuid.UUID, list[PaymentSentAgain]],
    limited_since: datetime | None,
) -> dict[uuid.UUID, SameReference]:
    """What else each payment's reference was given for, by payment; one with
    nothing to say is left out. One query however many. `answers` is what
    `for_payments` read for the same payments.

    Only until the creator confirms: it is there to make them look first. A
    limited sign-in is told nothing that rests on a deal begun before it (AU1).
    """
    asked = {
        payment.id: numbers
        for payment in payments
        if payment.confirmed_at is None
        and (numbers := _numbers_of(payment, answers.get(payment.id, [])))
    }
    if not asked:
        return {}
    uses = _uses(
        db,
        and_(_brands_of(asked), deal_began_since(limited_since)),
        list({n for numbers in asked.values() for n in numbers}),
    )
    by_number: dict[tuple[uuid.UUID, str], list[Use]] = {}
    own: dict[uuid.UUID, Use] = {}
    for use in uses:
        by_number.setdefault((use.brand_id, use.number), []).append(use)
        own[use.payment_id] = use
    told: dict[uuid.UUID, SameReference] = {}
    for payment_id, numbers in asked.items():
        mine = own.get(payment_id)
        if mine is None:
            continue
        shared = [use for n in set(numbers) for use in by_number[(mine.brand_id, n)]]
        found = _what(mine, shared, repeated=len(set(numbers)) < len(numbers))
        if found is not None:
            told[payment_id] = found
    return told


def _what(mine: Use, shared: list[Use], *, repeated: bool) -> SameReference | None:
    """The one thing to tell, or nothing."""
    own_deals = {
        use.payment_id: use.amount_paise
        for use in shared
        if use.creator_id == mine.creator_id
    }
    if any(use.creator_id != mine.creator_id for use in shared):
        also_for = ANOTHER_CREATOR
    elif repeated:
        also_for = THIS_PAYMENT
    elif len(own_deals) > 1:
        also_for = YOUR_OTHER_DEALS
    else:
        return None
    return SameReference(also_for, len(own_deals), sum(own_deals.values()))
