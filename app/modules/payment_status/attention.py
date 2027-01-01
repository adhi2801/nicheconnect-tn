"""What in payment records is waiting on someone (see app/core/attention.py).

We never hold or move money (constraint 1). These items are about the
record: a brand saying it has paid, and a creator saying it arrived.
"""

import uuid
from datetime import date, datetime

from sqlalchemy import and_, not_, or_, select
from sqlalchemy.orm import Session

from app.core.attention import AttentionItem
from app.core.clock import india_date
from app.modules.auth.models.account import Account
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.creator import Creator
from app.modules.campaigns.models import Application, Campaign
from app.modules.deal_memo.models import DealMemo
from app.modules.payment_status.models import PaymentStatus
from app.modules.payment_status.sent_again_reads import (
    answered_sql,
    no_answers_left_sql,
)
from app.modules.payment_status.service import confirmation_deadline
from app.modules.payment_status.upi_change_models import CreatorUpiChange

# Never null, so `not_` of it keeps the payments nobody said it of.
_LESS_UNANSWERED = and_(
    PaymentStatus.received_less_at.is_not(None),
    or_(
        PaymentStatus.brand_answered_at.is_(None),
        PaymentStatus.brand_answered_at < PaymentStatus.received_less_at,
    ),
)


def _brands_kind(payment: PaymentStatus) -> str:
    if payment.marked_paid_at is None:
        return "pay_creator"
    if payment.not_received_at is not None:
        return "payment_not_received"
    return "payment_received_less"


def _creators_kind(payment: PaymentStatus) -> str:
    # Never "confirm it": the brand says it is settled, and it may not be.
    if payment.not_received_at is not None:
        return "payment_sent_again"
    if payment.received_less_at is not None:
        return "payment_less_answered"
    return "confirm_payment"


def _leaves_on(
    leaves_at: datetime | None, left_at: datetime | None, now: datetime
) -> date | None:
    """The day the creator's account went, or is to go. None for one still here past
    its day: another deal holds it, and nobody can say until when."""
    if left_at is not None:
        return india_date(left_at)
    if leaves_at is None or leaves_at <= now:
        return None
    return india_date(leaves_at)


def for_brand(db: Session, brand_id: uuid.UUID, now: datetime) -> list[AttentionItem]:
    """Every payment the brand has not yet said it sent, and every one it says
    it sent that the creator says has not arrived (D-249), until it answers or
    has no answers left (item 160).

    Kept even while a dispute is open about it, and after one is closed: the
    first is still owed, and only the creator can settle the second. The second
    goes once the creator's account has: nobody is left to settle it (D-270). An
    unpaid creator who is leaving is shown with the day they go, the last the
    app can show where to pay them.
    """
    return [
        AttentionItem(
            kind=_brands_kind(payment),
            due_on=payment.due_on,
            campaign_id=campaign_id,
            campaign_title=title,
            counterparty=handle,
            application_id=application_id,
            memo_id=payment.deal_memo_id,
            amount_paise=payment.amount_paise,
            counterparty_leaves_on=(
                _leaves_on(leaves_at, left_at, now)
                if payment.marked_paid_at is None or payment.not_received_at is not None
                else None
            ),
        )
        for payment, application_id, campaign_id, title, handle, leaves_at, left_at in db.execute(
            select(
                PaymentStatus,
                Application.id,
                Campaign.id,
                Campaign.title,
                Creator.handle,
                Account.deletion_takes_effect_at,
                Account.deleted_at,
            )
            .join(DealMemo, DealMemo.id == PaymentStatus.deal_memo_id)
            .join(Application, Application.id == DealMemo.application_id)
            .join(Campaign, Campaign.id == Application.campaign_id)
            .join(Creator, Creator.id == Application.creator_id)
            .join(Account, Account.id == Creator.account_id)
            .where(
                Campaign.brand_id == brand_id,
                or_(
                    PaymentStatus.marked_paid_at.is_(None),
                    and_(
                        PaymentStatus.not_received_at.is_not(None),
                        not_(answered_sql()),
                        not_(no_answers_left_sql()),
                        Account.deleted_at.is_(None),
                    ),
                    _LESS_UNANSWERED,
                ),
            )
        ).tuples()
    ]


def for_creator(db: Session, creator_id: uuid.UUID, today: date) -> list[AttentionItem]:
    """Money the brand says it sent, to confirm; and money past its due date.

    Confirming stays open after the window: a late confirmation is still a
    confirmation (D-033), so the item stays until it is given. A payment not
    yet due is not listed; there is nothing to do about it yet. Nor is one the
    creator says has not arrived, or came to less, until the brand answers: the
    next move is the brand's (D-249, D-257).
    """
    items: list[AttentionItem] = []
    for payment, application_id, campaign_id, title, brand_name in db.execute(
        select(PaymentStatus, Application.id, Campaign.id, Campaign.title, Brand.name)
        .join(DealMemo, DealMemo.id == PaymentStatus.deal_memo_id)
        .join(Application, Application.id == DealMemo.application_id)
        .join(Campaign, Campaign.id == Application.campaign_id)
        .join(Brand, Brand.id == Campaign.brand_id)
        .where(
            Application.creator_id == creator_id,
            PaymentStatus.confirmed_at.is_(None),
            or_(PaymentStatus.not_received_at.is_(None), answered_sql()),
            not_(_LESS_UNANSWERED),
        )
    ).tuples():
        if payment.marked_paid_at is not None:
            kind, due_on = _creators_kind(payment), confirmation_deadline(payment)
        elif today > payment.due_on:
            kind, due_on = "payment_overdue", payment.due_on
        else:
            continue
        items.append(
            AttentionItem(
                kind=kind,
                due_on=due_on,
                campaign_id=campaign_id,
                campaign_title=title,
                counterparty=brand_name,
                application_id=application_id,
                memo_id=payment.deal_memo_id,
                amount_paise=payment.amount_paise,
            )
        )
    return items


def upi_change_for_creator(
    db: Session, creator_id: uuid.UUID, now: datetime
) -> list[AttentionItem]:
    """A new UPI ID still waiting before brands see it (item 82, D-107).

    Due the day its wait ends; gone once it is in effect or cancelled.
    """
    usable_at = db.scalars(
        select(CreatorUpiChange.usable_at).where(
            CreatorUpiChange.creator_id == creator_id, CreatorUpiChange.usable_at > now
        )
    ).first()
    if usable_at is None:
        return []
    return [
        AttentionItem(
            kind="upi_change_pending",
            due_on=india_date(usable_at),
            campaign_id=None,
            campaign_title=None,
        )
    ]
