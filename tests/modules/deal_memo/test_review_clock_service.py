"""The hourly job that approves what a brand left unanswered (D-025, D-244).

Nobody opens the deal in these tests before the job runs: that is the fault
it fixes. Races between the clock and an answer are in
test_proof_clock_concurrency.py and test_content_draft_concurrency.py; here,
two runs at once.
"""

import logging
import uuid
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy import select

from app.db.session import SessionLocal
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.brand_team import BrandMember
from app.modules.deal_memo import proof_service, record_service
from app.modules.deal_memo import review_clock_service as clock_job
from app.modules.deal_memo.draft_models import ContentDraft
from app.modules.deal_memo.draft_rules import answer_deadline
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.proof_models import DeliverableProof
from app.modules.deal_memo.proof_rules import answer_deadline as proof_deadline
from app.modules.notifications.models import Notification
from app.modules.payment_status.models import PaymentStatus
from tests.deal_flow import (
    MEMOS_URL,
    User,
    accepted_memo,
    brand_user,
    creator_user,
    link_for,
)
from tests.factories import create_account
from tests.modules.conftest import CONCURRENCY_NOW
from tests.modules.payment_status.test_payment_concurrency import run_at_once

# The clock starts 17 Sep 2026, 17:30 IST: 7 whole days end at the midnight
# that starts 25 Sep in Tamil Nadu (D-025).
DEADLINE = datetime(2026, 9, 24, 18, 30, tzinfo=UTC)


@pytest.fixture
def brand(db, clock) -> User:
    return brand_user(db, clock)


@pytest.fixture
def creator(db, clock) -> User:
    return creator_user(db, clock)


def run(db, now: datetime) -> clock_job.ClockRun:
    return clock_job.approve_overdue(lambda: nullcontext(db), lambda: now)


def submit(client, creator: User, memo_id: str) -> str:
    response = client.post(
        f"{MEMOS_URL}/{memo_id}/proof",
        json={
            "content_url": link_for(memo_id),
            "format": "reel",
            "disclosure_confirmed": True,
        },
        headers=creator.headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def ask_for_a_fix(client, brand: User, memo_id: str, proof_id: str) -> None:
    response = client.post(
        f"{MEMOS_URL}/{memo_id}/proof/{proof_id}/request-revision",
        json={"note": "Please add the ad label."},
        headers=brand.headers,
    )
    assert response.status_code == 200, response.text


def proof_of(db, proof_id: str) -> DeliverableProof:
    db.expire_all()
    return db.get_one(DeliverableProof, uuid.UUID(proof_id))


def payment_of(db, memo_id: str) -> PaymentStatus | None:
    return db.scalars(
        select(PaymentStatus).where(PaymentStatus.deal_memo_id == uuid.UUID(memo_id))
    ).first()


def told(db, user: User, kind: str) -> int:
    return len(
        db.scalars(
            select(Notification.id).where(
                Notification.account_id == user.account_id,
                Notification.notification_type == kind,
            )
        ).all()
    )


def todos(client, user: User) -> list[str]:
    response = client.get("/api/v1/me/attention", headers=user.headers)
    assert response.status_code == 200, response.text
    return [item["kind"] for item in response.json()["items"]]


# --- proof --------------------------------------------------------------------------


def test_work_nobody_opened_is_approved_and_both_sides_are_told(
    client, db, clock, brand, creator
):
    memo_id = accepted_memo(client, brand, creator)
    proof_id = submit(client, creator, memo_id)
    clock.advance(timedelta(days=8))

    done = run(db, DEADLINE)

    assert done.proofs >= 1
    assert done.failed == 0
    proof = proof_of(db, proof_id)
    assert (proof.status, proof.auto_approved, proof.approved_at) == (
        "approved",
        True,
        DEADLINE,
    )
    payment = payment_of(db, memo_id)
    assert payment is not None
    assert payment.amount_paise == 800_000
    assert told(db, creator, "proof_auto_approved") == 1
    assert told(db, brand, "proof_auto_approved") == 1
    assert todos(client, brand) == ["pay_creator"]


def test_one_second_before_the_deadline_it_still_waits(client, db, clock, brand, creator):
    memo_id = accepted_memo(client, brand, creator)
    proof_id = submit(client, creator, memo_id)

    run(db, DEADLINE - timedelta(seconds=1))

    assert proof_of(db, proof_id).status == "submitted"
    assert payment_of(db, memo_id) is None
    assert told(db, brand, "proof_auto_approved") == 0


def test_a_second_run_tells_nobody_twice(client, db, clock, brand, creator):
    memo_id = accepted_memo(client, brand, creator)
    submit(client, creator, memo_id)
    run(db, DEADLINE)

    again = run(db, DEADLINE + timedelta(hours=1))

    assert (again.proofs, again.drafts, again.failed) == (0, 0, 0)
    assert told(db, creator, "proof_auto_approved") == 1
    assert told(db, brand, "proof_auto_approved") == 1


def test_a_third_submission_is_approved_on_the_clock_the_second_started(
    client, db, clock, brand, creator
):
    """Younger than the window at the deadline, so its own age must not hide it."""
    memo_id = accepted_memo(client, brand, creator)
    ask_for_a_fix(client, brand, memo_id, submit(client, creator, memo_id))
    second = submit(client, creator, memo_id)
    clock.advance(timedelta(days=5))
    ask_for_a_fix(client, brand, memo_id, second)
    third = submit(client, creator, memo_id)

    run(db, DEADLINE)

    assert proof_of(db, third).approved_at == DEADLINE


def test_one_sent_after_that_clock_ran_out_waits_two_whole_days(
    client, db, clock, brand, creator
):
    """The job approved it within the hour, before anyone could look (D-252)."""
    memo_id = accepted_memo(client, brand, creator)
    ask_for_a_fix(client, brand, memo_id, submit(client, creator, memo_id))
    ask_for_a_fix(client, brand, memo_id, submit(client, creator, memo_id))
    clock.now = DEADLINE + timedelta(days=10)
    third = submit(client, creator, memo_id)

    early = run(db, DEADLINE + timedelta(days=13, minutes=-1))
    due = run(db, DEADLINE + timedelta(days=13))

    assert (early.proofs, due.proofs) == (0, 1)
    assert proof_of(db, third).approved_at == DEADLINE + timedelta(days=13)


def test_a_deal_ended_before_the_deadline_is_left_alone(
    client, db, clock, brand, creator
):
    memo_id = accepted_memo(client, brand, creator)
    proof_id = submit(client, creator, memo_id)
    ended = client.post(f"{MEMOS_URL}/{memo_id}/withdraw", headers=creator.headers)
    assert ended.status_code == 200, ended.text

    run(db, DEADLINE + timedelta(days=30))

    assert proof_of(db, proof_id).status == "submitted"
    assert payment_of(db, memo_id) is None


def test_a_deal_ended_after_the_deadline_still_owes(client, db, clock, brand, creator):
    memo_id = accepted_memo(client, brand, creator)
    proof_id = submit(client, creator, memo_id)
    memo = db.get_one(DealMemo, uuid.UUID(memo_id))
    memo.status = "cancelled"
    memo.cancellation_kind = "cancelled_by_creator"
    memo.cancelled_at = DEADLINE + timedelta(minutes=1)
    db.commit()

    run(db, DEADLINE + timedelta(minutes=5))

    assert proof_of(db, proof_id).approved_at == DEADLINE
    assert payment_of(db, memo_id) is not None


def test_every_page_is_read(client, db, clock, brand, creator, monkeypatch):
    monkeypatch.setattr(clock_job, "PAGE", 1)
    proofs = []
    for _ in range(3):
        memo_id = accepted_memo(client, brand, creator)
        proofs.append(submit(client, creator, memo_id))

    run(db, DEADLINE)

    assert [proof_of(db, p).status for p in proofs] == ["approved"] * 3


def test_one_that_fails_is_logged_without_its_contents_and_the_rest_go_on(
    client, db, clock, brand, creator, monkeypatch, caplog
):
    first, second = (
        submit(client, creator, accepted_memo(client, brand, creator)) for _ in range(2)
    )
    real = proof_service.settle_if_overdue

    def broken_for_first(session, memo, proof, now):
        if str(proof.id) == first:
            raise RuntimeError("fee 800000 for @someone")
        return real(session, memo, proof, now)

    monkeypatch.setattr(proof_service, "settle_if_overdue", broken_for_first)
    with caplog.at_level(logging.INFO, logger=clock_job.__name__):
        done = run(db, DEADLINE)

    assert done.failed == 1
    assert proof_of(db, second).status == "approved"
    assert proof_of(db, first).status == "submitted"
    [error] = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert first in error
    assert "RuntimeError" in error
    assert "800000" not in caplog.text


@pytest.mark.parametrize("broken", [DeliverableProof, ContentDraft])
def test_when_one_kind_cannot_be_looked_for_the_other_is_still_approved(
    client, db, clock, brand, creator, monkeypatch, caplog, broken
):
    draft_id = show_draft(
        client, creator, accepted_memo(client, brand, creator, draft_review=True)
    )
    proof_id = submit(client, creator, accepted_memo(client, brand, creator))
    real = clock_job._maybe_due

    def one_fails(sessions, model, now):
        if model is broken:
            raise TimeoutError("statement timeout near 800000")
        return real(sessions, model, now)

    monkeypatch.setattr(clock_job, "_maybe_due", _as_generator(one_fails))
    with (
        caplog.at_level(logging.INFO, logger=clock_job.__name__),
        pytest.raises(TimeoutError),
    ):
        run(db, DEADLINE)

    db.expire_all()
    draft = db.get_one(ContentDraft, draft_id).status
    left = {"submitted", "approved"}
    assert {draft, proof_of(db, proof_id).status} == left
    assert (draft == "submitted") is (broken is ContentDraft)
    assert f"review_clock.search_failed kind={broken.__tablename__}" in caplog.text
    assert "800000" not in caplog.text


def _as_generator(search):
    """The real search is a generator: what stops it stops the first `next`."""

    def generate(sessions, model, now):
        yield from search(sessions, model, now)

    return generate


def test_the_record_says_when_it_was_noticed_not_when_the_run_began(
    client, db, clock, brand, creator
):
    """A replayed run repeats its first input; an entry stamped with it could
    fall beneath a checkpoint already sealed, a false sign of tampering."""
    memo_id = accepted_memo(client, brand, creator)
    submit(client, creator, memo_id)
    began, noticed = DEADLINE + timedelta(minutes=5), DEADLINE + timedelta(days=2)
    times = iter([began])

    clock_job.approve_overdue(lambda: nullcontext(db), lambda: next(times, noticed))

    [entry] = [
        e
        for e in record_service.entries_for(db, uuid.UUID(memo_id))
        if e.kind == "proof_auto_approved"
    ]
    assert entry.recorded_at == noticed
    assert entry.occurred_at == DEADLINE


@pytest.mark.parametrize(
    ("role", "proof_heard", "draft_heard"),
    [("finance", 1, 0), ("campaigns", 0, 1)],
)
def test_the_member_whose_work_it_is_hears_of_it(
    client, db, clock, brand, creator, role, proof_heard, draft_heard
):
    """D-148: finance pays for approved work; campaigns follows the draft."""
    brand_row = db.scalars(
        select(Brand).where(Brand.account_id == brand.account_id)
    ).one()
    member = create_account(db, "brand")
    db.add(
        BrandMember(
            brand_id=brand_row.id,
            account_id=member.id,
            role=role,
            first_name="Ravi",
        )
    )
    db.commit()
    submit(client, creator, accepted_memo(client, brand, creator))
    show_draft(client, creator, accepted_memo(client, brand, creator, draft_review=True))

    run(db, DEADLINE)

    user = User(member.id, "brand", clock)
    assert told(db, user, "proof_auto_approved") == proof_heard
    assert told(db, user, "draft_auto_approved") == draft_heard


@pytest.mark.parametrize("kind", ["draft", "proof"])
def test_a_member_who_answered_too_late_is_told_the_clock_approved_it(
    client, db, clock, brand, creator, kind
):
    """Whoever acts is not told of their own act; this was the clock's."""
    member = create_account(db, "brand")
    brand_row = db.scalars(
        select(Brand).where(Brand.account_id == brand.account_id)
    ).one()
    # An admin judges both and pays, so hears of both.
    db.add(
        BrandMember(
            brand_id=brand_row.id, account_id=member.id, role="admin", first_name="Ravi"
        )
    )
    db.commit()
    memo_id = accepted_memo(client, brand, creator, draft_review=kind == "draft")
    path = (
        f"drafts/{show_draft(client, creator, memo_id)}"
        if kind == "draft"
        else f"proof/{submit(client, creator, memo_id)}"
    )
    clock.now = DEADLINE
    user = User(member.id, "brand", clock)

    late = client.post(f"{MEMOS_URL}/{memo_id}/{path}/approve", headers=user.headers)

    assert late.status_code == 409, late.text
    assert told(db, user, f"{kind}_auto_approved") == 1


def test_two_runs_at_once_approve_once(committed_memo):
    """Only this proof is settled here: a whole run would reach committed
    rows that are not this test's."""
    with SessionLocal() as session:
        proof = proof_service.submit_proof(
            session,
            session.get_one(DealMemo, committed_memo),
            {"content_url": link_for(str(committed_memo)), "format": "reel"},
            CONCURRENCY_NOW,
        )
        proof_id = proof.id
    at = CONCURRENCY_NOW + timedelta(days=60)
    try:
        results = run_at_once(lambda s: clock_job._settle_proof(s, proof_id, at), 4)

        assert results == [True] * 4
        with SessionLocal() as session:
            kinds = [e.kind for e in record_service.entries_for(session, committed_memo)]
            paid = session.scalars(
                select(PaymentStatus).where(PaymentStatus.deal_memo_id == committed_memo)
            ).all()
        assert kinds.count("proof_auto_approved") == 1
        assert len(paid) == 1
    finally:
        with SessionLocal() as session:
            for payment in session.scalars(
                select(PaymentStatus).where(PaymentStatus.deal_memo_id == committed_memo)
            ):
                session.delete(payment)
            session.commit()


# --- drafts -------------------------------------------------------------------------


def show_draft(client, creator: User, memo_id: str) -> uuid.UUID:
    response = client.post(
        f"{MEMOS_URL}/{memo_id}/drafts",
        json={"body": "Pongal at home, the Madurai way. #ad"},
        headers=creator.headers,
    )
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["id"])


def test_a_draft_nobody_opened_is_approved_and_both_sides_are_told(
    client, db, clock, brand, creator
):
    memo_id = accepted_memo(client, brand, creator, draft_review=True)
    draft_id = show_draft(client, creator, memo_id)

    done = run(db, DEADLINE)

    assert done.drafts >= 1
    db.expire_all()
    draft = db.get_one(ContentDraft, draft_id)
    assert (draft.status, draft.auto_approved, draft.approved_at) == (
        "approved",
        True,
        DEADLINE,
    )
    assert told(db, creator, "draft_auto_approved") == 1
    assert told(db, brand, "draft_auto_approved") == 1


def test_a_draft_whose_images_are_not_ready_is_never_approved(
    client, db, clock, brand, creator
):
    memo_id = accepted_memo(client, brand, creator, draft_review=True)
    draft_id = show_draft(client, creator, memo_id)
    db.get_one(ContentDraft, draft_id).images_ready_at = None
    db.commit()

    run(db, DEADLINE + timedelta(days=30))

    db.expire_all()
    assert db.get_one(ContentDraft, draft_id).status == "submitted"


# --- the search is never narrower than the rule ---------------------------------------


@given(
    start=st.integers(0, 730 * 24 * 60).map(
        lambda minutes: datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=minutes)
    ),
    gaps=st.lists(st.integers(1, 40 * 24 * 60), max_size=4),
    window=st.integers(1, 30),
)
def test_a_deadline_is_always_later_than_the_first_submission_plus_the_window(
    start, gaps, window
):
    """What `_maybe_due` searches by. Were this false, due work could be missed."""
    sent = [start]
    for gap in gaps:
        sent.append(sent[-1] + timedelta(minutes=gap))
    history = [DeliverableProof(id=uuid.uuid4(), created_at=moment) for moment in sent]
    memo = DealMemo(approval_window_days=window)

    deadline = proof_deadline(memo, history[-1], history)

    assert deadline > start + timedelta(days=window)


@given(
    start=st.integers(0, 730 * 24 * 60).map(
        lambda minutes: datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=minutes)
    ),
    gaps=st.lists(st.integers(1, 40 * 24 * 60), max_size=4),
    window=st.integers(1, 30),
)
def test_a_drafts_deadline_is_later_than_the_first_one_plus_the_window_too(
    start, gaps, window
):
    sent = [start]
    for gap in gaps:
        sent.append(sent[-1] + timedelta(minutes=gap))
    history = [
        ContentDraft(id=uuid.uuid4(), created_at=moment, images_ready_at=moment)
        for moment in sent
    ]
    memo = DealMemo(approval_window_days=window)

    deadline = answer_deadline(memo, history[-1], history)

    assert deadline is not None
    assert deadline > start + timedelta(days=window)
