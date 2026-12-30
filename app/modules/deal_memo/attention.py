"""What in deal memos and proof is waiting on someone (see app/core/attention.py).

Due dates come from the deal itself. A memo with an agreed date cannot be
sent or accepted once that date has passed (D-039), so answering or
revising it is due by then. Work is due by the agreed date. A brand's
review is due by the moment the proof approves itself (D-025).
"""

import uuid
from collections import defaultdict
from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.attention import AttentionItem
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.creator import Creator
from app.modules.campaigns.models import Application, Campaign
from app.modules.deal_memo import proof_rules
from app.modules.deal_memo.delivery_record import is_approved
from app.modules.deal_memo.draft_models import ContentDraft
from app.modules.deal_memo.draft_rules import (
    answer_deadline,
    answer_last_day,
    approved_among,
    delivery_due_on,
)
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.proof_models import DeliverableProof


def for_brand(db: Session, brand_id: uuid.UUID, now: datetime) -> list[AttentionItem]:
    """Memos to draft or revise, and drafts and proof to review.

    Three queries, and two more only while a draft waits (item 27).
    """
    items: list[AttentionItem] = []

    # Accepted, and the memo is not written yet, or written and never sent:
    # either way the creator is waiting on the brand. A repeat deal's memo
    # arrives drafted (D-084), so this is how the brand hears to send it.
    for application_id, campaign_id, title, handle, memo_id in db.execute(
        select(Application.id, Campaign.id, Campaign.title, Creator.handle, DealMemo.id)
        .join(Campaign, Campaign.id == Application.campaign_id)
        .join(Creator, Creator.id == Application.creator_id)
        .outerjoin(DealMemo, DealMemo.application_id == Application.id)
        .where(
            Campaign.brand_id == brand_id,
            Application.status == "accepted",
            or_(DealMemo.id.is_(None), DealMemo.status == "draft"),
        )
    ).tuples():
        items.append(
            AttentionItem(
                kind="draft_memo",
                due_on=None,
                campaign_id=campaign_id,
                campaign_title=title,
                counterparty=handle,
                application_id=application_id,
                memo_id=memo_id,
            )
        )

    # The creator asked for a change; the memo is back with the brand.
    for memo_id, due_on, application_id, campaign_id, title, handle in db.execute(
        select(
            DealMemo.id,
            DealMemo.content_due_on,
            Application.id,
            Campaign.id,
            Campaign.title,
            Creator.handle,
        )
        .join(Application, Application.id == DealMemo.application_id)
        .join(Campaign, Campaign.id == Application.campaign_id)
        .join(Creator, Creator.id == Application.creator_id)
        .where(Campaign.brand_id == brand_id, DealMemo.status == "change_requested")
    ).tuples():
        items.append(
            AttentionItem(
                kind="revise_memo",
                due_on=due_on,
                campaign_id=campaign_id,
                campaign_title=title,
                counterparty=handle,
                application_id=application_id,
                memo_id=memo_id,
            )
        )

    # Proof waiting for a decision, until it approves itself.
    waiting = (
        db.execute(
            select(
                DeliverableProof, DealMemo, Campaign.id, Campaign.title, Creator.handle
            )
            .join(DealMemo, DealMemo.id == DeliverableProof.deal_memo_id)
            .join(Application, Application.id == DealMemo.application_id)
            .join(Campaign, Campaign.id == Application.campaign_id)
            .join(Creator, Creator.id == Application.creator_id)
            .where(
                Campaign.brand_id == brand_id,
                DealMemo.status == "accepted",
                DeliverableProof.status == "submitted",
            )
        )
        .tuples()
        .all()
    )
    # Each deadline depends on the memo's earlier submissions (D-025): all of
    # them in one more query, never one per memo.
    history: dict[uuid.UUID, list[DeliverableProof]] = {}
    if waiting:
        for earlier in db.scalars(
            select(DeliverableProof).where(
                DeliverableProof.deal_memo_id.in_({memo.id for _, memo, *_ in waiting})
            )
        ):
            history.setdefault(earlier.deal_memo_id, []).append(earlier)
    for proof, memo, campaign_id, title, handle in waiting:
        deadline = proof_rules.answer_deadline(memo, proof, history[memo.id])
        if deadline is not None and now >= deadline:
            continue  # already approved by the clock; nothing left to decide
        items.append(
            AttentionItem(
                kind="review_proof",
                due_on=proof_rules.answer_last_day(memo, proof, history[memo.id]),
                campaign_id=campaign_id,
                campaign_title=title,
                counterparty=handle,
                application_id=memo.application_id,
                memo_id=memo.id,
                proof_id=proof.id,
            )
        )
    items.extend(_drafts_to_review(db, brand_id, now))
    return items


def _drafts_to_review(
    db: Session, brand_id: uuid.UUID, now: datetime
) -> list[AttentionItem]:
    """Drafts waiting for the brand, until they approve themselves (item 27)."""
    waiting = list(
        db.execute(
            select(ContentDraft, DealMemo, Campaign.id, Campaign.title, Creator.handle)
            .join(DealMemo, DealMemo.id == ContentDraft.deal_memo_id)
            .join(Application, Application.id == DealMemo.application_id)
            .join(Campaign, Campaign.id == Application.campaign_id)
            .join(Creator, Creator.id == Application.creator_id)
            .where(
                Campaign.brand_id == brand_id,
                DealMemo.status == "accepted",
                ContentDraft.status == "submitted",
            )
        )
        .tuples()
        .all()
    )
    if not waiting:
        return []
    # Each deadline depends on the memo's earlier drafts (D-025): all of them
    # in one more query, never one per memo.
    history: dict[uuid.UUID, list[ContentDraft]] = defaultdict(list)
    for earlier in db.scalars(
        select(ContentDraft).where(
            ContentDraft.deal_memo_id.in_({memo.id for _, memo, *_ in waiting})
        )
    ):
        history[earlier.deal_memo_id].append(earlier)
    items = []
    for draft, memo, campaign_id, title, handle in waiting:
        deadline = answer_deadline(memo, draft, history[memo.id])
        if deadline is not None and now >= deadline:
            continue  # approved by the clock; nothing left to decide
        items.append(
            AttentionItem(
                kind="review_draft",
                due_on=answer_last_day(memo, draft, history[memo.id]),
                campaign_id=campaign_id,
                campaign_title=title,
                counterparty=handle,
                application_id=memo.application_id,
                memo_id=memo.id,
                draft_id=draft.id,
            )
        )
    return items


def for_creator(db: Session, creator_id: uuid.UUID, now: datetime) -> list[AttentionItem]:
    """Memos to answer, and drafts and work to deliver or redo.

    Three queries, and one more only when a deal has a draft review (item 27).
    """
    items: list[AttentionItem] = []

    for memo_id, due_on, application_id, campaign_id, title, brand_name in db.execute(
        select(
            DealMemo.id,
            DealMemo.content_due_on,
            Application.id,
            Campaign.id,
            Campaign.title,
            Brand.name,
        )
        .join(Application, Application.id == DealMemo.application_id)
        .join(Campaign, Campaign.id == Application.campaign_id)
        .join(Brand, Brand.id == Campaign.brand_id)
        .where(Application.creator_id == creator_id, DealMemo.status == "sent")
    ).tuples():
        items.append(
            AttentionItem(
                kind="answer_memo",
                due_on=due_on,
                campaign_id=campaign_id,
                campaign_title=title,
                counterparty=brand_name,
                application_id=application_id,
                memo_id=memo_id,
            )
        )

    accepted = list(
        db.execute(
            select(DealMemo, Campaign.id, Campaign.title, Brand.name)
            .join(Application, Application.id == DealMemo.application_id)
            .join(Campaign, Campaign.id == Application.campaign_id)
            .join(Brand, Brand.id == Campaign.brand_id)
            .where(Application.creator_id == creator_id, DealMemo.status == "accepted")
        ).tuples()
    )
    proofs: dict[uuid.UUID, list[DeliverableProof]] = defaultdict(list)
    if accepted:
        for proof in db.scalars(
            select(DeliverableProof)
            .where(DeliverableProof.deal_memo_id.in_([memo.id for memo, *_ in accepted]))
            .order_by(DeliverableProof.created_at, DeliverableProof.id)
        ):
            proofs[proof.deal_memo_id].append(proof)
    drafts: dict[uuid.UUID, list[ContentDraft]] = defaultdict(list)
    reviewed = [memo.id for memo, *_ in accepted if memo.draft_review]
    if reviewed:
        for draft in db.scalars(
            select(ContentDraft)
            .where(ContentDraft.deal_memo_id.in_(reviewed))
            .order_by(ContentDraft.deal_memo_id, ContentDraft.round)
        ):
            drafts[draft.deal_memo_id].append(draft)

    for memo, campaign_id, title, brand_name in accepted:
        kind = _work_waiting(memo, proofs[memo.id], drafts[memo.id], now)
        if kind is None:
            continue
        items.append(
            AttentionItem(
                kind=kind,
                # Moved by the brand's waiting on drafts (D-140).
                due_on=delivery_due_on(memo, drafts[memo.id], now),
                campaign_id=campaign_id,
                campaign_title=title,
                counterparty=brand_name,
                application_id=memo.application_id,
                memo_id=memo.id,
            )
        )
    return items


def _work_waiting(
    memo: DealMemo,
    proofs: list[DeliverableProof],
    drafts: list[ContentDraft],
    now: datetime,
) -> str | None:
    """What an accepted deal still needs from the creator, if anything."""
    if any(is_approved(memo, proof, proofs, now) for proof in proofs):
        return None  # delivered
    if memo.draft_review and approved_among(memo, drafts, now) is None:
        if any(draft.status == "submitted" for draft in drafts):
            return None  # the draft waits on the brand
        return "revise_draft" if drafts else "show_draft"
    if any(proof.status == "submitted" for proof in proofs):
        return None  # waiting on the brand, not the creator
    if proofs and proofs[-1].status == "revision_requested":
        return "resubmit_work"
    return "deliver_work"
