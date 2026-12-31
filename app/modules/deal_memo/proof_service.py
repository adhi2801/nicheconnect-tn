"""Proof rules (D-024, D-025).

Whenever anyone touches a submission we check whether its window has passed and
settle it then, so what a person sees never waits for a job. An hourly job
(`review_clock_jobs`, D-244) settles the ones nobody opened, through the same
function, so both sides are told and the payment is opened on time.
"""

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.errors import DomainError
from app.core.storage import FileStore
from app.modules.deal_memo import draft_rules, proof_file_service, proof_reuse
from app.modules.deal_memo import draft_service as drafts
from app.modules.deal_memo import record_service as record
from app.modules.deal_memo.exceptions import (
    DraftNotApproved,
    MemoStatusConflict,
    ProofAlreadyDecided,
    ProofNeedsEvidence,
    ProofNotFound,
    RevisionAlreadyUsed,
)
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.proof_models import DeliverableProof
from app.modules.deal_memo.proof_rules import (
    answer_deadline,
    cannot_be_opened,
    may_ask_for_changes,
)
from app.modules.deal_memo.service import _notify_other_side
from app.modules.payment_status import service as payments

# Why we sent a proof back ourselves, on the record and in the notice.
NOTHING_TO_OPEN = "nothing_to_open"


def submit_proof(
    db: Session,
    memo: DealMemo,
    fields: dict[str, Any],
    now: datetime,
    *,
    store: FileStore | None = None,
    file_ids: Sequence[uuid.UUID] = (),
    uploader_account_id: uuid.UUID | None = None,
    reuse_checked: bool = False,
    limited_since: datetime | None = None,
) -> DeliverableProof:
    """Record the creator's evidence, and mark that work has started.

    Evidence is a link, files (D-065), or both; never neither. Files are
    attached in the same transaction as the proof, so a proof never exists
    with half its files.

    Raises MemoStatusConflict unless the memo is accepted,
    ProofAlreadyDecided while another submission waits for review,
    DraftNotApproved on a deal with a draft review and no approved draft, and
    ProofAlreadyUsed when the post or a file is on another of the creator's
    deals and they have not said, by `reuse_checked`, that they know.

    The memo's row is locked and read again first: two submissions at once
    would otherwise both find nothing waiting, and the database's rule of one
    open submission would refuse the second as a raw error, a 500. Locked,
    the second waits, then sees the first, or a memo cancelled meanwhile.
    """
    db.scalars(
        select(DealMemo)
        .where(DealMemo.id == memo.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    if memo.status != "accepted":
        db.rollback()
        raise MemoStatusConflict("Proof can only be submitted for an accepted memo.")

    open_submission = db.scalars(
        select(DeliverableProof).where(
            DeliverableProof.deal_memo_id == memo.id,
            DeliverableProof.status == "submitted",
        )
    ).first()
    if open_submission is not None:
        db.rollback()
        raise ProofAlreadyDecided("This memo already has proof waiting for review.")

    # A deal agreed with a draft review posts only what the brand approved
    # (item 27, D-140): proof waits for an approved draft, the clock's
    # approval included, read here under the memo's lock without writing.
    approved_draft = None
    if memo.draft_review:
        approved_draft = draft_rules.approved_among(memo, drafts.drafts_of(db, memo), now)
        if approved_draft is None:
            db.rollback()
            raise DraftNotApproved()

    if not fields.get("content_url") and not file_ids:
        db.rollback()
        raise ProofNeedsEvidence()
    if file_ids and (store is None or uploader_account_id is None):
        raise ValueError("attaching files needs the store and the uploader")
    if not reuse_checked:
        try:
            proof_reuse.refuse_unchecked(
                db,
                memo,
                content_url=fields.get("content_url"),
                file_ids=file_ids,
                limited_since=limited_since,
            )
        except DomainError:
            db.rollback()
            raise

    proof = DeliverableProof(
        deal_memo_id=memo.id,
        status="submitted",
        created_at=now,
        updated_at=now,
        **fields,
    )
    db.add(proof)
    db.flush()  # the record names the submission, so it needs its id
    files = []
    if file_ids and store is not None and uploader_account_id is not None:
        try:
            files = proof_file_service.attach(
                db, store, memo, list(file_ids), uploader_account_id, now, proof=proof
            )
        except DomainError:
            db.rollback()
            raise
    # The link and note are typed, so the record keeps their fingerprints.
    record.append(
        db,
        memo,
        kind="proof_submitted",
        actor_role="creator",
        now=now,
        facts={
            "proof_id": str(proof.id),
            "format": proof.format,
            "disclosure_confirmed": proof.disclosure_confirmed,
            "content_url_sha256": (
                record.fingerprint(proof.content_url) if proof.content_url else None
            ),
            "note_sha256": record.fingerprint(proof.note) if proof.note else None,
            # Each file as declared and as S3 enforced it on upload (D-065).
            # Only when there are files, so a link-only entry reads as before.
            **({"files": proof_file_service.record_facts(files)} if files else {}),
            # The draft this work follows, so what was approved can be held
            # up against what was posted (item 27). Only on such deals.
            **(
                {
                    "draft_id": str(approved_draft.id),
                    "draft_body_sha256": record.fingerprint(approved_draft.body),
                }
                if approved_draft is not None
                else {}
            ),
        },
    )
    # The line between a cancellation that counts and one that does not (D-026,
    # and D-255 for a brand sent only what it could not open).
    if memo.work_started_at is None:
        memo.work_started_at = now
        memo.updated_at = now
    _notify_other_side(db, memo, to="brand", notification_type="proof_submitted", now=now)
    db.commit()
    db.refresh(proof)
    return proof


def _history(db: Session, memo: DealMemo) -> list[DeliverableProof]:
    return list(
        db.scalars(
            select(DeliverableProof).where(DeliverableProof.deal_memo_id == memo.id)
        ).all()
    )


def settle_if_overdue(
    db: Session,
    memo: DealMemo,
    proof: DeliverableProof,
    now: datetime,
    history: Sequence[DeliverableProof] | None = None,
) -> DeliverableProof:
    """Approve a submission whose window has passed, and say so.

    Called whenever a submission is read or acted on, so the outcome never
    depends on a scheduled job having run. Pass `history` when the memo's
    submissions are already loaded; otherwise they are read here.

    Never while there is nothing in it to open (D-252).

    Only if the deal was still agreed at the deadline: a proof left waiting
    when the deal was cancelled is never approved by the clock (D-146, as
    for drafts, D-140). That is decided first, on the memo as read, so a
    refused approval takes no lock (and no query at all when `history` is
    passed).

    Then the memo and the proof are locked, in that order (`_lock_for_answer`,
    the order every move on a deal takes), and both are read again before
    anything is written: a revision request or an approval that landed
    meanwhile is never overwritten by a stale copy, and a payment is never
    opened for proof that was sent back. Reading again replaces the memo's
    and the proof's loaded values, so a caller flushes its own changes to
    either first.
    """
    if proof.status != "submitted":
        return proof
    deadline = answer_deadline(
        memo, proof, history if history is not None else _history(db, memo)
    )
    if deadline is None or now < deadline or not draft_rules.agreed_at(memo, deadline):
        return proof
    _lock_for_answer(db, memo, proof)
    if proof.status != "submitted" or not draft_rules.agreed_at(memo, deadline):
        return proof
    proof.status = "approved"
    proof.approved_at = deadline
    proof.auto_approved = True
    proof.updated_at = now
    # Took effect at the deadline; recorded now, when it was noticed. The
    # record shows both rather than pretending we saw it at the time.
    record.append(
        db,
        memo,
        kind="proof_auto_approved",
        actor_role="system",
        now=now,
        occurred_at=proof.approved_at,
        facts={"proof_id": str(proof.id)},
    )
    # Both sides: the creator's work is accepted, and the brand now owes for it.
    for side in ("creator", "brand"):
        _notify_other_side(
            db, memo, to=side, notification_type="proof_auto_approved", now=now
        )
    # Approval is what starts the payment clock (D-027). Opened here, in
    # the same transaction, so a memo can never be approved without the
    # payment it is owed existing.
    payments.open_on_approval(db, memo, approved_at=proof.approved_at, now=now)
    db.commit()
    db.refresh(proof)
    return proof


def _lock_for_answer(db: Session, memo: DealMemo, proof: DeliverableProof) -> None:
    """Lock the memo, then the proof, and read both again.

    One order for every move on a submission (the clock, an approval, a
    revision request), the order submitting proof, giving feedback and the
    draft service already take, so no two of them can deadlock.
    """
    db.scalars(
        select(DealMemo)
        .where(DealMemo.id == memo.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    db.refresh(proof, with_for_update=True)


def _still_agreed(db: Session, memo: DealMemo) -> None:
    """Raise MemoStatusConflict once the deal has ended: proof on a cancelled
    deal is never answered, so no payment opens on it (D-146)."""
    if memo.status != "accepted":
        db.rollback()
        raise MemoStatusConflict("Only proof on an agreed deal can be answered.")


def approve_proof(
    db: Session, memo: DealMemo, proof: DeliverableProof, now: datetime
) -> DeliverableProof:
    """The brand approves. Raises ProofAlreadyDecided if it is settled."""
    # Locked and read again before the check: two moves at once would both
    # pass it, and the last write would silently win (review audit, 4 Oct).
    # Approval opens the payment clock, so approving while changes are being
    # requested would leave a payment running on proof sent back.
    _lock_for_answer(db, memo, proof)
    settle_if_overdue(db, memo, proof, now)
    if proof.status != "submitted":
        db.rollback()
        raise ProofAlreadyDecided()
    _still_agreed(db, memo)

    proof.status = "approved"
    proof.approved_at = now
    proof.updated_at = now
    record.append(
        db,
        memo,
        kind="proof_approved",
        actor_role="brand",
        now=now,
        facts={"proof_id": str(proof.id)},
    )
    _notify_other_side(
        db, memo, to="creator", notification_type="proof_approved", now=now
    )
    payments.open_on_approval(db, memo, approved_at=now, now=now)
    db.commit()
    db.refresh(proof)
    return proof


def request_revision(
    db: Session, memo: DealMemo, proof: DeliverableProof, note: str, now: datetime
) -> DeliverableProof:
    """The brand asks for a change, which lets the creator submit again.

    Raises ProofAlreadyDecided once it is settled, MemoStatusConflict once the
    deal has ended, and RevisionAlreadyUsed when the agreed window is over and
    a change was already asked for after it (D-252).
    """
    # Locked and read again before the check: two moves at once would both
    # pass it, and the last write would silently win (review audit, 4 Oct).
    _lock_for_answer(db, memo, proof)
    settle_if_overdue(db, memo, proof, now)
    if proof.status != "submitted":
        db.rollback()
        raise ProofAlreadyDecided()
    _still_agreed(db, memo)
    if not may_ask_for_changes(memo, proof, _history(db, memo), now):
        db.rollback()
        raise RevisionAlreadyUsed()

    proof.status = "revision_requested"
    proof.revision_note = note
    proof.updated_at = now
    # Written even when unchanged, or the database stamps its own time:
    # `may_ask_for_changes` reads this as the moment the brand asked.
    flag_modified(proof, "updated_at")
    record.append(
        db,
        memo,
        kind="proof_revision_requested",
        actor_role="brand",
        now=now,
        facts={"proof_id": str(proof.id), "note_sha256": record.fingerprint(note)},
    )
    _notify_other_side(
        db, memo, to="creator", notification_type="proof_revision_requested", now=now
    )
    db.commit()
    db.refresh(proof)
    return proof


def send_back_unopenable(
    db: Session, memo_id: uuid.UUID, proof_id: uuid.UUID, now: datetime
) -> bool:
    """Send a proof back to its creator once nothing in it can ever be opened.

    Called when one of its files is refused; does not commit. One proof waits
    at a time and silence never approves this one, so left waiting it would
    keep the creator from sending another, and from being paid, for as long
    as the brand stayed away (D-252). It is our act, not the brand's: it uses
    up no request, restarts no clock and is no answer of the brand's.

    The memo is locked before the files are read, so two of them refused at
    the same moment are counted one after the other.
    """
    memo = db.scalars(
        select(DealMemo)
        .where(DealMemo.id == memo_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    proof = db.get_one(DeliverableProof, proof_id)
    db.refresh(proof, with_for_update=True)
    if (
        proof.status != "submitted"
        or memo.status != "accepted"
        or not cannot_be_opened(proof)
    ):
        return False
    proof.status = "revision_requested"
    proof.updated_at = now
    flag_modified(proof, "updated_at")
    record.append(
        db,
        memo,
        kind="proof_revision_requested",
        actor_role="system",
        now=now,
        facts={"proof_id": str(proof.id), "reason": NOTHING_TO_OPEN},
    )
    _notify_other_side(
        db,
        memo,
        to="creator",
        notification_type="proof_revision_requested",
        now=now,
        reason=NOTHING_TO_OPEN,
    )
    return True


def list_for_memo(db: Session, memo: DealMemo, now: datetime) -> list[DeliverableProof]:
    """Every submission for a memo, newest first, settled if overdue."""
    proofs = list(
        db.scalars(
            select(DeliverableProof)
            .where(DeliverableProof.deal_memo_id == memo.id)
            .order_by(DeliverableProof.created_at.desc())
        ).all()
    )
    for proof in proofs:
        settle_if_overdue(db, memo, proof, now, history=proofs)
    return proofs


def get_for_memo(
    db: Session, memo: DealMemo, proof_id: uuid.UUID, now: datetime
) -> DeliverableProof:
    proof = db.scalars(
        select(DeliverableProof).where(
            DeliverableProof.id == proof_id, DeliverableProof.deal_memo_id == memo.id
        )
    ).first()
    if proof is None:
        raise ProofNotFound()
    return settle_if_overdue(db, memo, proof, now)
