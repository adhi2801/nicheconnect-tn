"""Sending a broken proof back, and leaving time for a fix, when two things
happen at the same moment (D-252). Real, committed connections, every write held
open (`slow_writes`), as in the other concurrency tests."""

import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import delete, func, select

from app.core.storage import MemoryFileStore
from app.db.session import SessionLocal
from app.modules.deal_memo import proof_cleaning_service as cleaning
from app.modules.deal_memo import proof_service, record_service
from app.modules.deal_memo import service as memos
from app.modules.deal_memo.exceptions import (
    FixAwaited,
    MemoStatusConflict,
    ProofAlreadyDecided,
    ProofAwaitingAnswer,
)
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.proof_models import DeliverableProof, ProofFile
from app.modules.notifications.models import Notification
from tests.modules.conftest import CONCURRENCY_NOW as NOW
from tests.modules.payment_status.test_payment_concurrency import run_at_once, split

FILES = 4


@pytest.fixture
def unreadable_proof(committed_memo) -> Iterator[tuple[uuid.UUID, list[uuid.UUID]]]:
    """A proof of files alone, each gone from the store: every one is refused."""
    with SessionLocal() as session:
        memo = session.get_one(DealMemo, committed_memo)
        uploader = memos._creator_account_id(
            session, session.get_one(memos.Application, memo.application_id)
        )
        proof = DeliverableProof(
            deal_memo_id=committed_memo,
            format="post",
            status="submitted",
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(proof)
        session.flush()
        files = [
            ProofFile(
                deal_memo_id=committed_memo,
                proof_id=proof.id,
                uploader_account_id=uploader,
                storage_key=f"proof-files/incoming/{uuid.uuid4()}",
                content_type="image/jpeg",
                size_bytes=100,
                sha256="0" * 64,
                status="attached",
                position=place,
                attached_at=NOW,
                created_at=NOW,
                updated_at=NOW,
            )
            for place in range(FILES)
        ]
        session.add_all(files)
        session.commit()
        ids = (proof.id, [file.id for file in files])
    try:
        yield ids
    finally:
        with SessionLocal() as session:
            session.execute(
                delete(ProofFile).where(ProofFile.deal_memo_id == committed_memo)
            )
            session.commit()


def kinds_of(memo_id: uuid.UUID) -> list[str]:
    with SessionLocal() as session:
        entries = record_service.entries_for(session, memo_id)
        assert record_service.verify(session.get_one(DealMemo, memo_id), entries).intact
        return [entry.kind for entry in entries]


def test_files_refused_at_the_same_moment_send_the_proof_back_once(
    committed_memo, unreadable_proof, slow_writes
):
    """Counted without the lock, each would see another still waiting, and nobody
    would send it back."""
    proof_id, file_ids = unreadable_proof
    queue = list(file_ids)

    results = run_at_once(
        lambda s: cleaning.clean_one(s, MemoryFileStore(), queue.pop(), lambda: NOW),
        FILES,
    )

    assert results == [cleaning.REJECTED] * FILES
    with SessionLocal() as session:
        assert session.get_one(DeliverableProof, proof_id).status == "revision_requested"
        told = session.scalar(
            select(func.count(Notification.id)).where(
                Notification.notification_type == "proof_revision_requested",
                Notification.application_id
                == session.get_one(DealMemo, committed_memo).application_id,
            )
        )
    assert told == 1
    assert kinds_of(committed_memo).count("proof_revision_requested") == 1


def test_a_brand_asking_and_cancelling_at_once_never_ends_the_deal(
    committed_memo, slow_writes
):
    """Whichever lands first, the creator still has the time to send the fix."""
    with SessionLocal() as session:
        proof_id = proof_service.submit_proof(
            session,
            session.get_one(DealMemo, committed_memo),
            {"content_url": "https://www.instagram.com/reel/fix/", "format": "reel"},
            NOW,
        ).id

    def ask(session):
        return proof_service.request_revision(
            session,
            session.get_one(DealMemo, committed_memo),
            session.get_one(DeliverableProof, proof_id),
            "Add the ad label.",
            NOW,
        )

    def cancel(session):
        return memos.change_status(
            session,
            session.get_one(DealMemo, committed_memo),
            "cancelled",
            NOW,
            actor="brand",
        )

    moves = [ask, cancel, ask, cancel]
    results = run_at_once(lambda s: moves.pop()(s), 4)

    won, _, unexpected = split(
        results,
        (FixAwaited, ProofAwaitingAnswer, ProofAlreadyDecided, MemoStatusConflict),
    )
    assert unexpected == [], f"a raw error reached the caller: {unexpected}"
    assert won == 1
    with SessionLocal() as session:
        assert session.get_one(DealMemo, committed_memo).status == "accepted"
