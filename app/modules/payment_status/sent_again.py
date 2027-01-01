"""What the brand answers when the creator says a payment never came (item 160).

Once for each time the creator says it, and three times at most: it sent the
money again, or its bank says the payment arrived. Neither settles anything nor
improves the brand's record (D-249): only the creator's confirmation does. So a
brand gains nothing by making one up, and the creator gets a reference and a day
to ask their bank about.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.deal_memo import record_service as record
from app.modules.deal_memo import service as deal_memos
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.record_models import DealRecordEntry
from app.modules.payment_status import corrections, same_reference, upi_service
from app.modules.payment_status.exceptions import (
    BankCannotSay,
    CheckWhereToPay,
    NoAnswersLeft,
    NothingToAnswer,
    NotSentAgain,
    PaymentNotConfirmed,
    SameAsAnEarlierPayment,
)
from app.modules.payment_status.models import PaymentStatus
from app.modules.payment_status.sent_again_models import (
    BANK_SAYS_ARRIVED,
    MAX_ANSWERS,
    SENT_AGAIN,
    PaymentSentAgain,
)
from app.modules.payment_status.sent_again_reads import for_payments
from app.modules.payment_status.service import check_method, clean_reference

# One name for the sealed entry, the notice and the creator's to-do.
ANSWERED = "payment_sent_again"
TWICE, NOT_TWICE = "payment_received_twice", "payment_received_twice_withdrawn"


def sent_again(
    db: Session,
    memo: DealMemo,
    payment: PaymentStatus,
    *,
    method: str,
    reference: str,
    earlier_payment: str,
    reference_checked: bool,
    details_checked: bool,
    now: datetime,
) -> PaymentStatus:
    """The brand says it paid a second time, with a reference of its own."""
    earlier, about = _hold(db, payment, then=SENT_AGAIN)
    method, reference = check_method(method), clean_reference(reference)
    if any(
        same_reference.same((method, reference), before)
        for before in _given_before(db, payment, earlier)
    ) or _a_rest_before(db, payment, method, reference):
        raise SameAsAnEarlierPayment()
    same_reference.ask_if_used(
        db, payment, method=method, reference=reference, checked=reference_checked
    )
    if (
        method == "upi"
        and not details_checked
        and upi_service.changed_since_marked(db, memo, payment, now)
    ):
        raise CheckWhereToPay()
    return _say(
        db,
        memo,
        payment,
        PaymentSentAgain(
            payment_id=payment.id,
            number=len(earlier) + 1,
            answer=SENT_AGAIN,
            method=method,
            reference=reference,
            earlier_payment=earlier_payment,
        ),
        about,
        now,
    )


def bank_says_arrived(
    db: Session, memo: DealMemo, payment: PaymentStatus, *, now: datetime
) -> PaymentStatus:
    """The brand's bank says the last payment reached the creator's."""
    earlier, about = _hold(db, payment, then=BANK_SAYS_ARRIVED)
    methods = [one.method for one in earlier if one.answer == SENT_AGAIN]
    if (methods[-1] if methods else payment.method) == "cash":
        raise BankCannotSay()
    row = PaymentSentAgain(
        payment_id=payment.id, number=len(earlier) + 1, answer=BANK_SAYS_ARRIVED
    )
    return _say(db, memo, payment, row, about, now)


def say_received_twice(
    db: Session, memo: DealMemo, payment: PaymentStatus, *, now: datetime
) -> PaymentStatus:
    """The creator got both payments. Only they can say so, and only once they
    have confirmed: a brand saying "I paid twice, send one back" is a known trick,
    so nothing here ever asks a creator to return money on the brand's word."""
    db.refresh(payment, with_for_update=True)
    if payment.confirmed_at is None:
        raise PaymentNotConfirmed(
            "Say the payment arrived first, then that it came twice."
        )
    answers = for_payments(db, [payment]).get(payment.id, [])
    if not any(one.answer == SENT_AGAIN for one in answers):
        raise NotSentAgain()
    if payment.received_twice_at is not None:
        return payment
    # Said, taken back and said again, it would be a stream of notices.
    new = not record.has_entry(db, memo.id, TWICE)
    payment.received_twice_at = max(now, payment.confirmed_at)
    _seal_twice(db, payment, TWICE, now)
    if new:
        deal_memos.notify_party(db, memo, to="brand", notification_type=TWICE, now=now)
    db.commit()
    db.refresh(payment)
    return payment


def take_back_received_twice(
    db: Session, payment: PaymentStatus, *, now: datetime
) -> None:
    """Safe to repeat."""
    db.refresh(payment, with_for_update=True)
    if payment.received_twice_at is None:
        return
    payment.received_twice_at = None
    _seal_twice(db, payment, NOT_TWICE, now)
    db.commit()


def _seal_twice(db: Session, payment: PaymentStatus, kind: str, now: datetime) -> None:
    payment.updated_at = now
    record.append_for_payment(
        db,
        payment.id,
        kind=kind,
        actor_role="creator",
        now=now,
        facts={"payment_id": str(payment.id)},
    )


def _hold(
    db: Session, payment: PaymentStatus, *, then: str
) -> tuple[list[PaymentSentAgain], datetime]:
    """The payment locked and read again, the answers so far, and when the
    creator said what is being answered; refused when
    the creator says nothing the brand has not answered. Locked first, so an
    answer never lands on a payment being confirmed, nor beside another one.
    A brand that was wrong about its bank may still pay again and say so."""
    db.refresh(payment, with_for_update=True)
    if payment.not_received_at is None:
        raise NothingToAnswer()
    earlier = for_payments(db, [payment]).get(payment.id, [])
    answered = bool(earlier) and earlier[-1].answered_at >= payment.not_received_at
    if answered and (earlier[-1].answer, then) != (BANK_SAYS_ARRIVED, SENT_AGAIN):
        raise NothingToAnswer()
    if len(earlier) >= MAX_ANSWERS:
        raise NoAnswersLeft()
    return earlier, payment.not_received_at


def _say(
    db: Session,
    memo: DealMemo,
    payment: PaymentStatus,
    row: PaymentSentAgain,
    about: datetime,
    now: datetime,
) -> PaymentStatus:
    # Never before what it answers: two servers' clocks can differ by a moment.
    row.answered_at = max(now, about)
    db.add(row)
    payment.updated_at = now
    facts: dict[str, Any] = {
        "payment_id": str(payment.id),
        "number": row.number,
        "answer": row.answer,
    }
    if row.reference is not None:
        # Typed, so the record keeps its fingerprint.
        facts |= {
            "method": row.method,
            "reference_sha256": record.fingerprint(row.reference),
            "earlier_payment": row.earlier_payment,
        }
    record.append_for_payment(
        db, payment.id, kind=ANSWERED, actor_role="brand", now=now, facts=facts
    )
    deal_memos.notify_party(db, memo, to="creator", notification_type=ANSWERED, now=now)
    db.commit()
    db.refresh(payment)
    return payment


def _a_rest_before(
    db: Session, payment: PaymentStatus, method: str, reference: str
) -> bool:
    """Saying the rest was sent a second time replaces the first rest's reference,
    corrected since or not, so of that one only its sealed fingerprint is left: the
    same text, to a letter. Two notes of cash may read alike (`same_reference.same`)."""
    found = db.scalars(
        select(DealRecordEntry.facts["method"].astext).where(
            DealRecordEntry.deal_memo_id == payment.deal_memo_id,
            DealRecordEntry.kind.in_(
                ("payment_less_answered", "payment_reference_corrected")
            ),
            DealRecordEntry.facts["reference_sha256"].astext
            == record.fingerprint(reference),
        )
    )
    return any(not before == method == "cash" for before in found)


def _given_before(
    db: Session, payment: PaymentStatus, earlier: list[PaymentSentAgain]
) -> list[tuple[str, str]]:
    """What the brand gave for this payment. One corrected since counts too, or a
    mistyped number could come back as a second payment."""
    given = [
        (payment.method, payment.reference),
        (payment.rest_method, payment.rest_reference),
    ]
    given += [(one.method, one.reference) for one in earlier]
    given += [
        (one.previous_method, one.previous_reference)
        for one in corrections.for_payments(db, [payment]).get(payment.id, [])
    ]
    return [
        (method, reference)
        for method, reference in given
        if method is not None and reference is not None
    ]
