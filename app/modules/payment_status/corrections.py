"""A mistyped payment reference, corrected by the brand (D-261).

The method and the reference only, until the creator confirms, and three times
at most. It is not a new payment: no date, amount or deadline moves, and what
the creator says of the money stands. What it said before stays on show to both
sides and sealed on the deal, so a correction can hide nothing.
"""

import uuid
from collections.abc import Iterable
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.deal_memo import record_service as record
from app.modules.deal_memo import service as deal_memos
from app.modules.deal_memo.models import DealMemo
from app.modules.payment_status import same_reference
from app.modules.payment_status.correction_models import (
    FIRST,
    MAX_CORRECTIONS,
    REST,
    PaymentReferenceCorrection,
)
from app.modules.payment_status.exceptions import (
    CorrectionChangesNothing,
    NoCorrectionsLeft,
    NoRestToCorrect,
    PaymentAlreadyConfirmed,
    PaymentNotMarkedPaid,
)
from app.modules.payment_status.models import PaymentStatus
from app.modules.payment_status.service import check_method, clean_reference

CORRECTED = "payment_reference_corrected"


def correct(
    db: Session,
    payment: PaymentStatus,
    *,
    part: str,
    method: str,
    reference: str,
    reference_checked: bool,
    now: datetime,
) -> PaymentStatus:
    """Replace one reference, keeping what it said. Locked first, so it never
    lands on a payment the creator is confirming, nor beside another one."""
    db.refresh(payment, with_for_update=True)
    if payment.marked_paid_at is None:
        raise PaymentNotMarkedPaid()
    if payment.confirmed_at is not None:
        raise PaymentAlreadyConfirmed()
    before = _said(payment, part)
    after = check_method(method), clean_reference(reference)
    if after == before:
        raise CorrectionChangesNothing()
    made = len(for_payments(db, [payment]).get(payment.id, []))
    if made >= MAX_CORRECTIONS:
        raise NoCorrectionsLeft()
    same_reference.refuse_if_sent_again(db, payment, *after)
    same_reference.ask_if_used(
        db,
        payment,
        method=after[0],
        reference=after[1],
        checked=reference_checked,
        beside=_other(payment, part),
    )

    number = made + 1
    db.add(
        PaymentReferenceCorrection(
            payment_id=payment.id,
            number=number,
            part=part,
            previous_method=before[0],
            previous_reference=before[1],
            corrected_at=now,
        )
    )
    if part == REST:
        payment.rest_method, payment.rest_reference = after
    else:
        payment.method, payment.reference = after
    payment.updated_at = now
    # References are typed, so the record keeps their fingerprints.
    record.append_for_payment(
        db,
        payment.id,
        kind=CORRECTED,
        actor_role="brand",
        now=now,
        facts={
            "payment_id": str(payment.id),
            "number": number,
            "part": part,
            "previous_method": before[0],
            "previous_reference_sha256": record.fingerprint(before[1]),
            "method": after[0],
            "reference_sha256": record.fingerprint(after[1]),
        },
    )
    memo = db.get_one(DealMemo, payment.deal_memo_id)
    deal_memos.notify_party(db, memo, to="creator", notification_type=CORRECTED, now=now)
    db.commit()
    db.refresh(payment)
    return payment


def _said(payment: PaymentStatus, part: str) -> tuple[str, str]:
    method, reference = (
        (payment.rest_method, payment.rest_reference)
        if part == REST
        else (payment.method, payment.reference)
    )
    if method is None or reference is None:
        # A payment marked sent always has its own; the rest may never have come.
        raise NoRestToCorrect()
    return method, reference


def _other(payment: PaymentStatus, part: str) -> tuple[str | None, str | None]:
    """The reference beside it: the one being corrected is not compared with
    itself, or a label added to it would read as given twice."""
    if part == FIRST:
        return payment.rest_method, payment.rest_reference
    return payment.method, payment.reference


def for_payments(
    db: Session, payments: Iterable[PaymentStatus]
) -> dict[uuid.UUID, list[PaymentReferenceCorrection]]:
    """What each payment's references said before, oldest first; a payment never
    corrected is left out. One query however many, none before one is marked."""
    marked = [p.id for p in payments if p.marked_paid_at is not None]
    if not marked:
        return {}
    found: dict[uuid.UUID, list[PaymentReferenceCorrection]] = {}
    for row in db.scalars(
        select(PaymentReferenceCorrection)
        .where(PaymentReferenceCorrection.payment_id.in_(marked))
        .order_by(
            PaymentReferenceCorrection.payment_id, PaymentReferenceCorrection.number
        )
    ):
        found.setdefault(row.payment_id, []).append(row)
    return found
