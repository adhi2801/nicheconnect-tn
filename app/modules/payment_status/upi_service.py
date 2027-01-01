"""A creator's UPI ID, and the brand paying it by scanning a code (D-085, D-266).

Today a brand copies an amount and a UPI ID by hand, the most error-prone
step in a deal. The brand scans a QR code of NPCI's own `upi://pay` text with
any UPI app, which fills in the payee, the amount and a note, shows the
payee's name as their bank holds it, and asks for the PIN. It is never opened
as a link: UPI apps must refuse a link that pays a person (NPCI, OC 76A). The
money goes from the brand's bank to the creator's; it never passes through
us (constraint 1), and nothing here could make it.

Threat model (security.md section 4), in short; the whole one is in
docs/decided/PROPOSAL_UPI_PAY_LINK.md:

- Someone else's UPI ID put on a creator: only the signed-in creator sets
  their own, under `/me`.
- A creator's UPI ID seen by the wrong people: only the brand on that deal,
  only while its payment is open (not yet marked paid, or the creator says it
  never came and the brand can still pay again), and never a phone number, which both the API and the database refuse.
- A taken-over account swapping in the attacker's UPI ID before payment:
  - a stolen session cannot set one at all: every set needs a code sent to
    the phone, for that exact ID (item 82, D-107, `auth.step_up_service`);
  - a SIM swap can get that code, but setting any ID other than the one in
    effect needs a login at least a week old, the account's first login, or
    a passkey, which then proves the change itself (D-109, D-246). A SIM
    swapper has none of them, whatever is on file, so removing the ID first
    opens nothing;
  - even so, a new ID waits 24 hours before brands
    see it, the previous one staying in effect meanwhile; the creator is
    told, sees it on their attention list, and can cancel it without a code;
  - once in effect, the answer says when the ID was set and flags one set
    in the last 24 hours; the brand's UPI app shows the bank's name for the
    payee before the PIN, which is the check that matters, and the brand is
    told to read it.
- A payment above UPI's limit failing at the bank: no code is offered above
  it, and the reason says so.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import quote

from sqlalchemy import delete, not_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.export import ExportedSection, allow, build_section
from app.modules.auth import login_age
from app.modules.auth import step_up_service as step_ups
from app.modules.auth.exceptions import LoginTooRecent
from app.modules.auth.models.account import Account
from app.modules.auth.models.creator import Creator
from app.modules.campaigns.models import Application, Campaign
from app.modules.deal_memo.models import DealMemo
from app.modules.notifications import service as notifications
from app.modules.payment_status.exceptions import (
    PaymentAlreadyMarkedPaid,
    UpiChangeAlreadyInEffect,
    UpiNoticeChanged,
    UpiNotOpenYet,
)
from app.modules.payment_status.models import PaymentStatus
from app.modules.payment_status.sent_again_reads import (
    no_answers_left_sql,
    sent_again_sql,
)
from app.modules.payment_status.upi_change_models import (
    UPI_CHANGE_HOLD,
    CreatorUpiChange,
)
from app.modules.payment_status.upi_holds import (
    UpiInEffect,
    UpiWaiting,
    in_effect,
    waiting,
)
from app.modules.payment_status.upi_models import CreatorUpi

EXPORTED_TABLES = frozenset({"creator_upi", "creator_upi_change"})
EXPORT_FIELDS = allow(
    "upi_id", "consented_at", "notice_version", "created_at", "updated_at"
)
CHANGE_EXPORT_FIELDS = allow(
    "upi_id", "consented_at", "notice_version", "usable_at", "created_at", "updated_at"
)

# UPI between people: at most ₹1 lakh from one bank account in 24 hours,
# across every UPI app (Google Pay's help on UPI limits, read 10 October
# 2026). Above it the transfer would fail at the bank, so no link is offered.
UPI_PERSON_TO_PERSON_LIMIT_PAISE = 1_00_000 * 100
# A UPI ID set this recently is flagged to the brand before it pays.
RECENT_CHANGE = timedelta(hours=24)
# Kept short: UPI apps show the note in a single line.
NOTE_MAX_LENGTH = 50
# How much of the code's text the name, and the note, may each take. A Tamil
# letter takes nine characters there, and past 412 in all the squares
# are too small for a phone to read off a screen.
QR_WORDS_MAX = 120


@dataclass(frozen=True)
class UpiState:
    """A creator's UPI ID as they see it: the one in effect, and one waiting."""

    in_effect: UpiInEffect | None
    waiting: UpiWaiting | None


@dataclass(frozen=True)
class PayDetails:
    payee_name: str
    upi_id: str | None
    amount_paise: int
    qr_text: str | None
    unavailable_reason: str | None
    upi_id_set_at: datetime | None
    upi_id_changed_recently: bool
    paying_again: bool
    upi_id_changed_since_first_sent: bool


def _rows(
    db: Session, creator_id: uuid.UUID
) -> tuple[CreatorUpi | None, CreatorUpiChange | None]:
    """The creator's current ID and any change, in one query."""
    current, change = db.execute(
        select(CreatorUpi, CreatorUpiChange)
        .select_from(Creator)
        .outerjoin(CreatorUpi, CreatorUpi.creator_id == Creator.id)
        .outerjoin(CreatorUpiChange, CreatorUpiChange.creator_id == Creator.id)
        .where(Creator.id == creator_id)
        .execution_options(populate_existing=True)
    ).one()
    return current, change


def get_for_creator(db: Session, creator: Creator, now: datetime) -> UpiState:
    """The creator's UPI ID in effect now, and any new one still waiting."""
    current, change = _rows(db, creator.id)
    return UpiState(
        in_effect=in_effect(current, change, now), waiting=waiting(change, now)
    )


def set_for_creator(
    db: Session,
    account: Account,
    creator: Creator,
    upi_id: str,
    notice_version: str,
    step_up_code: str | None,
    authenticated_at: datetime | None,
    now: datetime,
) -> UpiState:
    """Set the creator's UPI ID, with their consent and a code for that exact ID.

    Consent is given again with every change, against the notice in force:
    a creator who read an older notice is sent back to read the new one,
    before any code is spent.

    The ID already in effect is confirmed at once, with its new consent, and
    any other ID still waiting is dropped. A different ID waits
    UPI_CHANGE_HOLD before brands see it (item 82), replacing any other
    still waiting and starting its wait again, and the creator is told.
    Any other ID, a first one included, needs a login at least a week old, a
    passkey, or the account's first login (D-246). That is checked before
    any code is spent, and again once the creator's row is locked, on what is
    really there: a refusal then rolls back, so the code is not spent.
    The locks go phone (`consume`), then creator, as account deletion's do;
    two changes at once apply in turn.
    Raises UpiNotOpenYet, UpiNoticeChanged, LoginTooRecent, and what
    step_up_service.consume raises.
    """
    if settings.upi_notice_version is None:
        raise UpiNotOpenYet(
            "Its notice is not ready yet. Until then, agree with the brand how "
            "it pays you; a UPI ID or bank account you write in a note is shown "
            "to it with a warning to confirm it with you first."
        )
    if notice_version != settings.upi_notice_version:
        raise UpiNoticeChanged()
    _ensure_may_set(db, account.id, creator.id, upi_id, authenticated_at, now)
    step_ups.consume(db, account, "set_upi_id", upi_id, step_up_code, now)
    db.execute(select(Creator.id).where(Creator.id == creator.id).with_for_update())
    try:
        _ensure_may_set(db, account.id, creator.id, upi_id, authenticated_at, now)
    except LoginTooRecent:
        db.rollback()
        raise
    current, change = _fold(db, creator.id, *_rows(db, creator.id), now)

    if current is not None and current.upi_id == upi_id:
        # `updated_at` stays: brands are told from it when the ID last changed, and
        # the same ID said again is no change to warn them of.
        current.consented_at = now
        current.notice_version = notice_version
        if change is not None:
            db.delete(change)
    else:
        usable_at = now + UPI_CHANGE_HOLD
        values = {
            "upi_id": upi_id,
            "consented_at": now,
            "notice_version": notice_version,
            "usable_at": usable_at,
            "updated_at": now,
        }
        db.execute(
            insert(CreatorUpiChange)
            .values(creator_id=creator.id, created_at=now, **values)
            .on_conflict_do_update(
                index_elements=[CreatorUpiChange.creator_id], set_=values
            )
        )
        notifications.record(
            db,
            account_id=account.id,
            notification_type="upi_change_pending",
            now=now,
            details={"usable_at": usable_at.isoformat()},
        )
    db.commit()
    return get_for_creator(db, creator, now)


def _ensure_may_set(
    db: Session,
    account_id: uuid.UUID,
    creator_id: uuid.UUID,
    upi_id: str,
    authenticated_at: datetime | None,
    now: datetime,
) -> None:
    """Refuse to point the creator's money somewhere new from a new login (D-246).

    Only the ID already in effect is let through: it sends money nowhere
    new. A first ID is not, nor one replacing a first ID still waiting,
    since a SIM swapper could make either true by removing what is there.
    Raises LoginTooRecent.
    """
    current = in_effect(*_rows(db, creator_id), now)
    if current is None or current.upi_id != upi_id:
        login_age.ensure_may_redirect_money(db, account_id, authenticated_at, now)


def ensure_may_set_for_account(
    db: Session,
    account: Account,
    upi_id: str,
    authenticated_at: datetime | None,
    now: datetime,
) -> None:
    """`_ensure_may_set` for an account, before a code is sent for `upi_id`.

    An account without a creator profile has nowhere to keep an ID.
    """
    creator_id = db.scalars(
        select(Creator.id).where(Creator.account_id == account.id)
    ).first()
    if creator_id is not None:
        _ensure_may_set(db, account.id, creator_id, upi_id, authenticated_at, now)


def cancel_waiting(
    db: Session, account: Account, creator: Creator, now: datetime
) -> None:
    """Drop a new UPI ID still waiting, so it never reaches a brand.

    No code is asked for: cancelling only keeps the ID brands already see,
    and the owner must be able to do it even when someone else holds their
    number. Nothing waiting is fine, and safe to repeat. Raises
    UpiChangeAlreadyInEffect when the wait is already over.
    """
    db.execute(select(Creator.id).where(Creator.id == creator.id).with_for_update())
    _, change = _rows(db, creator.id)
    if change is None:
        # Nothing written: this only ends the transaction and its lock.
        db.commit()
        return
    if now >= change.usable_at:
        db.rollback()
        raise UpiChangeAlreadyInEffect()
    db.delete(change)
    notifications.record(
        db, account_id=account.id, notification_type="upi_change_cancelled", now=now
    )
    db.commit()


def _fold(
    db: Session,
    creator_id: uuid.UUID,
    current: CreatorUpi | None,
    change: CreatorUpiChange | None,
    now: datetime,
) -> tuple[CreatorUpi | None, CreatorUpiChange | None]:
    """Write a change whose wait is over into `creator_upi`. The caller commits.

    Only tidying: `in_effect` already answers with it. `updated_at` is when
    its wait ended, which is when brands began to see it.
    """
    if change is None or now < change.usable_at:
        return current, change
    if current is None:
        current = CreatorUpi(creator_id=creator_id, created_at=change.created_at)
        db.add(current)
    current.upi_id = change.upi_id
    current.consented_at = change.consented_at
    current.notice_version = change.notice_version
    current.updated_at = change.usable_at
    db.delete(change)
    db.flush()
    return current, None


def remove_for_creator(db: Session, creator: Creator) -> None:
    """Withdraw: the UPI ID, any new one waiting, and their consent, deleted at once.

    Always allowed, even while adding one is not open, and with no code:
    withdrawing consent must be as easy as giving it (DPDP Act section 6),
    and removing an ID sends no money anywhere new. The creator's row is
    locked first, so a removal and a new ID at once apply in turn.
    """
    db.execute(select(Creator.id).where(Creator.id == creator.id).with_for_update())
    db.execute(delete(CreatorUpi).where(CreatorUpi.creator_id == creator.id))
    db.execute(delete(CreatorUpiChange).where(CreatorUpiChange.creator_id == creator.id))
    db.commit()


def _short(words: str) -> str:
    """As many whole words as fit the code, encoded; of one long word, as
    many letters. A note was already cut to its own length, maybe mid-word."""

    def fits(text: str) -> bool:
        return len(quote(text, safe="")) <= QR_WORDS_MAX

    kept = words
    while not fits(kept) and " " in kept.strip():
        kept = kept.strip().rpartition(" ")[0]
    while not fits(kept):
        kept = kept[:-1]
    return kept


def qr_text(upi_id: str, payee_name: str, amount_paise: int, note: str) -> str:
    """What a QR code for paying one person says: NPCI's `upi://pay` text.

    Only the person-to-person fields: payee address, payee name, amount,
    currency and note. The merchant fields (`tr`, `mc`) are for registered
    merchants, which a creator is not. Every value is percent-encoded, with a
    space as %20, as the linking specification asks; the `@` of the UPI ID is
    left as it is, as in every one of its examples.

    Left out though the specification marks them mandatory: `sign` and `orgid`,
    which only the creator's own UPI app could give, and `mode`, to be tried on
    real phones first. An app may warn that it cannot tell who made the code.
    """
    rupees, paise = divmod(amount_paise, 100)
    fields = {
        "pa": upi_id,
        "pn": _short(payee_name),
        "am": f"{rupees}.{paise:02d}",
        "cu": "INR",
        "tn": _short(note[:NOTE_MAX_LENGTH]),
    }
    return "upi://pay?" + "&".join(
        f"{key}={quote(value, safe='@' if key == 'pa' else '')}"
        for key, value in fields.items()
    )


def pay_details(
    db: Session,
    memo: DealMemo,
    payment: PaymentStatus,
    now: datetime,
    *,
    details_checked: bool = False,
) -> PayDetails:
    """What the brand on this deal needs to pay its creator by UPI.

    Only while the payment is open: once the brand has marked it sent, the
    creator's UPI ID has done its job and is not shown, unless the creator says
    it never came and the brand can still pay again (item 160). An ID set since
    the first payment is then held back until the brand says it has checked it with
    the creator: asked afterwards, the money would be gone. Raises
    PaymentAlreadyMarkedPaid.
    """
    if payment.marked_paid_at is not None and not _may_send_again(db, payment):
        raise PaymentAlreadyMarkedPaid(
            "This payment is already marked as sent, so its pay details are closed."
        )
    creator, title = db.execute(
        select(Creator, Campaign.title)
        .join(Application, Application.creator_id == Creator.id)
        .join(Campaign, Campaign.id == Application.campaign_id)
        .where(Application.id == memo.application_id)
    ).one()
    upi = get_for_creator(db, creator, now).in_effect

    sent = payment.marked_paid_at
    changed = sent is not None and (upi is None or upi.set_at > sent)
    reason: str | None = None
    if upi is None:
        reason = "no_upi_id"
    elif changed and not details_checked:
        reason = "check_where_to_pay"
    elif payment.amount_paise > UPI_PERSON_TO_PERSON_LIMIT_PAISE:
        reason = "above_upi_limit"

    return PayDetails(
        payee_name=creator.display_name,
        upi_id=(
            upi.upi_id if upi is not None and reason != "check_where_to_pay" else None
        ),
        amount_paise=payment.amount_paise,
        qr_text=(
            qr_text(upi.upi_id, creator.display_name, payment.amount_paise, title)
            if upi is not None and reason is None
            else None
        ),
        unavailable_reason=reason,
        upi_id_set_at=upi.set_at if upi is not None else None,
        upi_id_changed_recently=upi is not None and now - upi.set_at < RECENT_CHANGE,
        paying_again=sent is not None,
        upi_id_changed_since_first_sent=changed,
    )


def _may_send_again(db: Session, payment: PaymentStatus) -> bool:
    return bool(
        db.scalar(
            select(PaymentStatus.id).where(
                PaymentStatus.id == payment.id,
                PaymentStatus.not_received_at.is_not(None),
                not_(sent_again_sql()),
                not_(no_answers_left_sql()),
            )
        )
    )


def changed_since_marked(
    db: Session, memo: DealMemo, payment: PaymentStatus, now: datetime
) -> bool:
    """Whether the UPI ID brands see now was set after this payment was first
    marked sent, or is not there: a changed one is how payment fraud usually
    starts, so a brand about to pay again is asked to check it (item 160)."""
    creator = db.scalars(
        select(Creator)
        .join(Application, Application.creator_id == Creator.id)
        .where(Application.id == memo.application_id)
    ).one()
    upi = get_for_creator(db, creator, now).in_effect
    sent = payment.marked_paid_at
    return upi is None or (sent is not None and upi.set_at > sent)


def export_for_account(db: Session, account_id: uuid.UUID) -> list[ExportedSection]:
    """The creator's own UPI ID, any new one waiting, and the consent of each.

    Nothing for a brand: brands give no UPI ID.
    """
    creator = db.scalars(select(Creator).where(Creator.account_id == account_id)).first()
    if creator is None:
        return []
    current, change = _rows(db, creator.id)
    return [
        build_section(
            "upi_id",
            table="creator_upi",
            purpose=(
                "The UPI ID you gave so brands on your deals can pay you "
                "directly, when you gave it, and the version of the notice you "
                "agreed to. Brands see it only while a payment to you is open, or "
                "after you say one never came."
            ),
            objects=[current] if current is not None else [],
            fields=EXPORT_FIELDS,
        ),
        build_section(
            "upi_id_change",
            table="creator_upi_change",
            purpose=(
                "A new UPI ID you asked for, with the consent you gave for it, "
                "and when brands start to see it: a new ID waits 24 hours, so "
                "someone who took over your number cannot be paid in your "
                "place before you notice. Once that time has passed, it is "
                "the ID brands see."
            ),
            objects=[change] if change is not None else [],
            fields=CHANGE_EXPORT_FIELDS,
        ),
    ]


def erase_for_creator(db: Session, creator_id: uuid.UUID) -> None:
    """On deleting the account (D-122): the creator's UPI IDs, in effect and waiting.

    Payment records keep their own reference and amount, never the UPI ID.
    Never commits.
    """
    db.execute(delete(CreatorUpiChange).where(CreatorUpiChange.creator_id == creator_id))
    db.execute(delete(CreatorUpi).where(CreatorUpi.creator_id == creator_id))
