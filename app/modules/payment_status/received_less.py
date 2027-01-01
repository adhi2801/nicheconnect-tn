"""Money that arrived, but less than agreed (D-257).

The creator says how much came; the brand answers once for each time it is
said: it has sent the rest, or it paid in full. Each is what that side says,
never a finding (D-028): we do not see anybody's bank. Only the creator ends
it, by confirming the full amount or taking it back.

What creators say is shown and marks nobody (`reliability`): tax held back or a
bank's charge also makes less arrive. Two brands denying one creator's reaches
the founders, never other brands: a creator afraid of a mark would not speak.
"""

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.modules.auth.models.account import Account
from app.modules.campaigns.models import Application, Campaign
from app.modules.deal_memo import record_service as record
from app.modules.deal_memo import service as deal_memos
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.record_models import DealRecordEntry
from app.modules.disputes import service as disputes
from app.modules.notifications import service as notifications
from app.modules.notifications.models import Notification
from app.modules.payment_status import same_reference
from app.modules.payment_status.exceptions import (
    ClaimChanged,
    ConfirmationIsFinal,
    LessThanAgreedOnly,
    NothingToAnswer,
    PaymentAlreadyConfirmed,
    PaymentNotConfirmed,
    PaymentNotMarkedPaid,
)
from app.modules.payment_status.models import PAID_IN_FULL, SENT_REST, PaymentStatus
from app.modules.payment_status.service import (
    check_method,
    clean_reference,
    just_after_answers,
    last_said,
    still_never_came,
)

SAID = "payment_received_less"
TAKEN_BACK = "payment_received_less_withdrawn"
ANSWERED = "payment_less_answered"
CONFIRMATION_WITHDRAWN = "payment_confirmation_withdrawn"
CLAIMS_DISPUTED = "payment_claims_disputed"

# A confirmation made by mistake, or under a trick, can be taken back this
# long, and once: after that the brand can rely on it.
CONFIRMATION_FINAL_AFTER = timedelta(hours=24)
# Brands denying one creator's claims before the founders are told.
BRANDS_BEFORE_WE_LOOK = 2


def say_received_less(
    db: Session, payment: PaymentStatus, *, amount_paise: int, now: datetime
) -> PaymentStatus:
    """The creator says only this much has arrived so far, in all.

    Saying the same again changes nothing until the brand has answered; after
    an answer it says the answer did not settle it, and the brand is asked
    again. Replaces "not received", as something did come.
    """
    db.refresh(payment, with_for_update=True)
    if payment.confirmed_at is not None:
        raise PaymentAlreadyConfirmed()
    if payment.marked_paid_at is None:
        raise PaymentNotMarkedPaid()
    if amount_paise >= payment.amount_paise:
        raise LessThanAgreedOnly()
    answered = payment.brand_has_answered
    # Put back by an undo and said again, it is a claim of its own.
    repeats = last_said(db, payment, SAID, CONFIRMATION_WITHDRAWN) == SAID
    if payment.received_less_paise == amount_paise and not answered and repeats:
        return payment

    # After the answer it replies to, whichever server's clock is ahead.
    earliest = payment.marked_paid_at
    if payment.brand_answered_at is not None:
        earliest = max(earliest, payment.brand_answered_at + timedelta(microseconds=1))
    payment.received_less_paise = amount_paise
    payment.received_less_at = max(now, earliest)
    payment.not_received_at = None
    forget_answer(payment)
    payment.updated_at = now
    # The brand is told the first time, and once after each answer of its own
    # or a confirmation taken back: said, taken back and said again, it would
    # be a stream of notices.
    tell = last_said(db, payment, SAID, ANSWERED, CONFIRMATION_WITHDRAWN) != SAID
    _seal(db, payment, SAID, "creator", now, {"amount_paise": amount_paise})
    if tell:
        _tell(db, payment, to="brand", what=SAID, now=now)
    db.commit()
    db.refresh(payment)
    return payment


def take_back(db: Session, payment: PaymentStatus, *, now: datetime) -> None:
    """The creator no longer says so. Not a confirmation. Safe to repeat.

    If they had said before that nothing came, that stands again: only taking
    that back ends it (D-257 point 4)."""
    db.refresh(payment, with_for_update=True)
    if payment.received_less_at is None:
        return
    payment.received_less_paise = None
    payment.received_less_at = None
    forget_answer(payment)
    _never_came_stands_again(db, payment)
    payment.updated_at = now
    _seal(db, payment, TAKEN_BACK, "creator", now, {})
    db.commit()


def answer(
    db: Session,
    payment: PaymentStatus,
    *,
    brand_id: uuid.UUID,
    said: str,
    about_paise: int,
    method: str | None,
    reference: str | None,
    reference_checked: bool = False,
    now: datetime,
) -> PaymentStatus:
    """The brand's answer, once for each time the creator says it. It never
    removes what the creator said. `about_paise` is the amount the brand read:
    an answer never lands on one it did not see."""
    db.refresh(payment, with_for_update=True)
    if payment.received_less_at is None or payment.brand_has_answered:
        raise NothingToAnswer()
    if payment.received_less_paise != about_paise:
        raise ClaimChanged()
    facts: dict[str, Any] = {"answer": said}
    if said == SENT_REST:
        # Both checked before anything is written.
        method, reference = check_method(method or ""), clean_reference(reference or "")
        same_reference.refuse_if_sent_again(db, payment, method, reference)
        same_reference.ask_if_used(
            db, payment, method=method, reference=reference, checked=reference_checked
        )
        payment.rest_method, payment.rest_reference = method, reference
        facts |= {"method": method, "reference_sha256": record.fingerprint(reference)}
    payment.brand_answer = said
    payment.brand_answered_at = max(now, payment.received_less_at)
    payment.updated_at = now
    _seal(db, payment, ANSWERED, "brand", now, facts)
    _tell(db, payment, to="creator", what=ANSWERED, now=now)
    if said == PAID_IN_FULL:
        db.flush()
        _tell_founders_of_a_pattern(db, payment, brand_id, now)
    db.commit()
    db.refresh(payment)
    return payment


def take_back_confirmation(
    db: Session, payment: PaymentStatus, *, now: datetime
) -> PaymentStatus:
    """The creator confirmed by mistake, or was tricked into it. Within
    CONFIRMATION_FINAL_AFTER, and once for each payment. What they last said of
    the money before it stands again, or tricking them into it would clear that."""
    db.refresh(payment, with_for_update=True)
    if payment.confirmed_at is None:
        raise PaymentNotConfirmed()
    if now - payment.confirmed_at >= CONFIRMATION_FINAL_AFTER or record.has_entry(
        db, payment.deal_memo_id, CONFIRMATION_WITHDRAWN
    ):
        raise ConfirmationIsFinal()
    # Nothing came twice if it did not come.
    if payment.received_twice_at is not None:
        _seal(db, payment, "payment_received_twice_withdrawn", "creator", now, {})
    payment.confirmed_at = payment.received_twice_at = None
    _stands_again(db, payment)
    payment.updated_at = now
    ended = disputes.ended_by_confirming(db, payment.id)
    _seal(db, payment, CONFIRMATION_WITHDRAWN, "creator", now, {})
    _tell(db, payment, to="brand", what=CONFIRMATION_WITHDRAWN, now=now)
    if ended is not None:
        disputes.open_again(db, ended, now)
    if payment.received_less_at is not None and payment.brand_answer == PAID_IN_FULL:
        # Its denial stands again too, perhaps beside another brand's.
        db.flush()
        _tell_founders_of_a_pattern(db, payment, _brand_of(db, payment), now, new=False)
    db.commit()
    db.refresh(payment)
    return payment


def _stands_again(db: Session, payment: PaymentStatus) -> None:
    """Put back on the payment what the creator last said, from the sealed record."""
    said = last_said(db, payment, "payment_not_received", SAID, TAKEN_BACK)
    if said != SAID or payment.marked_paid_at is None:
        _never_came_stands_again(db, payment)
        return
    facts, said_at = db.execute(
        select(DealRecordEntry.facts, DealRecordEntry.occurred_at)
        .where(
            DealRecordEntry.deal_memo_id == payment.deal_memo_id,
            DealRecordEntry.kind == SAID,
        )
        .order_by(DealRecordEntry.sequence.desc())
        .limit(1)
    ).one()
    payment.received_less_paise = facts["amount_paise"]
    payment.received_less_at = max(said_at, payment.marked_paid_at)


def _never_came_stands_again(db: Session, payment: PaymentStatus) -> None:
    said_at = still_never_came(db, payment)
    if said_at is None or payment.marked_paid_at is None:
        return
    at = max(said_at, payment.marked_paid_at)
    if last_said(db, payment, "payment_not_received", "payment_sent_again") == (
        "payment_not_received"
    ):
        # Said since the last answer, whatever two servers' clocks made of it.
        at = max([at, *just_after_answers(db, payment)])
    payment.not_received_at = at


def forget_answer(payment: PaymentStatus) -> None:
    """An answer belongs to what the creator said then. Once they say it again,
    say something else or take it back, it dates nothing: a false "sent the
    rest" would make a late payment read as on time. The deal record keeps it,
    and the row the last reference, for both sides to check against the bank."""
    payment.brand_answer = payment.brand_answered_at = None


def _seal(
    db: Session,
    payment: PaymentStatus,
    kind: str,
    by: str,
    now: datetime,
    facts: dict[str, Any],
) -> None:
    record.append_for_payment(
        db,
        payment.id,
        kind=kind,
        actor_role=by,
        now=now,
        facts={"payment_id": str(payment.id), **facts},
    )


def _tell(
    db: Session, payment: PaymentStatus, *, to: str, what: str, now: datetime
) -> None:
    memo = db.get_one(DealMemo, payment.deal_memo_id)
    deal_memos.notify_party(db, memo, to=to, notification_type=what, now=now)


def _tell_founders_of_a_pattern(
    db: Session,
    payment: PaymentStatus,
    brand_id: uuid.UUID,
    now: datetime,
    *,
    new: bool = True,
) -> None:
    """Tell every admin when this is another brand denying the same creator.

    Counted over claims still standing, so one taken back or settled counts no
    more. A brand denying the same creator again is not news, once the admins
    have been told of that creator.
    """
    creator_id = db.scalars(
        select(Application.creator_id)
        .join(DealMemo, DealMemo.application_id == Application.id)
        .where(DealMemo.id == payment.deal_memo_id)
    ).one()
    # Two brands answering at once would each miss the other's answer. Taken
    # last, after the payment and the deal, and held until the commit.
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"payment-claims:{creator_id}"},
    )
    denying = (
        select(Campaign.brand_id)
        .select_from(PaymentStatus)
        .join(DealMemo, DealMemo.id == PaymentStatus.deal_memo_id)
        .join(Application, Application.id == DealMemo.application_id)
        .join(Campaign, Campaign.id == Application.campaign_id)
        .where(
            Application.creator_id == creator_id,
            PaymentStatus.brand_answer == PAID_IN_FULL,
            # Not true of a claim taken back or settled, which is null.
            PaymentStatus.brand_answered_at >= PaymentStatus.received_less_at,
            PaymentStatus.id != payment.id,
        )
    )
    brands = set(db.scalars(denying)) | {brand_id}
    if len(brands) < BRANDS_BEFORE_WE_LOOK:
        return
    admins = list(
        db.scalars(
            select(Account.id).where(
                Account.role == "admin",
                Account.suspended_at.is_(None),
                Account.deleted_at.is_(None),
            )
        )
    )
    told = db.scalar(
        select(func.count()).where(
            # By account, which has an index; every notice of all people has none.
            Notification.account_id.in_(admins),
            Notification.notification_type == CLAIMS_DISPUTED,
            Notification.details["creator_id"].astext == str(creator_id),
        )
    )
    if told and (not new or _denied_before(db, creator_id, brand_id)):
        return
    details: dict[str, Any] = {"creator_id": str(creator_id), "brands": len(brands)}
    notifications.record_many(
        db,
        notification_type=CLAIMS_DISPUTED,
        now=now,
        to=[(admin_id, details) for admin_id in admins],
    )


def _brand_of(db: Session, payment: PaymentStatus) -> uuid.UUID:
    return db.scalars(
        select(Campaign.brand_id)
        .join(Application, Application.campaign_id == Campaign.id)
        .join(DealMemo, DealMemo.application_id == Application.id)
        .where(DealMemo.id == payment.deal_memo_id)
    ).one()


def _denied_before(db: Session, creator_id: uuid.UUID, brand_id: uuid.UUID) -> bool:
    """Whether this brand had said "paid in full" to this creator before the
    answer just sealed, on this deal or another."""
    denials = db.scalar(
        select(func.count(DealRecordEntry.id))
        .join(DealMemo, DealMemo.id == DealRecordEntry.deal_memo_id)
        .join(Application, Application.id == DealMemo.application_id)
        .join(Campaign, Campaign.id == Application.campaign_id)
        .where(
            Application.creator_id == creator_id,
            Campaign.brand_id == brand_id,
            DealRecordEntry.kind == ANSWERED,
            DealRecordEntry.facts["answer"].astext == PAID_IN_FULL,
        )
    )
    return (denials or 0) > 1
