"""Deal memo rules (D-024 to D-027).

The memo is what the two sides agreed. It exists only for an accepted
application, and once accepted its terms stop changing: a creator who says yes
must be able to rely on what they said yes to.
"""

import uuid
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import Select, exists, select
from sqlalchemy import delete as sa_delete
from sqlalchemy.orm import Session

from app.core.clock import india_date
from app.core.config import settings
from app.core.export import (
    MAX_ROWS_PER_SECTION,
    ExportedSection,
    allow,
    build_section,
)
from app.core.pagination import Slice, build_slice, older_than_cursor
from app.modules.auth import suspension
from app.modules.auth.models.account import Account
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.creator import Creator
from app.modules.campaigns import offer_service as offers
from app.modules.campaigns.deliverable_models import CampaignDeliverable
from app.modules.campaigns.models import Application, Campaign
from app.modules.deal_memo import brand_cancellations, proof_rules
from app.modules.deal_memo import record_service as record
from app.modules.deal_memo.deal_seal import deal_began_since
from app.modules.deal_memo.deliverable_models import MemoDeliverable
from app.modules.deal_memo.draft_models import ContentDraft
from app.modules.deal_memo.exceptions import (
    ApplicationNotAccepted,
    BarterMemoHasNoFee,
    CancellationCounts,
    CreatorLeft,
    DraftReviewNeedsNewTerms,
    DueDateHasPassed,
    DueDateTooFar,
    FixAwaited,
    MemoAlreadyExists,
    MemoNeedsDueDate,
    MemoNotEditable,
    MemoStatusConflict,
    PaidMemoNeedsFee,
    ProofAwaitingAnswer,
)
from app.modules.deal_memo.models import DealMemo, ever_sent
from app.modules.deal_memo.proof_models import DeliverableProof, ProofFile
from app.modules.deal_memo.proof_reading_models import ProofFileReading
from app.modules.deal_memo.record_models import DealRecordEntry
from app.modules.deal_memo.schemas import DealNames
from app.modules.notifications import service as notifications

# Tables this module answers for in a data export (see
# tests/modules/me/test_export_api.py, which fails if one is missed).
EXPORTED_TABLES = frozenset(
    {
        "deal_memo",
        "memo_deliverable",
        "deliverable_proof",
        "proof_file",
        "proof_file_reading",
        "deal_record_entry",
    }
)

# The deal record (D-057). The seals are exported as `seal` and
# `previous_seal`: they are public by design, and naming them so keeps the
# export guard's ban on anything called a "hash" (secrets) intact.
RECORD_EXPORT_FIELDS = allow(
    "id",
    "deal_memo_id",
    "sequence",
    "kind",
    "actor_role",
    "facts",
)

MEMO_EXPORT_FIELDS = allow(
    "id",
    "application_id",
    "deliverables",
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
    # Which terms the record's fingerprint covers (D-127).
    "terms_version",
    "status",
    "revision_count",
    "sent_at",
    "accepted_at",
    "work_started_at",
    "cancelled_at",
    "cancellation_kind",
    "declined_at",
    "change_request_message",
    "created_at",
    "updated_at",
)

# In the creator's own file only: it says something about them, not the brand.
CREATOR_MEMO_EXPORT_FIELDS = (*MEMO_EXPORT_FIELDS, *allow("cancelled_while_suspended"))

DELIVERABLE_EXPORT_FIELDS = allow(
    "id",
    "deal_memo_id",
    "position",
    "platform",
    "format",
    "quantity",
    "note",
    "created_at",
    "updated_at",
)
PROOF_EXPORT_FIELDS = allow(
    "id",
    "deal_memo_id",
    "content_url",
    "format",
    "note",
    "disclosure_confirmed",
    "status",
    "approved_at",
    "auto_approved",
    "revision_note",
    "content_removed_on",
    "last_checked_at",
    "created_at",
    "updated_at",
)
# What is known about each proof file (D-065). Not the storage keys: they are
# our internal addresses, and the files are opened through the app's links.
PROOF_FILE_EXPORT_FIELDS = allow(
    "id",
    "deal_memo_id",
    "proof_id",
    "draft_id",
    "purpose",
    "position",
    "content_type",
    "size_bytes",
    "sha256",
    "status",
    "clean_sha256",
    "clean_size_bytes",
    "rejection_reason",
    "attached_at",
    "cleaned_at",
    "created_at",
)
# What was read from each proof screenshot, how it checked out, and what the
# creator said about it (D-070). Not the token counts: they are our cost of
# reading, not anything about the person.
PROOF_FILE_READING_EXPORT_FIELDS = allow(
    "id",
    "proof_file_id",
    "status",
    "failure",
    "model",
    "prompt_version",
    "platform",
    "handle",
    "post_date",
    "views",
    "reach",
    "impressions",
    "likes",
    "comments",
    "saves",
    "shares",
    "abbreviated",
    "handle_matches",
    "date_within_deal",
    "numbers_consistent",
    "stated_followers",
    "stated_average_views",
    "creator_marked_at",
    "creator_note",
    "read_at",
)

# Who may make each move, and where it leads.
BRAND_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"sent", "cancelled"}),
    "sent": frozenset({"cancelled"}),
    "change_requested": frozenset({"sent", "cancelled"}),
    "accepted": frozenset({"cancelled"}),
    "declined": frozenset(),
    "cancelled": frozenset(),
}
CREATOR_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset(),
    "sent": frozenset({"accepted", "declined", "change_requested"}),
    "change_requested": frozenset(),
    "accepted": frozenset({"cancelled"}),
    "declined": frozenset(),
    "cancelled": frozenset(),
}
# Who hears about each move, and as what.
STATUS_NOTIFICATIONS: dict[str, tuple[str, str]] = {
    "sent": ("creator", "memo_sent"),
    "accepted": ("brand", "memo_accepted"),
    "declined": ("brand", "memo_declined"),
    "change_requested": ("brand", "memo_change_requested"),
}

# Terms may change while the brand still holds the memo.
EDITABLE_STATUSES = frozenset({"draft", "change_requested"})
# Types whose memo must name a fee (barter pays in goods).
FEE_REQUIRED_TYPES = frozenset({"paid", "local_business"})
# Types whose memo must name the date the work is due before it is sent.
# Barter is left free, as its cancellations are left unscored (D-026).
DUE_DATE_REQUIRED_TYPES = frozenset({"paid", "commission", "local_business"})


def _campaign_of(db: Session, application: Application) -> Campaign:
    return db.get_one(Campaign, application.campaign_id)


def _brand_account_id(db: Session, campaign: Campaign) -> uuid.UUID | None:
    return db.scalar(select(Brand.account_id).where(Brand.id == campaign.brand_id))


def _creator_account_id(db: Session, application: Application) -> uuid.UUID | None:
    return db.scalar(
        select(Creator.account_id).where(Creator.id == application.creator_id)
    )


def _check_fee_against_campaign(campaign: Campaign, fee_amount_paise: int | None) -> None:
    """Barter memos carry no fee; paid and local-business memos must."""
    if campaign.campaign_type == "barter" and fee_amount_paise is not None:
        raise BarterMemoHasNoFee()
    if campaign.campaign_type in FEE_REQUIRED_TYPES and fee_amount_paise is None:
        raise PaidMemoNeedsFee()


# A year, as a campaign's closing date and availability allow: anything
# further is a mistyped year (audit C13).
FURTHEST_DUE_DATE = timedelta(days=365)


def _ensure_due_date_within_reach(
    db: Session, due_on: date | None, now: datetime
) -> None:
    """Refuse a due date more than a year after today in Tamil Nadu.

    A date already past is left to sending and accepting, which refuse it
    (`_check_due_date`): a draft may hold one while the brand works on it.
    Raises DueDateTooFar, rolled back first so no lock is held meanwhile.
    """
    if due_on is not None and due_on > india_date(now) + FURTHEST_DUE_DATE:
        db.rollback()
        raise DueDateTooFar()


def _check_due_date(db: Session, memo: DealMemo, *, to_send: bool, now: datetime) -> None:
    """The agreed date must exist to send a scored deal, and must not be past.

    Checked when the brand sends and again when the creator accepts, on
    Tamil Nadu's calendar: a date can pass while a memo waits for an answer.
    Raises MemoNeedsDueDate and DueDateHasPassed. A date too far ahead
    never reaches here: writing one is refused (`_ensure_due_date_within_reach`),
    and a repeat deal starts with none.
    """
    if memo.content_due_on is None:
        if to_send:
            campaign = _campaign_of(db, db.get_one(Application, memo.application_id))
            if campaign.campaign_type in DUE_DATE_REQUIRED_TYPES:
                db.rollback()
                raise MemoNeedsDueDate()
        return
    if memo.content_due_on < india_date(now):
        db.rollback()
        raise DueDateHasPassed()


def create_memo(
    db: Session, application: Application, fields: dict[str, Any], now: datetime
) -> DealMemo:
    """Draft a memo for an accepted application.

    Raises ApplicationNotAccepted, CreatorLeft (the creator deleted their
    account, D-122), MemoAlreadyExists, DueDateTooFar, and the fee errors.

    The application's row is locked and read again first: two requests at
    once would otherwise both find no memo, and the database's unique rule
    would refuse the second as a raw error, a 500, instead of the conflict
    the API documents. Locked, the second waits and finds the first's memo.
    Erasing a creator who left locks their applications too, so a memo
    lands wholly before it, and holds the deletion, or after it, and is
    refused.
    """
    db.scalars(
        select(Application)
        .where(Application.id == application.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    if application.status != "accepted":
        db.rollback()
        raise ApplicationNotAccepted()
    creator_account_id = _creator_account_id(db, application)
    if creator_account_id is not None and suspension.is_deleted(db, creator_account_id):
        db.rollback()
        raise CreatorLeft()
    existing = db.scalars(
        select(DealMemo).where(DealMemo.application_id == application.id)
    ).first()
    if existing is not None:
        db.rollback()
        raise MemoAlreadyExists()
    _ensure_due_date_within_reach(db, fields.get("content_due_on"), now)

    # The list of deliverables (item 26, D-127): left out, the campaign's.
    items = fields.pop("deliverable_items", None)
    # A figure agreed through a counter-offer (item 44, D-123) pre-fills the
    # fee; a fee the brand writes instead stands, shown beside it on reads.
    if fields.get("fee_amount_paise") is None:
        agreed = offers.summary_for(db, application.id).agreed_amount_paise
        if agreed is not None:
            fields = {**fields, "fee_amount_paise": agreed}
    campaign = _campaign_of(db, application)
    try:
        _check_fee_against_campaign(campaign, fields.get("fee_amount_paise"))
    except BarterMemoHasNoFee, PaidMemoNeedsFee:
        # Let go of the application's lock with the refusal (audit C13).
        db.rollback()
        raise

    memo = DealMemo(
        application_id=application.id,
        status="draft",
        created_at=now,
        updated_at=now,
        **fields,
    )
    db.add(memo)
    db.flush()
    if items is None:
        items = [_item_fields(item) for item in campaign.deliverable_items]
    replace_deliverables(db, memo.id, items, now)
    db.commit()
    db.refresh(memo)
    return memo


# What a repeat deal carries over from the deal it repeats (D-084): every
# term both sides agreed, except the date the work is due, which belongs to
# the new deal and must be set before this one can be sent. The memo's own
# state (status, dates, counts) starts fresh. tests/modules/deal_memo/
# test_repeat_api.py fails if a memo column is in neither list.
REPEATED_TERMS: tuple[str, ...] = (
    "deliverables",
    "fee_amount_paise",
    "currency",
    "cancellation_fee_paise",
    "approval_window_days",
    "payment_due_days",
    "usage_rights_days",
    "disclosure_required",
    "draft_review",
    "extra_terms",
)
NOT_REPEATED: dict[str, str] = {
    "id": "the new memo's own",
    "application_id": "the new deal's application",
    "content_due_on": "a new deal has a new date, set before it is sent",
    "status": "starts as a draft the brand reviews",
    "revision_count": "starts again",
    "sent_at": "not sent yet",
    "accepted_at": "not accepted yet",
    "work_started_at": "no work yet",
    "cancelled_at": "not cancelled",
    "cancellation_kind": "not cancelled",
    "cancelled_while_suspended": "not cancelled",
    "declined_at": "not declined",
    "change_request_message": "the old deal's request, already answered",
    "terms_version": "the new memo's own, the current version (D-127)",
    "created_at": "now",
    "updated_at": "now",
}


def check_repeatable(memo: DealMemo, campaign: Campaign) -> None:
    """Whether a deal can be repeated on `campaign`.

    Only a deal both sides agreed and nobody cancelled is worth repeating,
    and its fee must suit the new campaign's type. Raises MemoStatusConflict,
    BarterMemoHasNoFee and PaidMemoNeedsFee.
    """
    if memo.status != "accepted":
        raise MemoStatusConflict(
            "Only a deal both sides agreed, and nobody cancelled, can be repeated."
        )
    _check_fee_against_campaign(campaign, memo.fee_amount_paise)


def draft_repeat_memo(db: Session, application: Application, now: datetime) -> DealMemo:
    """Draft the memo for an accepted repeat invitation, without committing.

    The brand finds it ready with the earlier deal's terms, sets the new
    date and sends it; nothing reaches the creator before that. The fee was
    checked against this campaign when the invitation was sent, and an open
    campaign's type cannot change (EDITABLE_WHILE_OPEN), so it still fits.
    """
    previous = db.scalars(
        select(DealMemo).where(
            DealMemo.application_id == application.repeat_of_application_id
        )
    ).one()
    memo = DealMemo(
        application_id=application.id,
        status="draft",
        created_at=now,
        updated_at=now,
        **{term: getattr(previous, term) for term in REPEATED_TERMS},
    )
    # A figure agreed on the repeat itself is newer than the old deal's fee.
    agreed = offers.summary_for(db, application.id).agreed_amount_paise
    if agreed is not None:
        memo.fee_amount_paise = agreed
    db.add(memo)
    db.flush()
    # The same deliverables as the deal it repeats (D-127).
    replace_deliverables(
        db, memo.id, [_item_fields(item) for item in previous.deliverable_items], now
    )
    return memo


def _item_fields(item: CampaignDeliverable | MemoDeliverable) -> dict[str, Any]:
    return {field: getattr(item, field) for field in record.DELIVERABLE_FIELDS}


def replace_deliverables(
    db: Session, memo_id: uuid.UUID, items: list[dict[str, Any]], now: datetime
) -> None:
    """The memo's list of deliverables, replaced whole (D-127). Never commits.

    Only while the memo is editable, which its callers check: once sent, the
    list is part of the terms the record seals.
    """
    db.execute(sa_delete(MemoDeliverable).where(MemoDeliverable.deal_memo_id == memo_id))
    db.flush()
    db.add_all(
        MemoDeliverable(
            deal_memo_id=memo_id,
            position=position,
            created_at=now,
            updated_at=now,
            **item,
        )
        for position, item in enumerate(items)
    )
    db.flush()


def update_memo(
    db: Session, memo: DealMemo, changes: dict[str, Any], now: datetime
) -> DealMemo:
    """Change a memo the brand still holds (draft, or a change was requested).

    Raises MemoNotEditable, DraftReviewNeedsNewTerms, DueDateTooFar and the
    fee errors.

    The memo is locked and read again, every column, before the check, as
    every status move does (backend.md section 5). Read unlocked, an edit
    racing the brand's own send passed the check on the draft it had read,
    waited for the send's lock, then wrote new terms onto a memo already
    sent: terms the creator could accept but the record never sealed at
    sending (legal.md section 3.5, bait and switch; audit C13, D-184).
    Locked, an edit either lands before the send, which then seals it, or
    finds the memo sent and is refused. The lock also keeps two edits that
    each replace the deliverables from both inserting the first place at
    once: unlocked, the second hit `uq_memo_deliverable_place`, a raw 500.

    Every refusal rolls back before it is raised, as its siblings' do, so a
    refused edit never holds the memo's lock while its session lingers.
    """
    db.refresh(memo, with_for_update=True)
    if memo.status not in EDITABLE_STATUSES:
        db.rollback()
        raise MemoNotEditable()

    if "fee_amount_paise" in changes:
        application = db.get_one(Application, memo.application_id)
        try:
            _check_fee_against_campaign(
                _campaign_of(db, application), changes["fee_amount_paise"]
            )
        except BarterMemoHasNoFee, PaidMemoNeedsFee:
            db.rollback()
            raise

    _ensure_due_date_within_reach(db, changes.get("content_due_on"), now)

    # A memo made before terms version 3 would never seal the draft review,
    # so it cannot take one (item 27); it is drafted again instead.
    if changes.get("draft_review") and memo.terms_version < 3:
        db.rollback()
        raise DraftReviewNeedsNewTerms()
    items = changes.pop("deliverable_items", None)
    for field, value in changes.items():
        setattr(memo, field, value)
    if items is not None:
        replace_deliverables(db, memo.id, items, now)
    memo.updated_at = now
    db.commit()
    db.refresh(memo)
    return memo


def _notify_other_side(
    db: Session,
    memo: DealMemo,
    *,
    to: str,
    notification_type: str,
    now: datetime,
    message: str | None = None,
    reason: str | None = None,
) -> None:
    application = db.get_one(Application, memo.application_id)
    campaign = _campaign_of(db, application)
    account_id = (
        _creator_account_id(db, application)
        if to == "creator"
        else _brand_account_id(db, campaign)
    )
    # Someone who deleted their account is told nothing more: what they were
    # told was erased with it, and nothing would erase a new notice.
    if account_id is None or suspension.is_deleted(db, account_id):
        return
    details: dict[str, object] = {"campaign_title": campaign.title}
    if message is not None:
        # The creator's own words, so the brand knows what to change.
        details["message"] = message
    if reason is not None:
        # A code, for a notice the other side did not cause.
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


def _no_proof_waiting(db: Session, memo: DealMemo, now: datetime) -> None:
    """Refuse a brand's cancellation while proof waits inside its window (D-147).

    Proof is evidence of work already posted. Cancelling while it waited
    would end the deal before the clock could approve it (D-146), so no
    payment would ever be owed for it. The brand answers first: approves,
    or asks for a fix. Once the window has closed the clock has approved the
    proof, the cancellation goes through, and the payment stays owed.
    Having asked, it leaves the creator FIX_DAYS whole days to send the fix
    (D-252); the creator may end the deal at any time.
    The memo is already locked, so no proof can arrive meanwhile.
    """
    proofs = list(
        db.scalars(
            select(DeliverableProof).where(DeliverableProof.deal_memo_id == memo.id)
        )
    )
    for proof in proofs:
        if proof.status != "submitted":
            continue
        deadline = proof_rules.answer_deadline(memo, proof, proofs)
        if deadline is None or now < deadline:
            db.rollback()
            raise ProofAwaitingAnswer()
    until = proof_rules.fix_awaited_until(proofs)
    if until is not None and india_date(now) <= until:
        db.rollback()
        raise FixAwaited(
            f"The creator has until the end of {until:%d %B %Y} to send it. "
            "You can cancel after that if nothing arrives."
        )


def _work_counts(db: Session, memo: DealMemo, actor: str) -> bool:
    """Whether this side's cancellation comes after work, and so counts (D-026).

    A brand's does not when it could never open anything it was sent (D-255).
    A draft is always work. A creator who sent only broken files still started,
    and that is theirs to answer for. The memo is already locked, so nothing
    arrives meanwhile.
    """
    if memo.work_started_at is None:
        return False
    if actor != "brand":
        return True
    if db.scalar(select(exists().where(ContentDraft.deal_memo_id == memo.id))):
        return True
    proofs = db.scalars(
        select(DeliverableProof).where(DeliverableProof.deal_memo_id == memo.id)
    ).all()
    return proof_rules.any_work(proofs)


def _creator_suspended(db: Session, memo: DealMemo) -> bool:
    """Whether the creator is locked out now, and so cannot send anything."""
    return bool(
        db.scalar(
            select(Account.suspended_at.is_not(None))
            .join(Creator, Creator.account_id == Account.id)
            .join(Application, Application.creator_id == Creator.id)
            .where(Application.id == memo.application_id)
        )
    )


def change_status(
    db: Session,
    memo: DealMemo,
    new_status: str,
    now: datetime,
    *,
    actor: str,
    cancellation_kind: str | None = None,
    message: str | None = None,
    count_understood: bool = False,
) -> DealMemo:
    """Move a memo on, as `actor` ("brand" or "creator").

    `count_understood`: the brand knows this cancellation will be counted
    (D-272); until it says so, one that will be is asked about.

    Raises MemoStatusConflict when that side may not make that move from here.
    """
    # Locked and read again before the check: two moves at once would both
    # pass it, and the last write would silently win (review audit, 4 Oct).
    # revision_count too: two change requests at once would add one each to
    # the same old count. And the terms, deliverables included: a send or an
    # accept seals them (record.terms_facts), and an edit committed between
    # this request reading the memo and locking it would otherwise be sealed
    # as the terms it replaced (audit C13, D-184).
    db.refresh(memo, with_for_update=True)
    allowed = BRAND_TRANSITIONS if actor == "brand" else CREATOR_TRANSITIONS
    if new_status not in allowed[memo.status]:
        db.rollback()
        raise MemoStatusConflict(
            f"A {actor} cannot move a {memo.status} memo to {new_status}."
        )
    if actor == "brand" and new_status == "cancelled" and memo.status == "accepted":
        _no_proof_waiting(db, memo, now)

    if new_status == "sent":
        _check_due_date(db, memo, to_send=True, now=now)
        memo.sent_at = now
    elif new_status == "accepted":
        _check_due_date(db, memo, to_send=False, now=now)
        memo.accepted_at = now
    elif new_status == "change_requested":
        # Only the first request restarts the approval clock (D-025); the
        # count is what the UI uses to say so before a second one.
        memo.revision_count += 1
        # The latest request, in the creator's words, for the memo editor
        # (item 25). Kept after the memo is sent again.
        memo.change_request_message = message
    elif new_status == "declined":
        memo.declined_at = now  # the deal pass dates every step (item 24)
    elif new_status == "cancelled":
        kind = cancellation_kind or (
            # Before any work was submitted a cancellation costs nothing (D-026).
            f"cancelled_by_{actor}"
            if _work_counts(db, memo, actor)
            else "withdrawn_early"
        )
        # Kept whether or not the count is switched on: it cannot be read later.
        locked_out = (
            kind == brand_cancellations.CANCELLED_BY_BRAND
            and _creator_suspended(db, memo)
        )
        # Asked before anything is written: a refusal leaves the deal as it was.
        if (
            settings.brand_cancellations_counted
            and not count_understood
            and kind == brand_cancellations.CANCELLED_BY_BRAND
            and not locked_out
            and brand_cancellations.of_memo(db, memo, now)
        ):
            db.rollback()
            raise CancellationCounts()
        memo.cancelled_at = now
        memo.cancellation_kind = kind
        memo.cancelled_while_suspended = locked_out

    memo.status = new_status
    memo.updated_at = now

    # On the deal record, in the same transaction (D-057). It starts when the
    # memo is first sent: a draft is the brand's own workspace, and a draft
    # cancelled before anyone saw it was never a deal.
    if memo.sent_at is not None:
        if new_status in ("sent", "accepted"):
            facts = record.terms_facts(memo)
        elif new_status == "cancelled":
            facts = {"cancellation_kind": memo.cancellation_kind}
        else:
            facts = {}
        record.append(
            db, memo, kind=f"memo_{new_status}", actor_role=actor, now=now, facts=facts
        )

    # Tell the other side, in the same transaction as the change itself. A
    # draft cancelled before it was sent is told to nobody: the creator could
    # never open it, and it is not on the record (audit C13, 22 November 2026).
    if new_status == "cancelled" and memo.sent_at is not None:
        _notify_other_side(
            db,
            memo,
            to="creator" if actor == "brand" else "brand",
            notification_type="memo_cancelled",
            now=now,
        )
    elif new_status in STATUS_NOTIFICATIONS:
        side, notification_type = STATUS_NOTIFICATIONS[new_status]
        _notify_other_side(
            db,
            memo,
            to=side,
            notification_type=notification_type,
            now=now,
            message=message,
        )

    db.commit()
    db.refresh(memo)
    return memo


def _paginate(
    db: Session, query: Select[DealMemo], limit: int, cursor: str | None
) -> Slice[DealMemo]:
    if cursor is not None:
        query = query.where(older_than_cursor(DealMemo.created_at, DealMemo.id, cursor))
    rows = list(
        db.scalars(
            query.order_by(DealMemo.created_at.desc(), DealMemo.id.desc()).limit(
                limit + 1
            )
        ).all()
    )
    return build_slice(rows, limit, key=lambda row: (row.created_at, row.id))


def list_for_brand(
    db: Session,
    brand: Brand,
    *,
    limit: int,
    cursor: str | None = None,
    status: str | None = None,
    campaign_id: uuid.UUID | None = None,
    limited_since: datetime | None = None,
) -> Slice[DealMemo]:
    """Memos on the brand's own campaigns, or on one of them; for a limited
    session (AU1), those begun since."""
    query = (
        select(DealMemo)
        .join(Application, Application.id == DealMemo.application_id)
        .join(Campaign, Campaign.id == Application.campaign_id)
        .where(Campaign.brand_id == brand.id, deal_began_since(limited_since))
    )
    if status is not None:
        query = query.where(DealMemo.status == status)
    if campaign_id is not None:
        query = query.where(Application.campaign_id == campaign_id)
    return _paginate(db, query, limit, cursor)


def list_for_creator(
    db: Session,
    creator: Creator,
    *,
    limit: int,
    cursor: str | None = None,
    status: str | None = None,
    campaign_id: uuid.UUID | None = None,
    limited_since: datetime | None = None,
) -> Slice[DealMemo]:
    """Memos sent to this creator; for a limited session (AU1), those begun
    since. Drafts are not theirs to see yet."""
    query = (
        select(DealMemo)
        .join(Application, Application.id == DealMemo.application_id)
        .where(
            Application.creator_id == creator.id,
            ever_sent(),
            deal_began_since(limited_since),
        )
    )
    if status is not None:
        query = query.where(DealMemo.status == status)
    if campaign_id is not None:
        query = query.where(Application.campaign_id == campaign_id)
    return _paginate(db, query, limit, cursor)


def memos_for_account(
    db: Session, account_id: uuid.UUID, *, limit: int
) -> list[DealMemo]:
    """Every memo this account is a party to, oldest first.

    Both sides agreed the same terms, so the query reaches the memo from
    whichever side the account is on; a creator's are those sent to them. Shared
    so that other modules keep one
    definition of "a memo of mine" rather than each rebuilding the join.
    """
    brand = db.scalars(select(Brand).where(Brand.account_id == account_id)).first()
    creator = db.scalars(select(Creator).where(Creator.account_id == account_id)).first()
    query = (
        select(DealMemo)
        .join(Application, Application.id == DealMemo.application_id)
        .join(Campaign, Campaign.id == Application.campaign_id)
    )
    if brand is not None:
        query = query.where(Campaign.brand_id == brand.id)
    elif creator is not None:
        query = query.where(Application.creator_id == creator.id, ever_sent())
    else:
        return []

    return list(
        db.scalars(query.order_by(DealMemo.created_at, DealMemo.id).limit(limit)).all()
    )


def export_for_account(db: Session, account_id: uuid.UUID) -> list[ExportedSection]:
    """Deal memos this account is a party to, and the proof filed against them.

    Both sides of a memo agreed to the same terms, so both sides may keep a
    copy. The query reaches the memo from whichever side this account is on.
    """
    memos = memos_for_account(db, account_id, limit=MAX_ROWS_PER_SECTION + 1)
    account = db.get(Account, account_id)
    is_creator = account is not None and account.role == "creator"

    memo_ids = {memo.id for memo in memos}
    proofs: list[DeliverableProof] = []
    if memo_ids:
        proofs = list(
            db.scalars(
                select(DeliverableProof)
                .where(DeliverableProof.deal_memo_id.in_(memo_ids))
                .order_by(DeliverableProof.created_at, DeliverableProof.id)
                .limit(MAX_ROWS_PER_SECTION + 1)
            ).all()
        )

    files: list[ProofFile] = []
    if memo_ids:
        files = list(
            db.scalars(
                select(ProofFile)
                .where(ProofFile.deal_memo_id.in_(memo_ids))
                .order_by(ProofFile.created_at, ProofFile.id)
                .limit(MAX_ROWS_PER_SECTION + 1)
            ).all()
        )

    readings: list[ProofFileReading] = []
    if memo_ids:
        readings = list(
            db.scalars(
                select(ProofFileReading)
                .join(ProofFile, ProofFile.id == ProofFileReading.proof_file_id)
                .where(ProofFile.deal_memo_id.in_(memo_ids))
                .order_by(ProofFileReading.read_at, ProofFileReading.id)
                .limit(MAX_ROWS_PER_SECTION + 1)
            ).all()
        )

    entries: list[DealRecordEntry] = []
    if memo_ids:
        entries = list(
            db.scalars(
                select(DealRecordEntry)
                .where(DealRecordEntry.deal_memo_id.in_(memo_ids))
                .order_by(DealRecordEntry.deal_memo_id, DealRecordEntry.sequence)
                .limit(MAX_ROWS_PER_SECTION + 1)
            ).all()
        )

    return [
        build_section(
            "deal_memos",
            table="deal_memo",
            purpose=(
                "What each side agreed: deliverables, fee, deadlines and how "
                "the memo ended. Money is recorded, never held by us."
            ),
            objects=memos,
            fields=CREATOR_MEMO_EXPORT_FIELDS if is_creator else MEMO_EXPORT_FIELDS,
        ),
        build_section(
            "memo_deliverables",
            table="memo_deliverable",
            purpose=(
                "Each memo's deliverables as a list, in the order agreed: "
                "platform, format, how many and a note (D-127)."
            ),
            objects=[item for memo in memos for item in memo.deliverable_items],
            fields=DELIVERABLE_EXPORT_FIELDS,
        ),
        build_section(
            "deliverable_proofs",
            table="deliverable_proof",
            purpose="Proof of published work filed against those memos, and its review.",
            objects=proofs,
            fields=PROOF_EXPORT_FIELDS,
        ),
        build_section(
            "proof_files",
            table="proof_file",
            purpose=(
                "Screenshots and photos filed as proof on those deals, and "
                "images shown with drafts before posting: type, "
                "size and fingerprints, the declared one and the cleaned copy's "
                "after location and other hidden data were removed. The files "
                "themselves are opened in the app."
            ),
            objects=files,
            fields=PROOF_FILE_EXPORT_FIELDS,
        ),
        build_section(
            "proof_file_readings",
            table="proof_file_reading",
            purpose=(
                "The numbers read from those screenshots (views, reach and the "
                "rest), which model read them, how they compared with what we "
                "hold, and any note the creator added. Read from a screenshot, "
                "never verified."
            ),
            objects=readings,
            fields=PROOF_FILE_READING_EXPORT_FIELDS,
        ),
        build_section(
            "deal_record",
            table="deal_record_entry",
            purpose=(
                "Every step of those deals, each sealed to the one before, so "
                "you can prove what happened and when without trusting us. "
                "docs/DEAL_RECORD_VERIFY.md explains how to check the seals."
            ),
            objects=entries,
            fields=RECORD_EXPORT_FIELDS,
            extra=_record_seals,
        ),
    ]


def _record_seals(entry: DealRecordEntry) -> dict[str, str | None]:
    # The actor's account id is exported only as its fingerprint, which is
    # what the seal covers: the other side's account id is theirs.
    return {
        "actor_account_sha256": record.actor_fingerprint(entry.actor_account_id),
        # In the seal's own spelling, to the microsecond, so the seals can be
        # checked from the export file alone (docs/DEAL_RECORD_VERIFY.md).
        "occurred_at": record.timestamp(entry.occurred_at),
        "recorded_at": record.timestamp(entry.recorded_at),
        "previous_seal": entry.previous_hash.hex(),
        "seal": entry.entry_hash.hex(),
    }


def notify_party(
    db: Session,
    memo: DealMemo,
    *,
    to: str,
    notification_type: str,
    now: datetime,
) -> None:
    """Tell one side of a deal that something happened.

    Public so other modules — payment records, for one — reuse a single
    definition of "who are the two sides of this deal" instead of rebuilding
    the joins and risking telling the wrong person about their money.
    """
    _notify_other_side(db, memo, to=to, notification_type=notification_type, now=now)


def notify_creators(
    db: Session, memo_ids: list[uuid.UUID], *, notification_type: str, now: datetime
) -> None:
    """`notify_party(to="creator")` for many deals at once, in the order given:
    one read for every deal's campaign and creator, then the notices
    together (audit C16, D-184). A creator who has left is told nothing, as
    `notify_party` tells them nothing.
    """
    if not memo_ids:
        return
    deals = {
        memo_id: (application_id, campaign_id, title, account_id)
        for memo_id, application_id, campaign_id, title, account_id in db.execute(
            select(
                DealMemo.id,
                Application.id,
                Campaign.id,
                Campaign.title,
                Creator.account_id,
            )
            .join(Application, Application.id == DealMemo.application_id)
            .join(Campaign, Campaign.id == Application.campaign_id)
            .join(Creator, Creator.id == Application.creator_id)
            .join(Account, Account.id == Creator.account_id)
            .where(DealMemo.id.in_(memo_ids), Account.deleted_at.is_(None))
        )
    }
    notifications.record_each(
        db,
        notification_type=notification_type,
        now=now,
        notices=[
            notifications.Notice(
                account_id=account_id,
                campaign_id=campaign_id,
                application_id=application_id,
                details={"campaign_title": title},
            )
            for application_id, campaign_id, title, account_id in (
                deals[memo_id] for memo_id in memo_ids if memo_id in deals
            )
            if account_id is not None
        ],
    )


def agreed_amounts(db: Session, memos: list[DealMemo]) -> dict[uuid.UUID, int | None]:
    """Each memo's figure agreed through a counter-offer, in one query for all."""
    summaries = offers.summaries_for(db, [memo.application_id for memo in memos])
    return {memo.id: summaries[memo.application_id].agreed_amount_paise for memo in memos}


def names_for(
    db: Session, memos: list[DealMemo], reader: str
) -> dict[uuid.UUID, DealNames]:
    """Each memo's campaign (its ID and title) and the other side's name, for a
    `reader` on the brand's side ("brand") or the creator's. One query for all.

    A brand knows a creator by their handle, a creator a brand by its name,
    as the attention list and the payments list already show them.
    """
    if not memos:
        return {}
    rows = db.execute(
        select(DealMemo.id, Campaign.id, Campaign.title, Brand.name, Creator.handle)
        .join(Application, Application.id == DealMemo.application_id)
        .join(Campaign, Campaign.id == Application.campaign_id)
        .join(Brand, Brand.id == Campaign.brand_id)
        .join(Creator, Creator.id == Application.creator_id)
        .where(DealMemo.id.in_([memo.id for memo in memos]))
    ).all()
    return {
        memo_id: DealNames(
            campaign_id, title, handle if reader == "brand" else brand_name
        )
        for memo_id, campaign_id, title, brand_name, handle in rows
    }


def agreed_amount(db: Session, memo: DealMemo) -> int | None:
    return agreed_amounts(db, [memo])[memo.id]
