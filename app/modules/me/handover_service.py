"""Handing a brand to a member, who accepts first (D-148 piece 2, D-251).

The rules:

- the owner alone offers the brand, to a live member, with a code bound to
  that member, from a login at least a week old unless they have a passkey;
- nothing changes until the member accepts, within 7 days: nobody becomes
  the owner of a brand, and of what it goes on to owe, without agreeing;
- they are shown how many deals are agreed and unfinished, and how many are
  sent and not agreed yet, since those become theirs if accepted
  later; they accept exactly that list, and if any deal on it has changed, or
  one was added, they are asked to look again;
- they choose whether the former owner stays as an admin;
- one open offer a brand; the owner may withdraw it, the member decline it,
  and it ends if the member leaves. While either is suspended or deleting
  their account it cannot be accepted;
- deals agreed until then follow the former owner until settled (D-250).

Every change takes the brand's row lock first, as every team change does, and
what was checked when the offer was made is checked again when it is accepted.
"""

import hashlib
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app.db.refusals import constraint_name
from app.modules.auth import login_age
from app.modules.auth import step_up_service as step_ups
from app.modules.auth.brand_access import BrandAccess
from app.modules.auth.models.account import Account
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.brand_team import (
    HANDOVER_OFFER_LIFETIME,
    BrandHandover,
    BrandHandoverOffer,
    BrandMember,
)
from app.modules.deal_memo import unfinished
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.record_service import terms_fingerprint
from app.modules.me.exceptions import (
    CannotOfferBrand,
    CannotTakeBrand,
    HandoverDealsChanged,
    HandoverOfferExists,
    HandoverOfferNotFound,
    OwnsABrand,
    TeamChangeNotAllowed,
)
from app.modules.me.team_service import (
    end_invites_sent_by,
    hold_member,
    live_member,
    lock_brand,
)
from app.modules.notifications import service as notifications
from app.modules.safety import block_service as blocks
from app.modules.safety import takedown_service as takedowns


@dataclass(frozen=True)
class TakingOn:
    """The unfinished deals someone taking a brand over would run."""

    agreed: int
    not_agreed_yet: int
    # Which deals they are and where each stands, as one opaque value: what
    # was accepted is what was shown, not only as many of them.
    seen: str


@dataclass(frozen=True)
class OfferToMe:
    """An offer as the member it was made to sees it."""

    offer: BrandHandoverOffer
    brand: Brand
    deals: TakingOn


def _stands(account: Account | None) -> bool:
    return account is not None and (
        account.suspended_at is None
        and account.deleted_at is None
        and account.deletion_requested_at is None
    )


def _owned_from(db: Session, brand: Brand) -> datetime | None:
    """When the brand's owner became it: the moment their membership ended by
    taking it over. None when they made it, never having been a member."""
    return db.scalar(
        select(func.max(BrandMember.removed_at)).where(
            BrandMember.brand_id == brand.id, BrandMember.account_id == brand.account_id
        )
    )


def _taking_on(memos: list[DealMemo]) -> TakingOn:
    """What a brand's unfinished deals come to. A draft was sent to nobody."""
    sent = [memo for memo in memos if memo.status != "draft"]
    agreed = sum(1 for memo in sent if memo.accepted_at is not None)
    # With its terms: a fee raised and sent again is not the deal they saw.
    each = sorted(
        f"{memo.id}:{memo.accepted_at is not None}:{terms_fingerprint(memo)}"
        for memo in sent
    )
    digest = hashlib.sha256("\n".join(each).encode()).hexdigest()
    return TakingOn(agreed, len(sent) - agreed, digest)


def unsettled_deals(db: Session, access: BrandAccess, now: datetime) -> int:
    """How many deals would stay with the owner if they handed the brand over:
    those agreed since it became theirs and not finished. Anyone on the team
    may read it, as they may the deals it counts (D-148)."""
    brand = access.brand
    since = _owned_from(db, brand)
    return sum(
        1
        for memo in unfinished.unfinished_by_brand(db, now, {brand.id})[brand.id]
        if memo.accepted_at is not None and (since is None or memo.accepted_at > since)
    )


def _unanswered(brand_id: uuid.UUID):  # type: ignore[no-untyped-def]
    return select(BrandHandoverOffer).where(
        BrandHandoverOffer.brand_id == brand_id,
        BrandHandoverOffer.accepted_at.is_(None),
        BrandHandoverOffer.declined_at.is_(None),
        BrandHandoverOffer.withdrawn_at.is_(None),
    )


def _open_offer(db: Session, brand: Brand, now: datetime) -> BrandHandoverOffer | None:
    """The brand's open offer, by its present owner to someone still a member."""
    return db.scalars(
        _unanswered(brand.id)
        .join(BrandMember, BrandMember.id == BrandHandoverOffer.member_id)
        .where(
            BrandMember.removed_at.is_(None),
            BrandHandoverOffer.offered_by_account_id == brand.account_id,
            BrandHandoverOffer.expires_at > now,
        )
        .execution_options(populate_existing=True)
    ).first()


def open_offer(
    db: Session, access: BrandAccess, now: datetime
) -> BrandHandoverOffer | None:
    """The offer waiting for an answer, for anyone on the team."""
    return _open_offer(db, access.brand, now)


def offer(
    db: Session,
    access: BrandAccess,
    owner: Account,
    member_id: uuid.UUID,
    your_first_name: str,
    step_up_code: str | None,
    authenticated_at: datetime | None,
    now: datetime,
) -> BrandHandoverOffer:
    """Offer the brand to a live member, who is told. Commits.

    The owner's alone, from a login at least a week old unless they have a
    passkey (D-109: a SIM swapper's login never is), with a code bound to
    exactly that member. Raises TeamChangeNotAllowed, TeamMemberNotFound,
    LoginTooRecent, CannotOfferBrand, HandoverOfferExists, OwnsABrand,
    CannotTakeBrand, and what step_up_service.consume raises.
    """
    if access.role != "owner":
        raise TeamChangeNotAllowed()
    # Not found before a code is spent on it.
    live_member(db, access.brand.id, member_id)
    login_age.ensure_established_unless_passkey(db, owner.id, authenticated_at, now)
    step_ups.consume(
        db, owner, "change_team", f"ownership:{member_id}", step_up_code, now
    )
    brand = lock_brand(db, access.brand.id)
    if brand.account_id != owner.id:
        raise TeamChangeNotAllowed()
    # Theirs could not be accepted: the hand-over needs both accounts to stand.
    if not _stands(db.get(Account, owner.id, populate_existing=True)):
        raise CannotOfferBrand()
    member = hold_member(db, brand.id, member_id)
    if _open_offer(db, brand, now) is not None:
        raise HandoverOfferExists()
    if not _stands(db.get(Account, member.account_id)):
        raise CannotTakeBrand()
    if db.scalar(select(Brand.id).where(Brand.account_id == member.account_id)):
        raise OwnsABrand()
    # One that lapsed, or whose member left, makes room for the new one.
    for ended in db.scalars(_unanswered(brand.id)):
        ended.withdrawn_at = min(now, ended.expires_at)
        ended.updated_at = now
    db.flush()
    made = BrandHandoverOffer(
        brand_id=brand.id,
        member_id=member.id,
        offered_by_account_id=owner.id,
        first_name=your_first_name,
        expires_at=now + HANDOVER_OFFER_LIFETIME,
        created_at=now,
        updated_at=now,
    )
    db.add(made)
    notifications.record(
        db,
        account_id=member.account_id,
        notification_type="brand_offer_received",
        now=now,
        details={"brand_name": brand.name},
    )
    db.commit()
    return made


def withdraw(db: Session, access: BrandAccess, owner: Account, now: datetime) -> None:
    """Take the open offer back. Commits. No code: it only stops a change.
    Raises TeamChangeNotAllowed, HandoverOfferNotFound."""
    if access.role != "owner":
        raise TeamChangeNotAllowed()
    brand = lock_brand(db, access.brand.id)
    # Handed over a moment ago, the open offer would be the new owner's.
    if brand.account_id != owner.id:
        raise TeamChangeNotAllowed()
    found = _open_offer(db, brand, now)
    if found is None:
        raise HandoverOfferNotFound()
    found.withdrawn_at = now
    found.updated_at = now
    db.commit()


def offers_to(db: Session, account: Account, now: datetime) -> list[OfferToMe]:
    """The open offers made to this account, oldest first. One a brand they
    belong to at most, so the list is short."""
    giver = aliased(Account)
    rows = db.execute(
        select(BrandHandoverOffer, Brand)
        .join(BrandMember, BrandMember.id == BrandHandoverOffer.member_id)
        .join(Brand, Brand.id == BrandHandoverOffer.brand_id)
        .join(giver, giver.id == Brand.account_id)
        .where(
            BrandMember.account_id == account.id,
            BrandMember.removed_at.is_(None),
            BrandHandoverOffer.accepted_at.is_(None),
            BrandHandoverOffer.declined_at.is_(None),
            BrandHandoverOffer.withdrawn_at.is_(None),
            BrandHandoverOffer.expires_at > now,
            BrandHandoverOffer.offered_by_account_id == Brand.account_id,
            giver.suspended_at.is_(None),
            giver.deletion_requested_at.is_(None),
        )
        .order_by(BrandHandoverOffer.created_at, BrandHandoverOffer.id)
    ).all()
    deals = unfinished.unfinished_by_brand(db, now, {brand.id for _, brand in rows})
    return [OfferToMe(found, brand, _taking_on(deals[brand.id])) for found, brand in rows]


def _my_offer(
    db: Session, account: Account, offer_id: uuid.UUID, now: datetime
) -> tuple[BrandHandoverOffer, Brand, BrandMember]:
    """The open offer made to this account, its brand locked. Raises
    HandoverOfferNotFound."""
    brand_id = db.scalar(
        select(BrandHandoverOffer.brand_id).where(BrandHandoverOffer.id == offer_id)
    )
    if brand_id is None:
        raise HandoverOfferNotFound()
    brand = lock_brand(db, brand_id)
    found = _open_offer(db, brand, now)
    if found is None or found.id != offer_id:
        raise HandoverOfferNotFound()
    member = live_member(db, brand.id, found.member_id)
    if member.account_id != account.id:
        raise HandoverOfferNotFound()
    return found, brand, member


def decline(db: Session, account: Account, offer_id: uuid.UUID, now: datetime) -> None:
    """Say no; the owner is told. Commits. Raises HandoverOfferNotFound."""
    found, brand, member = _my_offer(db, account, offer_id, now)
    found.declined_at = now
    found.updated_at = now
    notifications.record(
        db,
        account_id=brand.account_id,
        notification_type="brand_offer_declined",
        now=now,
        details={"brand_name": brand.name, "member_id": str(member.id)},
    )
    db.commit()


def accept(
    db: Session,
    account: Account,
    offer_id: uuid.UUID,
    seen: str,
    keep_former_owner: bool,
    now: datetime,
) -> BrandAccess:
    """Take the brand over. Commits, all of it or none.

    The new owner must own no brand (an account owns one at most), and both
    accounts must stand: a suspended or departing owner would close the brand
    to everyone. The brand's blocks and takedowns move with it, since each is
    read through its owner's account. The former owner is told, by a notice
    nobody can mute, and so is every creator with a deal still unfinished with
    the brand (D-151). The hand-over is kept, so the deals agreed while the
    brand was theirs follow the former owner until settled (D-250). Returns
    the new owner's access. Raises HandoverOfferNotFound, HandoverDealsChanged,
    OwnsABrand, CannotTakeBrand.
    """
    found, brand, member = _my_offer(db, account, offer_id, now)
    # Under a lock a deletion request or a suspension waits on, and read
    # afresh, in one order: one committed a moment ago is seen, one asked now
    # waits.
    accounts = {
        row.id: row
        for row in db.scalars(
            select(Account)
            .where(Account.id.in_({account.id, brand.account_id}))
            .order_by(Account.id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
    }
    former_id = brand.account_id
    if not _stands(accounts.get(former_id)):
        raise HandoverOfferNotFound()
    if not _stands(accounts.get(account.id)):
        raise CannotTakeBrand()
    # Held still first, or one could be edited, sent or accepted after the look.
    unfinished.hold_deals(db, brand.id)
    waiting = unfinished.unfinished_by_brand(db, now, {brand.id})[brand.id]
    if _taking_on(waiting).seen != seen:
        raise HandoverDealsChanged()
    owned_from = _owned_from(db, brand)
    found.accepted_at = now
    found.updated_at = now
    member.removed_at = now
    member.updated_at = now
    db.flush()
    brand.account_id = account.id
    brand.updated_at = now
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        # They own a brand already, or took one a moment ago: the unique index
        # on brand.account_id is the one check, so a race cannot slip past it.
        if constraint_name(exc) == "uq_brand_account_id":
            raise OwnsABrand() from exc
        raise
    if keep_former_owner:
        db.add(
            BrandMember(
                brand_id=brand.id,
                account_id=former_id,
                role="admin",
                first_name=found.first_name,
                invited_by_account_id=account.id,
                created_at=now,
                updated_at=now,
            )
        )
    # What keeps the debts of this brand's deals with the person who agreed
    # them, on whatever brand they have next (D-250).
    db.add(
        BrandHandover(
            brand_id=brand.id,
            former_owner_account_id=former_id,
            owned_from=owned_from,
            created_at=now,
            updated_at=now,
        )
    )
    end_invites_sent_by(db, brand.id, former_id, now)
    blocks.move_brand_blocks(db, former_id, account.id, now)
    takedowns.move_owner(db, former_id, account.id, now)
    db.flush()
    _tell(db, brand, member, former_id, keep_former_owner, now)
    db.commit()
    return BrandAccess(brand, "owner", None)


def _tell(
    db: Session,
    brand: Brand,
    member: BrandMember,
    former_id: uuid.UUID,
    kept: bool,
    now: datetime,
) -> None:
    """Both sides, and every creator with a deal unfinished with the brand."""
    changed: list[tuple[uuid.UUID, str, dict[str, str]]] = [
        (member.account_id, "team_role_changed", {"role": "owner"}),
        (former_id, "team_role_changed", {"role": "admin"})
        if kept
        else (former_id, "team_removed", {"reason": "handed_over"}),
    ]
    for account_id, notification_type, more in changed:
        notifications.record(
            db,
            account_id=account_id,
            notification_type=notification_type,
            now=now,
            details={"brand_name": brand.name, **more},
        )
    notifications.record_many(
        db,
        notification_type="brand_changed_hands",
        now=now,
        to=[
            (
                creator_account,
                {
                    "brand_id": str(brand.id),
                    "brand_name": brand.name,
                    "unfinished_deals": open_deals,
                    # The name is read from it when the notice is (D-150).
                    notifications.NEW_OWNER_MEMBER: str(member.id),
                },
            )
            for creator_account, open_deals in unfinished.creators_waiting_on(
                db, now, brand.id
            ).items()
        ],
    )
