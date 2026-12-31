"""Campaign rules (D-016). One service call is one unit of work.

Status flow:

    draft ──publish──> open ──close──> closed
      │                  │
      └────cancel────────┴──> cancelled

Nothing reopens a closed or cancelled campaign; posting again means a new
campaign, so a creator's application history always points at what they saw.
"""

import uuid
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import Select, delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import india_date
from app.core.export import (
    MAX_ROWS_PER_SECTION,
    ExportedSection,
    allow,
    build_section,
)
from app.core.pagination import Slice, build_slice, older_than_cursor
from app.modules.auth import brand_access, sides
from app.modules.auth.models.account import Account
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.creator import Creator
from app.modules.auth.return_seal import began_since, is_sealed
from app.modules.auth.suspension import brand_is_active, brand_is_unavailable
from app.modules.campaigns import alert_service, applying
from app.modules.campaigns import offer_service as offers
from app.modules.campaigns.budget import budget_problem
from app.modules.campaigns.deliverable_models import CampaignDeliverable
from app.modules.campaigns.exceptions import (
    AlreadyApplied,
    ApplicationsClosed,
    ApplicationStatusConflict,
    CampaignBudgetInvalid,
    CampaignNotEditable,
    CampaignNotFound,
    CampaignNotOpen,
    CampaignStatusConflict,
    ClosingDatePassed,
    ClosingDateTooFar,
    CreatorProfileRequired,
    FieldNotEditableNow,
    InvitationPending,
    OfferOpen,
)
from app.modules.campaigns.models import (
    DIRECT_CAMPAIGN_TYPE,
    DIRECT_ORIGIN,
    Application,
    Campaign,
)
from app.modules.notifications import service as notifications
from app.modules.profiles import brand_domain_service as brand_domains
from app.modules.profiles import brand_name_service
from app.modules.profiles.schemas import (
    BrandNameFlagRead,
    VerifiedDomainRead,
    to_brand_name_flag_read,
    to_verified_domain_read,
)
from app.modules.safety.blocks import blocked_between, not_blocked_with_brand
from app.modules.safety.exceptions import ContentWithheld, OwnContentWithheld
from app.modules.safety.takedowns import (
    campaign_is_withheld,
    campaign_not_withheld,
    is_withheld,
)

# Tables this module answers for in a data export (see
# tests/modules/me/test_export_api.py, which fails if one is missed).
CAMPAIGN_DELIVERABLE_EXPORT_FIELDS = allow(
    "id",
    "campaign_id",
    "position",
    "platform",
    "format",
    "quantity",
    "note",
    "created_at",
    "updated_at",
)
EXPORTED_TABLES = frozenset({"campaign", "campaign_deliverable", "application"})

CAMPAIGN_EXPORT_FIELDS = allow(
    "id",
    "title",
    "description",
    "campaign_type",
    "budget_min_paise",
    "budget_max_paise",
    "currency",
    "cities",
    "niches",
    "deliverables",
    "applications_close_on",
    "status",
    "created_at",
    "updated_at",
)

APPLICATION_EXPORT_FIELDS = allow(
    "id",
    "campaign_id",
    "origin",
    "pitch",
    "invitation_note",
    "repeat_of_application_id",
    "quoted_amount_paise",
    "status",
    "rejection_reason",
    "rejection_note",
    "decline_reason",
    "status_changed_at",
    "first_answered_at",
    "created_at",
    "updated_at",
)

# What each status allows next. Empty means the campaign is finished.
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"open", "cancelled"}),
    "open": frozenset({"closed", "cancelled"}),
    "closed": frozenset(),
    "cancelled": frozenset(),
}
# Once creators can apply, the deal on offer must not change under them.
EDITABLE_WHILE_OPEN = frozenset(
    {"description", "deliverables", "deliverable_items", "applications_close_on"}
)


def get_visible_campaign(
    db: Session,
    campaign_id: uuid.UUID,
    account: Account,
    limited_since: datetime | None = None,
) -> Campaign:
    """A campaign this account may read: its brand's owner and team (D-148)
    see it in any status, everyone else only while it is open and not
    withheld (item 52).

    Raises CampaignNotFound for another brand's campaign that is not open,
    never 403, so drafts stay private; for one whose brand is suspended,
    which leaves discovery too (D-061); and across a block, either way, as
    discovery does (D-175, audit C10). ContentWithheld (451) for an open one
    withheld by a takedown, of it or of its brand.

    A limited session (AU1) reads one begun before it as a stranger to its
    brand, whoever's it is: an open one, which discovery lists too, and no
    other. So the answer never says which are the owner's.
    """
    # Suspension and blocks are worked out in the campaign's own query, so
    # an open campaign, the common case, still costs no query for them.
    found = db.execute(
        select(
            Campaign,
            brand_is_active(Campaign.brand_id),
            not_blocked_with_brand(account.id, Campaign.brand_id),
        ).where(Campaign.id == campaign_id)
    ).first()
    if found is None:
        raise CampaignNotFound()
    campaign, brand_active, not_blocked = found
    if campaign.campaign_type == DIRECT_CAMPAIGN_TYPE:
        # A direct offer's hidden campaign (D-189) is nobody's to read as a
        # campaign, its own brand's included: its deal has its own routes.
        raise CampaignNotFound()
    withheld = campaign_is_withheld(db, campaign.id, campaign.brand_id)
    hidden = campaign.status != "open" or not brand_active or not not_blocked
    # Only now asked whether the reader is of the brand: an open campaign,
    # the common case, costs no query for it.
    if (hidden or withheld) and (
        is_sealed(campaign.created_at, limited_since)
        or brand_access.role_in(
            db, account, campaign.brand_id, own_only=limited_since is not None
        )
        is None
    ):
        if hidden:
            raise CampaignNotFound()
        raise ContentWithheld()
    return campaign


def verified_domains_for(
    db: Session, campaigns: list[Campaign]
) -> dict[uuid.UUID, VerifiedDomainRead]:
    """Each brand's verified domain (item 74), by brand id, for these campaigns.

    One query however many campaigns: the page's brands, at once.
    """
    found = brand_domains.verified_for_brands(db, {c.brand_id for c in campaigns})
    return {brand_id: to_verified_domain_read(row) for brand_id, row in found.items()}


def brand_names_and_flags_for(
    db: Session, campaigns: list[Campaign]
) -> tuple[dict[uuid.UUID, str], dict[uuid.UUID, BrandNameFlagRead]]:
    """Each brand's name, and each flagged brand's look-alike warning (item 75),
    for these campaigns, by brand id.

    One query however many campaigns (`brand_name_service.names_and_flags_for`).
    """
    names, found = brand_name_service.names_and_flags_for(
        db, {c.brand_id for c in campaigns}
    )
    return names, {
        brand_id: to_brand_name_flag_read(flag) for brand_id, flag in found.items()
    }


# A year, as availability allows (C9): anything further is a mistyped year.
FURTHEST_CLOSING_DATE = timedelta(days=365)


def _ensure_closing_date_ahead(db: Session, close_on: date | None, now: datetime) -> None:
    """Refuse a closing date before today in Tamil Nadu (Adhi, 11 November:
    the same rule availability uses), or more than a year ahead. Today itself
    is allowed: applying is open until its midnight.

    Raises ClosingDatePassed or ClosingDateTooFar, rolled back first so no
    lock is held while the error is answered.
    """
    if close_on is None:
        return
    today = india_date(now)
    if close_on < today:
        db.rollback()
        raise ClosingDatePassed()
    if close_on > today + FURTHEST_CLOSING_DATE:
        db.rollback()
        raise ClosingDateTooFar()


def create_campaign(
    db: Session, brand: Brand, fields: dict[str, Any], now: datetime
) -> Campaign:
    """Create a campaign as a draft. Only publishing makes it visible.

    Raises ClosingDatePassed for a closing date already past (D-180).
    """
    _ensure_closing_date_ahead(db, fields.get("applications_close_on"), now)
    items = fields.pop("deliverable_items", None) or []
    campaign = Campaign(
        brand_id=brand.id,
        status="draft",
        created_at=now,
        updated_at=now,
        **fields,
    )
    db.add(campaign)
    db.flush()
    replace_deliverables(db, campaign.id, items, now)
    db.commit()
    db.refresh(campaign)
    return campaign


def update_campaign(
    db: Session, campaign: Campaign, changes: dict[str, Any], now: datetime
) -> Campaign:
    """Change a campaign the brand owns.

    A draft can be changed completely. An open campaign only allows the fields
    in EDITABLE_WHILE_OPEN. A closed or cancelled campaign allows nothing.
    Raises CampaignNotEditable, FieldNotEditableNow and CampaignBudgetInvalid.
    """
    # Locked and read again before any check, as change_status does: two
    # changes at once, each fine alone, both passed the checks on the same
    # old row and together broke the budget's CHECK, a 500; and a change
    # racing a publish could edit a field an open campaign keeps (audit C10).
    db.refresh(campaign, with_for_update=True)
    if campaign.status in ("closed", "cancelled"):
        db.rollback()
        raise CampaignNotEditable()
    if campaign.status == "open":
        blocked = set(changes) - EDITABLE_WHILE_OPEN
        if blocked:
            db.rollback()
            raise FieldNotEditableNow(
                f"Cannot change {', '.join(sorted(blocked))} while the campaign is open."
            )

    # Only a date that changes is checked: a form that sends the whole
    # campaign back, its passed date unchanged, is not refused for it (the
    # independent review of audit C11).
    if changes.get("applications_close_on", campaign.applications_close_on) != (
        campaign.applications_close_on
    ):
        _ensure_closing_date_ahead(db, changes["applications_close_on"], now)
    items = changes.pop("deliverable_items", None)
    after = {
        name: changes.get(name, getattr(campaign, name))
        for name in ("campaign_type", "budget_min_paise", "budget_max_paise")
    }
    problem = budget_problem(
        after["campaign_type"], after["budget_min_paise"], after["budget_max_paise"]
    )
    if problem is not None:
        # Else the database's CHECK refused it, answered 500 (audit C6).
        db.rollback()
        raise CampaignBudgetInvalid(*problem)
    for field, value in changes.items():
        setattr(campaign, field, value)
    if items is not None:
        replace_deliverables(db, campaign.id, items, now)
    campaign.updated_at = now
    db.commit()
    db.refresh(campaign)
    return campaign


def replace_deliverables(
    db: Session, campaign_id: uuid.UUID, items: list[dict[str, Any]], now: datetime
) -> None:
    """The campaign's list of deliverables, replaced whole (item 26, D-127). Never commits."""
    db.execute(
        delete(CampaignDeliverable).where(CampaignDeliverable.campaign_id == campaign_id)
    )
    db.flush()
    db.add_all(
        CampaignDeliverable(
            campaign_id=campaign_id,
            position=position,
            created_at=now,
            updated_at=now,
            **item,
        )
        for position, item in enumerate(items)
    )
    db.flush()


def change_status(
    db: Session, campaign: Campaign, new_status: str, now: datetime
) -> Campaign:
    """Move a campaign to `new_status`, or raise CampaignStatusConflict."""
    # Locked and read again before the check: two moves at once would both
    # pass it, and the last write would silently win (review audit, 4 Oct).
    db.refresh(campaign, attribute_names=["status"], with_for_update=True)
    if new_status not in ALLOWED_TRANSITIONS[campaign.status]:
        db.rollback()
        raise CampaignStatusConflict(
            f"A {campaign.status} campaign cannot become {new_status}."
        )
    if new_status == "open":
        # Publishing a campaign nobody could join would alert creators to it
        # (D-180).
        _ensure_closing_date_ahead(db, campaign.applications_close_on, now)
        # A name that looks like a curated brand's publishes nothing until
        # the brand verifies that brand's domain (item 75, option B).
        brand_name_service.ensure_may_publish(db, campaign.brand_id)
        # Its alerts are due, in this same transaction (item 43, D-130).
        alert_service.queue(db, campaign, now)
    campaign.status = new_status
    campaign.updated_at = now
    db.commit()
    db.refresh(campaign)
    return campaign


def _paginate(
    db: Session, query: Select[Campaign], limit: int, cursor: str | None
) -> Slice[Campaign]:
    """Newest first, one row past the limit to know whether more exist."""
    if cursor is not None:
        query = query.where(older_than_cursor(Campaign.created_at, Campaign.id, cursor))
    rows = list(
        db.scalars(
            query.order_by(Campaign.created_at.desc(), Campaign.id.desc()).limit(
                limit + 1
            )
        ).all()
    )
    return build_slice(rows, limit, key=lambda row: (row.created_at, row.id))


def list_brand_campaigns(
    db: Session,
    brand: Brand,
    *,
    limit: int,
    cursor: str | None = None,
    status: str | None = None,
    limited_since: datetime | None = None,
) -> Slice[Campaign]:
    """A brand's own campaigns, in every status; never a direct offer's hidden one."""
    query = select(Campaign).where(
        Campaign.brand_id == brand.id,
        Campaign.campaign_type != DIRECT_CAMPAIGN_TYPE,
        began_since(Campaign.created_at, limited_since),
    )
    if status is not None:
        query = query.where(Campaign.status == status)
    return _paginate(db, query, limit, cursor)


def discover_campaigns(
    db: Session,
    *,
    limit: int,
    cursor: str | None = None,
    city: str | None = None,
    niche: str | None = None,
    campaign_type: str | None = None,
    min_budget_paise: int | None = None,
    today: date,
    viewer_account_id: uuid.UUID | None = None,
) -> Slice[Campaign]:
    """Campaigns a creator can join on `today` (a Tamil Nadu date), with
    optional filters: none past its closing day is shown to someone who could
    no longer apply to it (`applying`, D-180).
    """
    query = select(Campaign).where(
        applying.taking_creators(today),
        # A suspended brand's campaigns leave discovery (D-061).
        brand_is_active(Campaign.brand_id),
        # So does one withheld, or whose brand is (item 52).
        campaign_not_withheld(Campaign.id, Campaign.brand_id),
    )
    if viewer_account_id is not None:
        # So do those of a brand either side has blocked (item 59).
        query = query.where(not_blocked_with_brand(viewer_account_id, Campaign.brand_id))
    if city is not None:
        query = query.where(Campaign.cities.any_() == city)
    if niche is not None:
        query = query.where(Campaign.niches.any_() == niche)
    if campaign_type is not None:
        query = query.where(Campaign.campaign_type == campaign_type)
    if min_budget_paise is not None:
        # "Pays at least this much": the top of the range must reach it.
        query = query.where(Campaign.budget_max_paise >= min_budget_paise)
    return _paginate(db, query, limit, cursor)


# --- applications --------------------------------------------------------
#
# Status flow:
#
#     submitted ──shortlist──> shortlisted ──accept──> accepted
#         │  │                   │  │
#         │  └────reject─────────┘  └────reject───────> rejected
#         └────withdraw────────────────withdraw───────> withdrawn
#
# The brand shortlists, accepts and rejects; the creator withdraws.
#
# And for an invitation (D-084):
#
#     invited ──accept (creator)──> accepted
#        │ └───decline (creator)──> declined
#        └─────withdraw (brand)───> withdrawn
#
# "Withdrawn" means whoever started it took it back. Accepted, rejected,
# declined and withdrawn are final: a new attempt means a new campaign.
#
# Who may make each move matters, not only where it leads: a creator answers
# an invitation by declining it, never by withdrawing the brand's offer.
BRAND_MOVES: dict[str, frozenset[str]] = {
    "submitted": frozenset({"shortlisted", "rejected"}),
    "shortlisted": frozenset({"accepted", "rejected"}),
    "invited": frozenset({"withdrawn"}),
}
CREATOR_MOVES: dict[str, frozenset[str]] = {
    "submitted": frozenset({"withdrawn"}),
    "shortlisted": frozenset({"withdrawn"}),
    "invited": frozenset({"accepted", "declined"}),
}
APPLICATION_MOVES: dict[str, dict[str, frozenset[str]]] = {
    "brand": BRAND_MOVES,
    "creator": CREATOR_MOVES,
}


def get_creator_for_account(db: Session, account_id: uuid.UUID) -> Creator:
    """The creator profile of a signed-in creator account."""
    creator = db.scalars(select(Creator).where(Creator.account_id == account_id)).first()
    if creator is None:
        raise CreatorProfileRequired()
    return creator


def _brand_account_id(db: Session, campaign: Campaign) -> uuid.UUID | None:
    """The account behind a campaign's brand, to notify it."""
    return db.scalar(select(Brand.account_id).where(Brand.id == campaign.brand_id))


def _creator_account_id(db: Session, application: Application) -> uuid.UUID | None:
    return db.scalar(
        select(Creator.account_id).where(Creator.id == application.creator_id)
    )


# Which move tells whom, keyed by (who moved, the new status). The other
# side always hears (D-023, D-084).
STATUS_NOTIFICATIONS: dict[tuple[str, str], tuple[str, str]] = {
    ("brand", "shortlisted"): ("creator", "application_shortlisted"),
    ("brand", "accepted"): ("creator", "application_accepted"),
    ("brand", "rejected"): ("creator", "application_rejected"),
    ("brand", "withdrawn"): ("creator", "invitation_withdrawn"),
    ("creator", "withdrawn"): ("brand", "application_withdrawn"),
    ("creator", "accepted"): ("brand", "invitation_accepted"),
    ("creator", "declined"): ("brand", "invitation_declined"),
}


def apply_to_campaign(
    db: Session,
    campaign_id: uuid.UUID,
    creator: Creator,
    fields: dict[str, Any],
    now: datetime,
) -> Application:
    """Apply to an open campaign.

    Raises CampaignNotFound (unknown or not open to this creator),
    ApplicationsClosed (past the closing date), AlreadyApplied,
    ContentWithheld (the campaign or its brand is withheld) and
    OwnContentWithheld (the creator's own profile is: item 52).
    """
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        db.rollback()
        raise CampaignNotFound()
    # Shared, and read again, before any check (audit C11): a close waits
    # for this application, or it for the close. The foreign key's own lock
    # comes only at the insert, after the checks, too late to protect them.
    applying.lock_for_joining(db, campaign)
    if campaign.status != "open" or brand_is_unavailable(db, campaign.brand_id):
        # A suspended brand's campaign cannot be applied to, even by its id.
        db.rollback()
        raise CampaignNotOpen()
    brand_account_id = _brand_account_id(db, campaign)
    if brand_account_id is not None and (
        blocked_between(db, creator.account_id, brand_account_id)
        # One person's two sides on one number never deal (D-126).
        or sides.same_person(db, creator.account_id, brand_account_id)
    ):
        # Blocked either way (item 59): it reads as not found, so the block
        # is never revealed.
        db.rollback()
        raise CampaignNotFound()
    # Withheld (item 52): nothing new reaches a withheld item, or comes from one.
    if campaign_is_withheld(db, campaign.id, campaign.brand_id):
        db.rollback()
        raise ContentWithheld()
    if is_withheld(db, "creator", creator.id):
        db.rollback()
        raise OwnContentWithheld()
    if not applying.applications_open(
        campaign.status, campaign.applications_close_on, now
    ):
        db.rollback()
        raise ApplicationsClosed()

    application = Application(
        campaign_id=campaign.id,
        creator_id=creator.id,
        status="submitted",
        status_changed_at=now,
        created_at=now,
        updated_at=now,
        **fields,
    )
    db.add(application)
    try:
        # Flush here so the notification can reference the new row; a second
        # application from the same creator fails on the unique rule now.
        db.flush()
    except IntegrityError as error:
        db.rollback()
        if "uq_application_campaign_creator" not in str(error):
            raise
        waiting = db.scalar(
            select(Application.status).where(
                Application.campaign_id == campaign.id,
                Application.creator_id == creator.id,
            )
        )
        if waiting == "invited":
            raise InvitationPending() from error
        raise AlreadyApplied() from error

    brand_account_id = _brand_account_id(db, campaign)
    if brand_account_id is not None:
        notifications.record(
            db,
            account_id=brand_account_id,
            notification_type="application_received",
            now=now,
            campaign_id=campaign.id,
            application_id=application.id,
            details={"campaign_title": campaign.title, "creator_handle": creator.handle},
        )
    db.commit()
    db.refresh(application)
    return application


def change_application_status(
    db: Session,
    application: Application,
    new_status: str,
    now: datetime,
    *,
    actor: str,
    rejection_reason: str | None = None,
    rejection_note: str | None = None,
    decline_reason: str | None = None,
) -> Application:
    """Move an application on as `actor` ("brand" or "creator"), and commit.

    Raises ApplicationStatusConflict, and CampaignNotOpen when a creator
    accepts an invitation to a campaign that is no longer open.
    """
    move_application(
        db,
        application,
        new_status,
        now,
        actor=actor,
        rejection_reason=rejection_reason,
        rejection_note=rejection_note,
        decline_reason=decline_reason,
    )
    db.commit()
    db.refresh(application)
    return application


def move_application(
    db: Session,
    application: Application,
    new_status: str,
    now: datetime,
    *,
    actor: str,
    rejection_reason: str | None = None,
    rejection_note: str | None = None,
    decline_reason: str | None = None,
) -> Campaign:
    """The move itself, without committing, for a caller with more to write.

    Returns the application's campaign. Accepting an invitation needs the
    campaign still open, its brand not suspended and neither of them nor the
    creator withheld (item 52), checked under the application's lock: an
    invitation outlives none of them.
    """
    campaign = db.get_one(Campaign, application.campaign_id)
    joining = (actor, new_status) == ("creator", "accepted")
    if joining:
        # Joining, as applying is: the campaign share-locked before the
        # application, the order an account's erasure takes them in
        # (`departure_service.lock_for_brand`), so the two never deadlock
        # (D-180; the independent review of audit C11).
        applying.lock_for_joining(db, campaign)
    # Locked and read again before the check: two moves at once would both
    # pass it, and the last write would silently win (review audit, 4 Oct).
    db.refresh(
        application,
        attribute_names=["status", "first_answered_at"],
        with_for_update=True,
    )
    if new_status not in APPLICATION_MOVES[actor].get(application.status, frozenset()):
        db.rollback()
        raise ApplicationStatusConflict(
            f"A {application.status} application cannot become {new_status}."
        )
    if joining:
        # Before the closing day ends (Adhi, 11 November: the date closes
        # everything).
        if campaign.status != "open" or brand_is_unavailable(db, campaign.brand_id):
            db.rollback()
            raise CampaignNotOpen()
        if not applying.applications_open(
            campaign.status, campaign.applications_close_on, now
        ):
            db.rollback()
            raise ApplicationsClosed()
    # Withheld (item 52): no move towards a new deal, by either side. Saying
    # no (rejecting, declining, withdrawing) stays open to both.
    if (actor, new_status) == ("creator", "accepted"):
        if campaign_is_withheld(db, campaign.id, campaign.brand_id):
            db.rollback()
            raise ContentWithheld()
        if is_withheld(db, "creator", application.creator_id):
            db.rollback()
            raise OwnContentWithheld()
    if actor == "brand" and new_status in {"shortlisted", "accepted"}:
        if campaign_is_withheld(db, campaign.id, campaign.brand_id):
            db.rollback()
            raise OwnContentWithheld()
        if is_withheld(db, "creator", application.creator_id):
            db.rollback()
            raise ContentWithheld()
    # A counter-offer (item 44, D-123): the figure is settled before the deal
    # moves on, so nobody can say afterwards which price was agreed; saying
    # no ends the open offer with the application.
    if new_status == "accepted" and offers.has_open(db, application.id):
        db.rollback()
        raise OfferOpen()
    if new_status in {"rejected", "withdrawn", "declined"}:
        offers.close_open(db, [application.id], actor, now)
    application.status = new_status
    application.rejection_reason = rejection_reason if new_status == "rejected" else None
    application.rejection_note = rejection_note if new_status == "rejected" else None
    application.decline_reason = decline_reason if new_status == "declined" else None
    application.status_changed_at = now
    application.updated_at = now
    # The brand's first answer to someone who applied, kept once (item 28):
    # how fast brands reply is measured from it. Read under the lock above,
    # so two first answers at once cannot both write it.
    if (
        actor == "brand"
        and application.origin == "applied"
        and application.first_answered_at is None
    ):
        application.first_answered_at = now

    # Tell the other side what happened, in the same transaction: a record
    # that exists only if the change itself succeeded.
    side, notification_type = STATUS_NOTIFICATIONS[(actor, new_status)]
    account_id = (
        _creator_account_id(db, application)
        if side == "creator"
        else _brand_account_id(db, campaign)
    )
    if account_id is not None:
        details: dict[str, object] = {"campaign_title": campaign.title}
        reason = rejection_reason or decline_reason
        if reason is not None:
            details["reason"] = reason
        notifications.record(
            db,
            account_id=account_id,
            notification_type=notification_type,
            now=now,
            campaign_id=campaign.id,
            application_id=application.id,
            details=details,
        )
    return campaign


def _paginate_applications(
    db: Session, query: Select[Application], limit: int, cursor: str | None
) -> Slice[Application]:
    if cursor is not None:
        query = query.where(
            older_than_cursor(Application.created_at, Application.id, cursor)
        )
    rows = list(
        db.scalars(
            query.order_by(Application.created_at.desc(), Application.id.desc()).limit(
                limit + 1
            )
        ).all()
    )
    return build_slice(rows, limit, key=lambda row: (row.created_at, row.id))


def list_campaign_applications(
    db: Session,
    campaign: Campaign,
    *,
    limit: int,
    cursor: str | None = None,
    status: str | None = None,
) -> Slice[Application]:
    """Applications to one of the brand's own campaigns."""
    query = select(Application).where(Application.campaign_id == campaign.id)
    if status is not None:
        query = query.where(Application.status == status)
    return _paginate_applications(db, query, limit, cursor)


def list_creator_applications(
    db: Session,
    creator: Creator,
    *,
    limit: int,
    cursor: str | None = None,
    status: str | None = None,
    limited_since: datetime | None = None,
) -> Slice[Application]:
    """A creator's own applications, across every campaign; never a direct
    offer's (D-189), which is a deal, not an application they made. For a
    limited session (AU1), only to campaigns begun since."""
    query = select(Application).where(
        Application.creator_id == creator.id, Application.origin != DIRECT_ORIGIN
    )
    if limited_since is not None:
        query = query.join(Campaign, Campaign.id == Application.campaign_id).where(
            began_since(Campaign.created_at, limited_since)
        )
    if status is not None:
        query = query.where(Application.status == status)
    return _paginate_applications(db, query, limit, cursor)


def _campaign_titles(db: Session, campaign_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Titles for a set of campaigns, in one query rather than one each."""
    if not campaign_ids:
        return {}
    rows = db.execute(
        select(Campaign.id, Campaign.title).where(Campaign.id.in_(campaign_ids))
    ).all()
    return {row.id: row.title for row in rows}


def _creator_handles(db: Session, creator_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Public handles for a set of creators, in one query.

    A handle is already public (it is what the Creator Passport is keyed on),
    so it is the one thing about the other side that may appear in an export.
    Nothing else about them does.
    """
    if not creator_ids:
        return {}
    rows = db.execute(
        select(Creator.id, Creator.handle).where(Creator.id.in_(creator_ids))
    ).all()
    return {row.id: row.handle for row in rows}


def export_for_account(db: Session, account_id: uuid.UUID) -> list[ExportedSection]:
    """Campaigns and applications belonging to this account.

    A brand gets the campaigns it posted and the applications it received; a
    creator gets the applications it sent. Either side sees the other only by
    internal id and public handle.
    """
    sections: list[ExportedSection] = []

    brand = db.scalars(select(Brand).where(Brand.account_id == account_id)).first()
    if brand is not None:
        campaigns = list(
            db.scalars(
                select(Campaign)
                .where(Campaign.brand_id == brand.id)
                .order_by(Campaign.created_at, Campaign.id)
                .limit(MAX_ROWS_PER_SECTION + 1)
            ).all()
        )
        sections.append(
            build_section(
                "campaigns",
                table="campaign",
                purpose="The campaigns you posted, including ones still in draft.",
                objects=campaigns,
                fields=CAMPAIGN_EXPORT_FIELDS,
            )
        )
        sections.append(
            build_section(
                "campaign_deliverables",
                table="campaign_deliverable",
                purpose="Each campaign's deliverables as a list, in your order (D-127).",
                objects=[
                    item for campaign in campaigns for item in campaign.deliverable_items
                ],
                fields=CAMPAIGN_DELIVERABLE_EXPORT_FIELDS,
            )
        )

        received = list(
            db.scalars(
                select(Application)
                .join(Campaign, Application.campaign_id == Campaign.id)
                .where(Campaign.brand_id == brand.id)
                .order_by(Application.created_at, Application.id)
                .limit(MAX_ROWS_PER_SECTION + 1)
            ).all()
        )
        handles = _creator_handles(db, {row.creator_id for row in received})
        titles = _campaign_titles(db, {row.campaign_id for row in received})
        sections.append(
            build_section(
                "applications_received",
                table="application",
                purpose=(
                    "Applications creators sent to your campaigns, and the "
                    "invitations you sent creators. The creator is identified "
                    "by their public handle only."
                ),
                objects=received,
                fields=APPLICATION_EXPORT_FIELDS,
                extra=lambda row: {
                    "creator_handle": handles.get(row.creator_id),
                    "campaign_title": titles.get(row.campaign_id),
                },
            )
        )

    creator = db.scalars(select(Creator).where(Creator.account_id == account_id)).first()
    if creator is not None:
        sent = list(
            db.scalars(
                select(Application)
                .where(Application.creator_id == creator.id)
                .order_by(Application.created_at, Application.id)
                .limit(MAX_ROWS_PER_SECTION + 1)
            ).all()
        )
        titles = _campaign_titles(db, {row.campaign_id for row in sent})
        sections.append(
            build_section(
                "applications_sent",
                table="application",
                purpose=(
                    "Applications you sent to campaigns, invitations brands sent "
                    "you, and how each ended."
                ),
                objects=sent,
                fields=APPLICATION_EXPORT_FIELDS,
                extra=lambda row: {"campaign_title": titles.get(row.campaign_id)},
            )
        )

    return sections
