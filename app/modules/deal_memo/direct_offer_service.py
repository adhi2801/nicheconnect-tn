"""Direct offers: a creator's memo to a brand not on the platform (D-189).

The creator sends the terms and the brand's name and number, and gets a
link to send the brand. The brand opens it, asks for a code to that number,
and accepts with its name, an email and the code: one transaction then makes
its account and profile, a hidden campaign and application, and the memo,
agreed by both, its record opening with the creator's proposal and the
brand's acceptance. After that the deal is an ordinary deal, on the paths
every deal already takes.

Threat model (security.md section 4, STRIDE):

- **Spoofing**: only the holder of the number the creator typed can accept;
  the code is sent for accepting offers alone, bound to this offer, under
  limits of its own on sending and guessing (D-235; security.md section 1),
  and the link alone accepts nothing.
- **Tampering**: the terms' fingerprint is fixed when the offer is sent; an
  offer cannot be changed, only withdrawn, and the brand accepts by naming
  that fingerprint, which the memo's own fingerprint must equal.
- **Repudiation**: the proposal and the acceptance are both sealed on the
  deal record, the second naming how it was proven (a phone code).
- **Information disclosure**: the link shows the creator's public name and
  the terms, nothing else; the link's token is kept only as an HMAC; the
  number and the name are erased when the offer ends; whether a number has
  a brand account is said only after its own code was right; a stop keeps
  no terms (D-207); a number's codes are deleted once older than 24 hours,
  by the first hourly run that completes after that (up to 1,000 a run,
  oldest first): its login codes unless an account holds the number (D-207,
  "purge after 24 h", and its addendum of 3 December 2026), a direct
  offer's codes whoever holds it (D-235).
- **Denial of service**: rate limits on every route; 10 offers a Tamil
  Nadu day per creator, and in any 7 days 3 from one creator to one number
  and 10 to one number from everyone (a withdrawn offer counted in both
  since D-235, a stopped one in no number's 10); and an offer's codes under
  limits of their own (D-235, the outsider review's DM1 and DM10): 3 for
  an offer's whole life, 10 a Tamil Nadu day from one creator's offers
  across every number, 3 a day to one number from everyone's, never the
  number's login codes, so a link cannot be used to message a stranger
  again and again, or to lock its number out of signing in.
- **Elevation of privilege**: accepting makes an ordinary brand account, on
  a number that has none, after the checks a second side on a number takes
  (D-126); never on an admin's number, a suspended side or a moving one,
  and never on a number whose account and the creator have blocked each
  other (item 59, D-207), refused exactly as an expired offer is.

Locks, in the order every path takes them, so nothing can wait in a circle
(40P01 would be a 500). Advisory locks come before row locks, the brand's
phone (the login's advisory lock) before the number's (an advisory lock on
its keyed hash); offers' rows are always the last locks taken, and several
of them only ever in one statement, oldest id first:

- sending: the creator's row, then the number's lock;
- asking for the code: the brand's phone, then the number's lock, then the
  creator's codes' lock (an advisory lock on the creator's id, D-235), then
  the offer's row, shared, read again under it;
- accepting: the brand's phone, then the creator's row, then the offer's;
- withdrawing: the offer's row;
- "stop these": the number's lock, then the offer tapped and every offer
  from its creator still waiting at the number, together, oldest id first
  (D-207: until then the tapped row was locked first and the rest after,
  and a creator's erasure, deleting the same rows in scan order, could
  meet it halfway, the 40P01 the independent review of 28 November 2026
  found);
- erasing a creator: their phone, their row, then their offers, oldest id
  first, before they are deleted;
- the hourly job: offers' rows, oldest id first, skipping any locked.

Nothing takes the number's lock and then waits for the brand's phone, or an
offer's row and then any other lock, so none of them waits in a circle.
The hourly job's deletion of old codes (D-207) takes no lock beyond the
rows it deletes, skipping any held. Every refusal after a lock rolls back before it raises.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, delete, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import india_date
from app.core.config import settings
from app.core.errors import DomainError
from app.core.export import (
    MAX_ROWS_PER_SECTION,
    ExportedSection,
    allow,
    build_section,
)
from app.core.pagination import Slice, build_slice, older_than_cursor
from app.core.taxonomy import CURRENCY
from app.db.refusals import constraint_name
from app.modules.auth import attribution_service as attribution
from app.modules.auth import phone_changes, sides, suspension
from app.modules.auth import service as login
from app.modules.auth.attribution_service import Arrival
from app.modules.auth.exceptions import PhoneChangeWaiting
from app.modules.auth.models.account import Account
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.creator import Creator
from app.modules.auth.models.otp_challenge import DIRECT_OFFER_PURPOSE
from app.modules.auth.return_seal import began_since
from app.modules.campaigns.models import (
    DIRECT_CAMPAIGN_TYPE,
    DIRECT_ORIGIN,
    Application,
    Campaign,
)
from app.modules.deal_memo import direct_offer_notices as notices
from app.modules.deal_memo import direct_offer_rules as rules
from app.modules.deal_memo import record_service as record
from app.modules.deal_memo import service as memos
from app.modules.deal_memo.direct_offer_models import (
    DIRECT_OFFER_LIFETIME,
    ENDED_OFFER_KEPT_FOR,
    OPTIONAL_ERASED_ON_STOP,
    TERMS_ERASED_ON_STOP,
    DirectOffer,
    DirectOfferCode,
)
from app.modules.deal_memo.exceptions import (
    BrandAccountExists,
    CreatorLeft,
    DirectOfferAlreadyAccepted,
    DirectOfferCodeDailyLimit,
    DirectOfferCodesUsedUp,
    DirectOfferCreatorNumberLimit,
    DirectOfferDailyLimit,
    DirectOfferExpired,
    DirectOfferNotFound,
    DirectOfferNumberLimit,
    DirectOfferOwnNumber,
    DirectOffersOff,
    DirectOfferStopped,
    DirectOfferStoppedByRecipient,
    DirectOfferTermsMismatch,
    DirectOfferWithdrawn,
    DueDateHasPassed,
    DueDateTooFar,
)
from app.modules.deal_memo.models import DealMemo
from app.modules.notifications import service as notifications
from app.modules.profiles import brand_name_service
from app.modules.profiles.exceptions import EmailTaken, MustBeAnAdult
from app.modules.profiles.profile_service import is_adult
from app.modules.safety import blocks, takedowns
from app.modules.safety.exceptions import ContentWithheld, OwnContentWithheld

logger = logging.getLogger(__name__)

# Tables this module answers for in a data export.
EXPORTED_TABLES = frozenset({"direct_offer"})

# The memo's terms version the offer's fingerprint is made under (D-127,
# D-140): the one every new memo is made with.
TERMS_VERSION = 3
# The terms an offer carries, exactly a memo's (record_service.TERMS_FIELDS
# and `draft_review`).
TERM_FIELDS: tuple[str, ...] = (*record.TERMS_FIELDS, "draft_review")
# The hidden campaign's title: what a deal list shows where a campaign's
# title would be.
DIRECT_CAMPAIGN_TITLE = "Direct offer"
# How a brand that arrived by a direct offer is counted (D-080), within the
# sources that exist: no new source without a schema change.
ARRIVAL = Arrival(source="other", campaign_tag="direct-offer")
# How many offers the job empties or deletes in one transaction.
JOB_BATCH = 1000
# How long a row counting an offer's codes is kept once its offer no longer
# waits (D-235): the longest any limit counts it, a Tamil Nadu day.
OFFER_CODES_KEPT_FOR = timedelta(days=1)

EXPORT_FIELDS = allow(
    "id",
    "status",
    "brand_name",
    "deliverables",
    "deliverable_items",
    "fee_amount_paise",
    "currency",
    "cancellation_fee_paise",
    "approval_window_days",
    "payment_due_days",
    "usage_rights_days",
    "content_due_on",
    "disclosure_required",
    "draft_review",
    "extra_terms",
    "terms_sha256",
    "expires_at",
    "opened_at",
    "ended_at",
    "deal_memo_id",
    "created_at",
    "updated_at",
)


def is_on() -> bool:
    """Whether direct offers are on: the switch, the link page's real notice,
    and the code message's template, all three.

    A placeholder can never be served, nor a code sent without its notice,
    whatever the switch says (constraint 6).
    """
    return settings.direct_offers_enabled and notices.ready()


def ensure_on() -> None:
    """Refuse a direct offer route while the feature is off (DirectOffersOff).

    The creator's routes ask first. The link's routes ask once the token has
    found its offer: a link that opens nothing is not found whether or not
    the feature is on, as no offer can be sent while it is off, and only a
    link that exists says the feature is off. So the public routes answer a
    stranger's guess 404, never a 5xx (the contract fuzzing, testing.md
    section 6).
    """
    if not is_on():
        raise DirectOffersOff()


def terms_sha256(values: dict[str, Any], items: list[dict[str, Any]]) -> str:
    """The fingerprint the deal record will seal these terms under."""
    return record.fingerprint_of_terms(values, items, TERMS_VERSION)


def _offer_terms(offer: DirectOffer) -> dict[str, Any]:
    return {field: getattr(offer, field) for field in TERM_FIELDS}


# Why an offer no longer waits, as each shown status answers it.
ENDED_ERRORS: dict[str, type[DomainError]] = {
    "accepted": DirectOfferAlreadyAccepted,
    "withdrawn": DirectOfferWithdrawn,
    "stopped": DirectOfferStopped,
    "expired": DirectOfferExpired,
}


def _ended_error(offer: DirectOffer, now: datetime) -> DomainError | None:
    """Why the offer can no longer be accepted or withdrawn, or None."""
    shown = rules.shown_status(offer.status, offer.expires_at, now)
    if shown == "sent":
        return None
    return ENDED_ERRORS[shown]()


def _ensure_waiting(db: Session, offer: DirectOffer, now: datetime) -> None:
    error = _ended_error(offer, now)
    if error is not None:
        db.rollback()
        raise error


# --- the creator's side -------------------------------------------------------


@dataclass(frozen=True)
class SentOffer:
    offer: DirectOffer
    link_token: str


def send(
    db: Session, creator: Creator, fields: dict[str, Any], now: datetime
) -> SentOffer:
    """Send a direct offer to the number in `fields`, and return its link's token.

    The creator's row is locked first, so their offers are counted one at a
    time against the day's 10; then the number, by an advisory lock on its
    keyed hash, the lock "stop these" takes too, so a stop and a send to one
    number land one after the other, and offers from everyone are counted
    one at a time against the week's ceilings (3 from this creator, 10 from
    everyone, a withdrawn offer in both since D-235 and a stopped one not in
    the 10).
    Raises DueDateHasPassed,
    DueDateTooFar, CreatorLeft, OwnContentWithheld (their profile is withheld
    for legal reasons, and a new offer would reach someone new: D-104),
    DirectOfferOwnNumber,
    DirectOfferStoppedByRecipient, and DirectOfferDailyLimit,
    DirectOfferCreatorNumberLimit and DirectOfferNumberLimit (each 429 with
    Retry-After).
    """
    ensure_on()
    problem = rules.due_date_problem(fields["content_due_on"], now)
    if problem == "passed":
        raise DueDateHasPassed()
    if problem == "too_far":
        raise DueDateTooFar()

    db.scalars(
        select(Creator)
        .where(Creator.id == creator.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ).one()
    own_phone = db.scalar(select(Account.phone).where(Account.id == creator.account_id))
    if own_phone is None:
        # Deleted meanwhile (D-122): nothing new starts with someone who left.
        db.rollback()
        raise CreatorLeft()
    if takedowns.is_withheld(db, "creator", creator.id):
        db.rollback()
        raise OwnContentWithheld()
    phone: str = fields.pop("brand_phone")
    if phone == own_phone:
        db.rollback()
        raise DirectOfferOwnNumber()
    phone_hash = rules.hash_recipient_phone(phone)
    today = db.scalar(
        select(func.count(DirectOffer.id)).where(
            DirectOffer.creator_id == creator.id,
            DirectOffer.created_at >= rules.start_of_india_day(now),
        )
    )
    if (today or 0) >= rules.DAILY_OFFERS_PER_CREATOR:
        db.rollback()
        raise DirectOfferDailyLimit(
            headers={"Retry-After": str(rules.seconds_until_tomorrow(now))}
        )

    _lock_number(db, phone_hash)
    # Asked only under the number's lock, so a "stop these" landing at the
    # same moment is either seen here or waited for.
    stopped = db.scalar(
        select(DirectOffer.id).where(
            DirectOffer.creator_id == creator.id,
            DirectOffer.recipient_phone_hash == phone_hash,
            DirectOffer.status == "stopped",
        )
    )
    if stopped is not None:
        db.rollback()
        raise DirectOfferStoppedByRecipient()
    sent_this_week = [
        rules.SentToNumber(creator_id=row[0], status=row[1], created_at=row[2])
        for row in db.execute(
            select(
                DirectOffer.creator_id, DirectOffer.status, DirectOffer.created_at
            ).where(
                DirectOffer.recipient_phone_hash == phone_hash,
                DirectOffer.created_at > now - rules.NUMBER_WINDOW,
            )
        )
    ]
    ceiling = rules.number_ceiling(sent_this_week, creator.id, now)
    if ceiling is not None:
        db.rollback()
        retry = {
            "Retry-After": str(
                rules.seconds_until_number_frees(
                    ceiling.frees_at - rules.NUMBER_WINDOW, now
                )
            )
        }
        if ceiling.which == "creator":
            raise DirectOfferCreatorNumberLimit(headers=retry)
        raise DirectOfferNumberLimit(headers=retry)

    token = rules.new_link_token()
    fields["currency"] = CURRENCY
    items = [dict(item) for item in fields.pop("deliverable_items")]
    offer = DirectOffer(
        creator_id=creator.id,
        token_hash=rules.hash_link_token(token),
        recipient_phone_hash=phone_hash,
        recipient_phone=phone,
        deliverable_items=items,
        terms_sha256=terms_sha256(fields, items),
        status="sent",
        expires_at=now + DIRECT_OFFER_LIFETIME,
        created_at=now,
        updated_at=now,
        **fields,
    )
    db.add(offer)
    db.commit()
    db.refresh(offer)
    return SentOffer(offer=offer, link_token=token)


def _lock_number(db: Session, phone_hash: str) -> None:
    """Lock one number for this transaction, by its keyed hash: taken by every
    send to it and by "stop these" at its links, after any row lock either
    holds on the creator, never before."""
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"direct-offer-number:{phone_hash}"},
    )


def _lock_creator_codes(db: Session, creator_id: uuid.UUID) -> None:
    """Lock one creator's offer codes for this transaction (D-235), so codes
    asked at their links to different numbers at once are counted one at a
    time against the day's 10. Taken after the number's lock and before any
    row lock, and only by asking for a code, so it never waits in a circle."""
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"direct-offer-codes:{creator_id}"},
    )


def _codes_for_offer(db: Session, offer_id: uuid.UUID) -> int:
    """How many codes were asked at this offer's link, in its whole life."""
    return (
        db.scalar(
            select(func.count(DirectOfferCode.id)).where(
                DirectOfferCode.direct_offer_id == offer_id
            )
        )
        or 0
    )


def _codes_today_for_creator(db: Session, creator_id: uuid.UUID, now: datetime) -> int:
    """How many codes were asked at this creator's links, to every number, in
    `now`'s Tamil Nadu day. One query, by each offer's creator."""
    return (
        db.scalar(
            select(func.count(DirectOfferCode.id))
            .join(DirectOffer, DirectOffer.id == DirectOfferCode.direct_offer_id)
            .where(
                DirectOffer.creator_id == creator_id,
                # Only a waiting offer is asked for a code, and none waits
                # past its lifetime, so only offers made since then are read,
                # never every offer the creator ever sent.
                DirectOffer.created_at
                > rules.start_of_india_day(now) - DIRECT_OFFER_LIFETIME,
                DirectOfferCode.created_at >= rules.start_of_india_day(now),
            )
        )
        or 0
    )


def list_mine(
    db: Session,
    creator: Creator,
    *,
    limit: int,
    cursor: str | None = None,
    limited_since: datetime | None = None,
) -> Slice[DirectOffer]:
    """The creator's offers, newest first, a page at a time; for a limited
    session (AU1), those sent since. One query."""
    query = select(DirectOffer).where(
        DirectOffer.creator_id == creator.id,
        began_since(DirectOffer.created_at, limited_since),
    )
    if cursor is not None:
        query = query.where(
            older_than_cursor(DirectOffer.created_at, DirectOffer.id, cursor)
        )
    rows = list(
        db.scalars(
            query.order_by(DirectOffer.created_at.desc(), DirectOffer.id.desc()).limit(
                limit + 1
            )
        ).all()
    )
    return build_slice(rows, limit, key=lambda row: (row.created_at, row.id))


def get_mine(
    db: Session,
    creator: Creator,
    offer_id: uuid.UUID,
    limited_since: datetime | None = None,
) -> DirectOffer:
    """One of the creator's own offers. Anyone else's is DirectOfferNotFound;
    so is one a limited session may not see (AU1), read or write."""
    offer = db.scalars(
        select(DirectOffer).where(
            DirectOffer.id == offer_id,
            DirectOffer.creator_id == creator.id,
            began_since(DirectOffer.created_at, limited_since),
        )
    ).first()
    if offer is None:
        raise DirectOfferNotFound()
    return offer


def _end(offer: DirectOffer, status: str, now: datetime) -> None:
    """End an offer as `status`, erasing the number and the name with it."""
    offer.status = status
    offer.ended_at = offer.ended_at or now
    offer.recipient_phone = None
    offer.brand_name = None
    offer.updated_at = now


def _forget_old_codes(db: Session, now: datetime) -> int:
    """Delete up to `JOB_BATCH` codes older than every cap's 24 hours: the
    login codes of numbers no account holds (D-207, "purge after 24 h",
    Adhi, 29 November 2026, and its addendum of 3 December 2026: whether or
    not an offer to the number still waits), and a direct offer's codes
    whoever holds the number (D-235); return how many. Run by the hourly
    job, never when an offer ends, so the caps on a number's codes hold
    exactly across a withdrawal and a new offer. The caller commits.
    """
    return login.forget_old_codes_of_unheld_numbers(db, now, limit=JOB_BATCH)


def withdraw(db: Session, offer: DirectOffer, now: datetime) -> DirectOffer:
    """Take back an offer still waiting. Locked first, so an acceptance at the
    same moment lands wholly before (and this is refused) or after (and it
    finds the offer withdrawn). The number's codes stay, counted by its
    caps, until the hourly job finds them older than 24 hours
    (`_forget_old_codes`). Raises the ended errors, and DirectOfferNotFound
    if it was deleted meanwhile."""
    _lock(db, offer)
    _ensure_waiting(db, offer, now)
    _end(offer, "withdrawn", now)
    db.commit()
    db.refresh(offer)
    return offer


def _lock(db: Session, offer: DirectOffer, *, shared: bool = False) -> None:
    """Lock the offer's row and read it again, every column: for update, or
    `shared` (FOR SHARE) where it is only read.

    Gone meanwhile (the job deleted it, or its creator's erasure did, which
    holds the creator's row an acceptance waits on) is DirectOfferNotFound,
    never a raw error. Raises DirectOfferNotFound.
    """
    found = db.scalars(
        select(DirectOffer)
        .where(DirectOffer.id == offer.id)
        .with_for_update(read=shared)
        .execution_options(populate_existing=True)
    ).first()
    if found is None:
        db.rollback()
        raise DirectOfferNotFound()


# --- the link -----------------------------------------------------------------


@dataclass(frozen=True)
class LinkView:
    offer: DirectOffer
    creator: Creator
    # The creator's profile is withheld for legal reasons (item 52).
    withheld: bool


def _find_by_token(db: Session, token: str) -> LinkView:
    """The offer a link's token opens, with its creator, while the creator's
    account stands. Anything else is DirectOfferNotFound, all alike. One query."""
    if not rules.is_link_token(token):
        raise DirectOfferNotFound()
    found = db.execute(
        select(DirectOffer, Creator, takedowns.not_withheld("creator", Creator.id))
        .join(Creator, Creator.id == DirectOffer.creator_id)
        .where(
            DirectOffer.token_hash == rules.hash_link_token(token),
            suspension.account_is_active(Creator.account_id),
        )
    ).first()
    if found is None:
        raise DirectOfferNotFound()
    return LinkView(offer=found[0], creator=found[1], withheld=not found[2])


def open_link(db: Session, token: str, now: datetime) -> LinkView:
    """What the brand sees at the link, while the offer waits.

    The first opening is noted for the creator's list, in one statement
    that only an unopened offer matches. Raises DirectOfferNotFound,
    ContentWithheld and the ended errors, so a link that no longer works says why.
    """
    view = _find_by_token(db, token)
    ensure_on()
    _ensure_waiting(db, view.offer, now)
    if view.withheld:
        # The link shows the creator to someone new, so a takedown of their
        # profile reaches it (D-104). Stopping and withdrawing stay open.
        raise ContentWithheld()
    # Only an unopened offer is written to: every later reading is the one
    # query that found it.
    if view.offer.opened_at is None:
        note_first_opening(db, view.offer.id, now)
        db.refresh(view.offer)
    return view


def note_first_opening(db: Session, offer_id: uuid.UUID, now: datetime) -> None:
    """Note when the offer was first opened, and never move it: the statement
    matches only an unopened offer, so of two first readings at once the
    earlier to commit stands. Commits."""
    db.execute(
        update(DirectOffer)
        .where(DirectOffer.id == offer_id, DirectOffer.opened_at.is_(None))
        .values(opened_at=now, updated_at=now)
    )
    db.commit()


def link_notice() -> str:
    """The notice the link page shows. Served only once it is real wording."""
    ensure_on()
    return notices.LINK_PAGE_NOTICE


@dataclass(frozen=True)
class CodeRequest:
    """What asking for the code answers: when the code expires, and the code
    to deliver, or None when nothing may be sent to that number."""

    expires_at: datetime
    to_deliver: login.PendingOtp | None


def request_code(
    db: Session, token: str, now: datetime, *, address: str | None
) -> CodeRequest:
    """A code to the offer's number, made for accepting that offer and nothing
    else, under the offer codes' own limits (D-235).

    The brand's phone is locked first, as login locks it, then the number's
    lock, the one "stop these" holds while it ends the offers: so a stop
    landing at the same moment is either seen here, and the code refused, or
    waits until the code is made. Under it, any stop from this creator to
    this number refuses the code (DirectOfferStopped), whether it ended this
    offer or only another of theirs to the number. Then the creator's codes'
    lock, so their codes to every number are counted one at a time; then the
    offer's own row, shared, read again: a withdrawal or the job's expiry
    committed since the link was read refuses the code too, and neither can
    land until the code is made (D-207).

    The limits, in the order they are asked (D-235, the outsider review's
    DM1 and DM10): 3 codes for the offer's whole life
    (DirectOfferCodesUsedUp); 10 in a Tamil Nadu day from the creator's
    offers across every number (DirectOfferCodeDailyLimit, the founders
    alarmed when the tenth is made); 3 in any 24 hours to the number from
    everyone's offers (OtpSendLimitReached, `auth.service`). None of them
    is the number's login allowance, so asking here never stops its holder
    signing in. A code refused by any limit is never counted.

    An account on the number blocked from or by the creator (item 59) is
    sent nothing, and the answer is exactly as for any other number: the
    code is still made and counted against every limit, so neither the 202,
    nor its expiry, nor a later refusal tells the creator, who holds the
    link too, that a block exists. Only its delivery is left out.

    Raises DirectOfferNotFound, the ended errors, ContentWithheld, DirectOfferStopped,
    DirectOfferCodesUsedUp, DirectOfferCodeDailyLimit, OtpSendLimitReached
    and CodesResting (the budget across every number, D-227).
    """
    view = _find_by_token(db, token)
    ensure_on()
    _ensure_waiting(db, view.offer, now)
    phone = cast("str", view.offer.recipient_phone)
    creator_id = view.offer.creator_id
    login.lock_phone(db, phone)
    _lock_number(db, view.offer.recipient_phone_hash)
    if _stopped(db, creator_id, view.offer.recipient_phone_hash):
        db.rollback()
        raise DirectOfferStopped()
    _lock_creator_codes(db, creator_id)
    _lock(db, view.offer, shared=True)
    _ensure_waiting(db, view.offer, now)
    if takedowns.is_withheld(db, "creator", creator_id):
        # Asked under the locks, so one landing meanwhile is seen (D-104).
        db.rollback()
        raise ContentWithheld()
    if _codes_for_offer(db, view.offer.id) >= rules.CODES_PER_OFFER:
        db.rollback()
        raise DirectOfferCodesUsedUp()
    today = _codes_today_for_creator(db, creator_id, now)
    if today >= rules.DAILY_CODES_PER_CREATOR:
        db.rollback()
        raise DirectOfferCodeDailyLimit(
            headers={"Retry-After": str(rules.seconds_until_tomorrow(now))}
        )
    blocked = _number_blocks_creator(db, phone, view.creator.account_id)
    # `address` is whoever opened the link, for the budget's per-network cap
    # (D-227). Refused by the number's cap or the budget, it has rolled back,
    # and nothing is recorded or counted.
    pending = login.request_offer_code(db, phone, now, address=address)
    # Recorded, and so counted, whether or not it is delivered: skipping a
    # blocked number would answer it differently once a limit is reached,
    # and so reveal the block (item 59). The record names the code, the only
    # one that can accept this offer (`accept`).
    db.add(
        DirectOfferCode(
            direct_offer_id=view.offer.id,
            otp_challenge_id=pending.challenge_id,
            created_at=now,
            updated_at=now,
        )
    )
    db.commit()
    if today + 1 == rules.DAILY_CODES_PER_CREATOR:
        # Once a day at most per creator: the code that reaches the ceiling.
        # An id only, never the number (backend.md section 9).
        logger.error("direct_offer.code_daily_limit_reached creator_id=%s", creator_id)
    return CodeRequest(
        expires_at=pending.expires_at, to_deliver=None if blocked else pending
    )


def _stopped(db: Session, creator_id: uuid.UUID, phone_hash: str) -> bool:
    """Whether the number's holder said "stop these" to this creator. Asked
    only under the number's lock."""
    return (
        db.scalar(
            select(DirectOffer.id)
            .where(
                DirectOffer.creator_id == creator_id,
                DirectOffer.recipient_phone_hash == phone_hash,
                DirectOffer.status == "stopped",
            )
            .limit(1)
        )
        is not None
    )


def _number_blocks_creator(
    db: Session, phone: str, creator_account_id: uuid.UUID
) -> bool:
    """Whether an account on this number and the creator's have blocked each
    other, either way (a block works both ways, item 59). One query."""
    return (
        db.scalar(
            select(Account.id)
            .where(
                Account.phone == phone,
                ~blocks.not_blocked(Account.id, creator_account_id),
            )
            .limit(1)
        )
        is not None
    )


def stop(db: Session, token: str, now: datetime) -> None:
    """ "Stop these": this creator may send this number nothing more.

    No account is needed: the link proves the number's holder received it.
    The offer ends as `stopped`, and so does every other offer from this
    creator still waiting at this number, each one erased to what a block
    keeps (`_stop_one`): "stop these" means all of them, not only the link
    tapped (the independent review of 27 November 2026). Allowed on a
    waiting, withdrawn or expired offer; a second tap changes nothing.
    Works whatever has become of the creator's account: it is the number's
    holder's protection, not the creator's offer. Other creators' offers to
    the number, and this creator's accepted or withdrawn ones, are
    untouched: the block is this creator's (D-189), and only a waiting
    offer is ended by it. The number's codes stay until the hourly job finds
    them older than 24 hours (`_forget_old_codes`).

    The tapped offer's creator and number are read first without a lock
    (neither ever changes), then the number's lock is taken, the one every
    send to it and every code for it takes, so a send or a code at the same
    moment either lands before the block (and a sent offer is ended by it)
    or is refused by it; then the tapped offer and the creator's other
    waiting offers to the number, in one statement, oldest id first, each
    read again under its lock, so a creator's erasure, which locks the same
    rows oldest id first, waits for the stop or the stop for it, never each
    for the other (D-207). Works while the feature is off too. Raises
    DirectOfferNotFound (gone meanwhile too) and DirectOfferAlreadyAccepted.
    """
    if not rules.is_link_token(token):
        raise DirectOfferNotFound()
    found = db.execute(
        select(
            DirectOffer.id, DirectOffer.creator_id, DirectOffer.recipient_phone_hash
        ).where(DirectOffer.token_hash == rules.hash_link_token(token))
    ).first()
    if found is None:
        raise DirectOfferNotFound()
    offer_id, creator_id, phone_hash = found
    _lock_number(db, phone_hash)
    # The tapped offer whatever its status, and every offer from its creator
    # still waiting at this number, each read again under its lock: one an
    # acceptance held and accepted meanwhile no longer matches, and stays the
    # deal it became.
    locked = db.scalars(
        select(DirectOffer)
        .where(
            or_(
                DirectOffer.id == offer_id,
                (DirectOffer.creator_id == creator_id)
                & (DirectOffer.recipient_phone_hash == phone_hash)
                & (DirectOffer.status == "sent"),
            )
        )
        .order_by(DirectOffer.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    offer = next((each for each in locked if each.id == offer_id), None)
    if offer is None:
        db.rollback()
        raise DirectOfferNotFound()
    # Never asks whether the feature is on: a number's holder can say "stop
    # these" to a link they received while it was on, whatever the switch
    # says now (the independent re-review, 19 November 2026).
    if offer.status == "accepted":
        db.rollback()
        raise DirectOfferAlreadyAccepted()
    for each in locked:
        if each.status != "stopped":
            _stop_one(each, now)
    db.commit()


def _stop_one(offer: DirectOffer, now: datetime) -> None:
    """End one offer as `stopped`. A block for good keeps only what it needs
    (D-207): its id, its creator, the number's and the link's keyed hashes,
    its status, its times and its currency. Every term, and when it was
    first opened, is erased (`ck_direct_offer_terms_erased_only_when_stopped`)."""
    _end(offer, "stopped", now)
    for column in (*TERMS_ERASED_ON_STOP, *OPTIONAL_ERASED_ON_STOP):
        setattr(offer, column, None)
    offer.deliverable_items = []


@dataclass(frozen=True)
class Acceptance:
    login: login.LoginResult
    memo: DealMemo


def accept(db: Session, token: str, fields: dict[str, Any], now: datetime) -> Acceptance:
    """The brand accepts: account, profile, hidden campaign and application,
    and the memo agreed by both, in one transaction, then signed in.

    `fields` holds `brand_name`, `email`, `date_of_birth`, `code` and
    `terms_sha256`. The code is checked first, under the phone's lock and
    caps, and only the latest code asked at this offer's link counts (D-235:
    a login code, or another offer's, accepts nothing); every refusal after it leaves the code unused. A number whose
    account and the creator have blocked each other, either way (item 59),
    is refused exactly as an expired offer is (D-207): the creator holds
    the link too, and must not learn that a block exists. Raises
    DirectOfferNotFound, the ended errors, ContentWithheld, OtpVerifyLimitReached, OtpInvalid,
    DirectOfferTermsMismatch, DueDateHasPassed, BrandAccountExists,
    DirectOfferOwnNumber, PhoneChangeWaiting, RoleMismatch, AccountSuspended,
    MustBeAnAdult, EmailTaken and BrandNameNeedsDomain (item 75).
    """
    view = _find_by_token(db, token)
    ensure_on()
    _ensure_waiting(db, view.offer, now)
    phone = cast("str", view.offer.recipient_phone)
    # The phone's lock first, as check_phone_code takes it, so the offer's
    # latest code is read under it and no code asked meanwhile is missed.
    login.lock_phone(db, phone)
    latest = db.scalar(
        select(DirectOfferCode.otp_challenge_id)
        .where(
            DirectOfferCode.direct_offer_id == view.offer.id,
            DirectOfferCode.otp_challenge_id.is_not(None),
        )
        .order_by(DirectOfferCode.created_at.desc(), DirectOfferCode.id.desc())
        .limit(1)
    )
    challenge = login.check_phone_code(
        db, phone, fields["code"], now, purpose=DIRECT_OFFER_PURPOSE, challenge_id=latest
    )

    # The creator, then the offer, each read again under its lock.
    creator = db.scalars(
        select(Creator)
        .where(
            Creator.id == view.creator.id,
            suspension.account_is_active(Creator.account_id),
        )
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    ).first()
    if creator is None:
        db.rollback()
        raise DirectOfferNotFound()
    offer = view.offer
    _lock(db, offer)
    _ensure_waiting(db, offer, now)
    if offer.recipient_phone != phone:  # pragma: no cover - ended above
        db.rollback()
        raise DirectOfferNotFound()
    if takedowns.is_withheld(db, "creator", creator.id):
        # Asked under the locks, so one landing meanwhile is seen (D-104).
        db.rollback()
        raise ContentWithheld()
    if _number_blocks_creator(db, phone, creator.account_id):
        # Answered as an offer whose days ran out, byte for byte, so the
        # creator, who holds the link and could ask, learns nothing (D-207).
        db.rollback()
        raise DirectOfferExpired()
    if fields["terms_sha256"] != offer.terms_sha256:
        db.rollback()
        raise DirectOfferTermsMismatch()
    # A waiting offer keeps every term (the model's checks).
    if cast("date", offer.content_due_on) < india_date(now):
        db.rollback()
        raise DueDateHasPassed()
    _ensure_number_may_hold_a_brand(db, phone, creator)
    if not is_adult(fields["date_of_birth"], india_date(now)):
        db.rollback()
        raise MustBeAnAdult()

    account, brand = _make_brand(db, phone, fields, now)
    memo, campaign_id = _make_deal(db, offer, creator, brand, now)
    _end(offer, "accepted", now)
    offer.deal_memo_id = memo.id
    # The creator hears as a brand does when its memo is accepted.
    notifications.record(
        db,
        account_id=creator.account_id,
        notification_type="memo_accepted",
        now=now,
        campaign_id=campaign_id,
        application_id=memo.application_id,
        details={"campaign_title": DIRECT_CAMPAIGN_TITLE},
    )
    login.spend_code(challenge, now)
    # A code proved the number just now, for a new account: trusted (AU1).
    account.last_code_login_at = now
    result = login.issue_session(db, account, uuid.uuid4(), now)
    db.commit()
    db.refresh(memo)
    return Acceptance(login=result, memo=memo)


def _ensure_number_may_hold_a_brand(db: Session, phone: str, creator: Creator) -> None:
    """Refuse a brand account on this number where login would, and more.

    A number with a brand account already makes none (D-189 makes a new
    brand, never joins one); the creator's own number never deals with
    itself (D-126); a number an account waits to move onto, an admin's, a
    suspended side's makes none, as at login.
    """
    on_number = sides.on_number(db, phone)
    if any(found.id == creator.account_id for found in on_number):
        db.rollback()
        raise DirectOfferOwnNumber()
    if any(found.role == "brand" for found in on_number):
        db.rollback()
        raise BrandAccountExists()
    if phone_changes.is_waiting_to_move(db, phone):
        db.rollback()
        raise PhoneChangeWaiting()
    if on_number:
        login.ensure_second_side_allowed(db, on_number)


def _make_brand(
    db: Session, phone: str, fields: dict[str, Any], now: datetime
) -> tuple[Account, Brand]:
    """The brand's account and profile, as login and profile creation make them.

    Adults only (D-086), checked by the caller; only the time of the
    confirmation is kept. An email another brand holds is refused by the
    database's unique key alone, as profile creation refuses it, so two
    acceptances racing for one email cannot both pass a check made before.
    Raises EmailTaken and BrandNameNeedsDomain.
    """
    account = Account(phone=phone, role="brand", adult_confirmed_at=now)
    db.add(account)
    db.flush()
    attribution.record_arrival(db, account, ARRIVAL, now)
    brand = Brand(
        account_id=account.id,
        name=fields["brand_name"],
        email=fields["email"],
        created_at=now,
        updated_at=now,
    )
    db.add(brand)
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        if constraint_name(error) == "uq_brand_email":
            raise EmailTaken() from error
        raise
    # Item 75: a name that reads as a curated brand's is held, as it is
    # from publishing a campaign; at a link no domain can be proven yet.
    brand_name_service.ensure_may_publish(db, brand.id)
    return account, brand


def _make_deal(
    db: Session, offer: DirectOffer, creator: Creator, brand: Brand, now: datetime
) -> tuple[DealMemo, uuid.UUID]:
    """The hidden campaign and application, the memo and its two sealed entries."""
    campaign = Campaign(
        brand_id=brand.id,
        title=DIRECT_CAMPAIGN_TITLE,
        description="",
        campaign_type=DIRECT_CAMPAIGN_TYPE,
        # Closed from the start: it takes no creator, so it reaches no
        # discovery, matching, alert or city figure (applying.taking_creators).
        status="closed",
        cities=[creator.city],
        niches=list(creator.niches),
        deliverables=offer.deliverables,
        created_at=now,
        updated_at=now,
    )
    db.add(campaign)
    db.flush()
    application = Application(
        campaign_id=campaign.id,
        creator_id=creator.id,
        origin=DIRECT_ORIGIN,
        status="accepted",
        quoted_amount_paise=offer.fee_amount_paise,
        status_changed_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(application)
    db.flush()
    memo = DealMemo(
        application_id=application.id,
        terms_version=TERMS_VERSION,
        status="accepted",
        sent_at=offer.created_at,
        accepted_at=now,
        created_at=now,
        updated_at=now,
        **{field: getattr(offer, field) for field in (*TERM_FIELDS, "currency")},
    )
    db.add(memo)
    db.flush()
    memos.replace_deliverables(db, memo.id, list(offer.deliverable_items), now)
    db.refresh(memo, attribute_names=["deliverable_items"])
    if record.terms_fingerprint(memo) != offer.terms_sha256:
        # The memo must hold exactly the terms the brand accepted; a drift
        # here is a bug, and nothing of it may be committed.
        db.rollback()
        raise RuntimeError("A direct offer's memo does not hold its terms")
    facts = record.terms_facts(memo)
    record.append(
        db,
        memo,
        kind="direct_offer_proposed",
        actor_role="creator",
        now=now,
        occurred_at=offer.created_at,
        facts=facts,
    )
    record.append(
        db,
        memo,
        kind="direct_offer_accepted",
        actor_role="brand",
        now=now,
        facts={**facts, "proven_by": "phone_code"},
    )
    return memo, campaign.id


# --- the job, the export and erasure ------------------------------------------


@dataclass(frozen=True)
class JobRun:
    expired: int
    deleted: int
    codes_deleted: int
    # Rows of `direct_offer_code` let go (D-235); 0 where a test builds one.
    offer_codes_deleted: int = 0


def expire_and_erase(db: Session, now: datetime) -> JobRun:
    """Empty offers whose 14 days ran out, delete those that ended without a
    deal 30 days ago, delete up to 1,000 codes once they are older than 24
    hours, login codes of numbers nobody holds and every direct offer's
    code (`_forget_old_codes`), and up
    to 1,000 rows counting an offer's codes once they are older than 24
    hours and their offer no longer waits (`_forget_old_offer_codes`).
    Commits; safe to run twice.

    An expired offer's number and name are erased in the statement that
    marks it expired. An offer an acceptance holds is skipped (SKIP
    LOCKED), and found accepted by the next run. Stopped offers stay: each
    is the block its number's holder asked for.
    """
    ran_out = db.scalars(
        select(DirectOffer.id)
        .where(DirectOffer.status == "sent", DirectOffer.expires_at <= now)
        .order_by(DirectOffer.id)
        .limit(JOB_BATCH)
        .with_for_update(skip_locked=True)
    ).all()
    if ran_out:
        db.execute(
            update(DirectOffer)
            .where(DirectOffer.id.in_(ran_out))
            .values(
                status="expired",
                ended_at=DirectOffer.expires_at,
                recipient_phone=None,
                brand_name=None,
                updated_at=now,
            )
        )
    old = db.scalars(
        select(DirectOffer.id)
        .where(
            DirectOffer.status.in_(("withdrawn", "expired")),
            DirectOffer.ended_at <= now - ENDED_OFFER_KEPT_FOR,
        )
        .order_by(DirectOffer.id)
        .limit(JOB_BATCH)
        .with_for_update(skip_locked=True)
    ).all()
    if old:
        db.execute(delete(DirectOffer).where(DirectOffer.id.in_(old)))
    codes = _forget_old_codes(db, now)
    offer_codes = _forget_old_offer_codes(db, now)
    db.commit()
    # Counts only: an offer's number or name never reaches a log line.
    logger.info(
        "direct_offers.run expired=%d deleted=%d codes_deleted=%d offer_codes_deleted=%d",
        len(ran_out),
        len(old),
        codes,
        offer_codes,
    )
    return JobRun(
        expired=len(ran_out),
        deleted=len(old),
        codes_deleted=codes,
        offer_codes_deleted=offer_codes,
    )


def _forget_old_offer_codes(db: Session, now: datetime) -> int:
    """Delete up to `JOB_BATCH` rows counting an offer's codes, oldest first,
    once older than 24 hours and their offer no longer waits (D-235); return
    how many. The caller commits.

    By then a row counts for no limit: an offer that no longer waits is
    asked for no code, so its life's 3 is moot, and a Tamil Nadu day is
    never longer than 24 hours, so the creator's day no longer includes it.
    Never sooner: a withdrawal must not hand back the day's codes. Each row
    is asked that in the one statement that deletes it; rows another
    transaction holds are skipped for the next run.
    """
    old = (
        select(DirectOfferCode.id)
        .join(DirectOffer, DirectOffer.id == DirectOfferCode.direct_offer_id)
        .where(
            DirectOfferCode.created_at <= now - OFFER_CODES_KEPT_FOR,
            DirectOffer.status != "sent",
        )
        .order_by(DirectOfferCode.created_at)
        .limit(JOB_BATCH)
        .with_for_update(of=DirectOfferCode, skip_locked=True)
        # Materialized, so it runs once and the run deletes no more than its
        # batch (the plan D-226 found deleting past its limit).
        .cte("old_offer_codes")
        .prefix_with("MATERIALIZED")
    )
    return cast(
        "CursorResult[Any]",
        db.execute(
            delete(DirectOfferCode).where(DirectOfferCode.id.in_(select(old.c.id)))
        ),
    ).rowcount


def erase_for_creator(db: Session, creator_id: uuid.UUID) -> None:
    """Delete a departing creator's offers that never became a deal (D-122),
    and the record of every code asked at any of their links (D-235).

    The erasure holds the creator's row, which every acceptance reads under
    a lock first, so none lands meanwhile. The offers are locked first,
    oldest id first, as "stop these" locks them, so the two wait one for
    the other and never each for the other (D-207); then deleted, their
    codes' records with them (ON DELETE CASCADE). The codes' records of the
    offers that became deals go too: those offers stay, their number and
    name already erased, as deal history, which a code's time is no part
    of. The numbers' codes themselves stay until the hourly job finds them
    older than 24 hours (`_forget_old_codes`). Never commits.
    """
    erased = db.scalars(
        select(DirectOffer.id)
        .where(DirectOffer.creator_id == creator_id, DirectOffer.status != "accepted")
        .order_by(DirectOffer.id)
        .with_for_update()
    ).all()
    if erased:
        db.execute(delete(DirectOffer).where(DirectOffer.id.in_(erased)))
    db.execute(
        delete(DirectOfferCode).where(
            DirectOfferCode.direct_offer_id.in_(
                select(DirectOffer.id).where(DirectOffer.creator_id == creator_id)
            )
        )
    )


def export_for_account(db: Session, account_id: uuid.UUID) -> list[ExportedSection]:
    """The creator's offers, or the brand's one that became its deal. Two queries.

    Never the number or any hash: the number is the brand's, given by the
    creator; the hashes are keys, not data about anyone.
    """
    creator_id = db.scalar(select(Creator.id).where(Creator.account_id == account_id))
    if creator_id is not None:
        query = select(DirectOffer).where(DirectOffer.creator_id == creator_id)
    else:
        query = (
            select(DirectOffer)
            .join(DealMemo, DealMemo.id == DirectOffer.deal_memo_id)
            .join(Application, Application.id == DealMemo.application_id)
            .join(Campaign, Campaign.id == Application.campaign_id)
            .join(Brand, Brand.id == Campaign.brand_id)
            .where(Brand.account_id == account_id)
        )
    offers = list(
        db.scalars(
            query.order_by(DirectOffer.created_at, DirectOffer.id).limit(
                MAX_ROWS_PER_SECTION + 1
            )
        ).all()
    )
    return [
        build_section(
            "direct_offers",
            table="direct_offer",
            purpose=(
                "Direct offers a creator sent a brand not yet on the platform "
                "(D-189): the terms, the brand's name while it waited, when it "
                "was opened and how it ended. The brand's number is never here: "
                "it is erased when an offer ends."
            ),
            objects=offers,
            fields=EXPORT_FIELDS,
        )
    ]
