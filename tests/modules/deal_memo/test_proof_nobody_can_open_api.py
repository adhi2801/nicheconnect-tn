"""Silence never approves what the brand could not open, and asking for a fix
is not a way out of paying (D-252)."""

from collections.abc import Iterator
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.core import storage
from app.core.clock import IST
from app.modules.deal_memo import proof_cleaning_service as cleaning
from app.modules.deal_memo import review_clock_jobs
from app.modules.deal_memo.draft_models import ContentDraft
from app.modules.deal_memo.record_models import DealRecordEntry
from app.modules.deal_memo.response_times import WORK_REVIEWED, waits
from tests.deal_flow import (
    MEMOS_URL,
    NOTIFICATIONS_URL,
    accepted_memo,
    brand_user,
    creator_user,
)
from tests.modules.deal_memo.test_proof_api import (
    ask,
    assert_problem,
    latest,
    sent_back_twice,
    submit,
)
from tests.modules.deal_memo.test_proof_cleaning import photo, submitted, upload

BROKEN = (b"this is not a picture", "image/jpeg")
BROKEN_TOO = (b"nor is this", "image/png")
CALENDAR_LINE = "Proof approves itself"


@pytest.fixture(autouse=True)
def empty_store() -> Iterator[None]:
    storage.memory_store().clear()
    yield
    storage.memory_store().clear()


@pytest.fixture
def deal(client, db, clock):
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    return brand, creator, accepted_memo(client, brand, creator)


def clean(db, clock) -> None:
    cleaning.clean_attached(db, storage.memory_store(), lambda: clock.now)


def cancel(client, user, memo_id: str, move: str = "cancel"):
    return client.post(f"{MEMOS_URL}/{memo_id}/{move}", headers=user.headers)


def review_items(client, brand) -> list[dict]:
    body = client.get("/api/v1/me/attention", headers=brand.headers).json()
    return [item for item in body["items"] if item["kind"] == "review_proof"]


# --- nothing to open ----------------------------------------------------------------


def test_silence_never_approves_files_still_being_checked(client, db, clock, deal):
    brand, creator, memo_id = deal
    submitted(client, clock, creator, memo_id, (photo(), "image/jpeg"))

    clock.advance(timedelta(days=60))

    assert latest(client, brand, memo_id)["status"] == "submitted"
    # The brand is still asked to look, with no day to be approved by.
    [item] = review_items(client, brand)
    assert item["due_on"] is None
    page = client.get(f"{MEMOS_URL}/{memo_id}/calendar.ics", headers=brand.headers)
    assert page.status_code == 200, page.text
    assert CALENDAR_LINE not in page.text


def test_a_proof_nobody_can_open_goes_back_to_its_creator(client, db, clock, deal):
    """Left waiting, it would block the next one for as long as the brand is away."""
    brand, creator, memo_id = deal
    submitted(client, clock, creator, memo_id, BROKEN, BROKEN_TOO)
    clean(db, clock)

    proof = latest(client, creator, memo_id)
    assert (proof["status"], proof["sent_back_unopened"]) == ("revision_requested", True)
    assert proof["revision_note"] is None
    [notice] = [
        item
        for item in client.get(NOTIFICATIONS_URL, headers=creator.headers).json()["items"]
        if item["notification_type"] == "proof_revision_requested"
    ]
    assert notice["details"]["reason"] == "nothing_to_open"
    assert review_items(client, brand) == []
    entry = db.scalars(
        select(DealRecordEntry).where(
            DealRecordEntry.deal_memo_id == memo_id,
            DealRecordEntry.kind == "proof_revision_requested",
        )
    ).one()
    assert (entry.actor_role, entry.facts["reason"]) == ("system", "nothing_to_open")
    # The creator sends it again at once, and that one is judged as usual.
    clock.advance(timedelta(minutes=1))
    assert submit(client, creator, memo_id).status_code == 201


def test_a_link_beside_broken_files_is_enough_to_judge(client, db, clock, deal):
    brand, creator, memo_id = deal
    file_id = upload(client, clock, creator, memo_id, *BROKEN)
    submit(client, creator, memo_id, file_ids=[file_id])
    clean(db, clock)

    assert latest(client, brand, memo_id)["status"] == "submitted"


def test_a_proof_the_brand_already_sent_back_is_not_sent_back_again(
    client, db, clock, deal
):
    """It asked while the file was being checked, and the check then refused it."""
    brand, creator, memo_id = deal
    submitted(client, clock, creator, memo_id, BROKEN)
    asked = ask(client, brand, memo_id, latest(client, brand, memo_id)["id"])
    assert asked.status_code == 200, asked.text
    clean(db, clock)

    proof = latest(client, creator, memo_id)
    assert proof["sent_back_unopened"] is False
    assert proof["revision_note"] == asked.json()["revision_note"]
    entries = db.scalars(
        select(DealRecordEntry).where(
            DealRecordEntry.deal_memo_id == memo_id,
            DealRecordEntry.kind == "proof_revision_requested",
        )
    ).all()
    assert [entry.actor_role for entry in entries] == ["brand"]


def test_a_brands_own_request_is_never_shown_as_ours(client, db, clock, deal):
    brand, creator, memo_id = deal
    proof = submit(client, creator, memo_id).json()
    ask(client, brand, memo_id, proof["id"])

    assert latest(client, creator, memo_id)["sent_back_unopened"] is False


def test_our_sending_back_is_no_answer_of_the_brands(client, db, clock, deal):
    """Or a broken file would make a slow brand look quick."""
    _, creator, memo_id = deal
    submitted(client, clock, creator, memo_id, BROKEN)
    clean(db, clock)

    entries = db.scalars(
        select(DealRecordEntry)
        .where(DealRecordEntry.deal_memo_id == memo_id)
        .order_by(DealRecordEntry.sequence)
    ).all()

    assert waits(entries, *WORK_REVIEWED) == []


def test_a_deal_already_ended_gets_nothing_sent_back(client, db, clock, deal):
    _, creator, memo_id = deal
    submitted(client, clock, creator, memo_id, BROKEN)
    assert cancel(client, creator, memo_id, "withdraw").status_code == 200
    clean(db, clock)

    assert latest(client, creator, memo_id)["status"] == "submitted"


def test_two_whole_days_count_from_when_a_file_could_be_opened(client, db, clock, deal):
    brand, creator, memo_id = deal
    submitted(client, clock, creator, memo_id, (photo(), "image/jpeg"))  # 17 Sep
    clock.now = datetime(2026, 9, 24, 12, 0, tzinfo=IST)  # its agreed last day
    clean(db, clock)

    clock.now = datetime(2026, 9, 26, 23, 59, tzinfo=IST)
    waiting = latest(client, brand, memo_id)["status"]
    [item] = review_items(client, brand)
    clock.now = datetime(2026, 9, 27, 0, 0, tzinfo=IST)

    assert (waiting, item["due_on"]) == ("submitted", "2026-09-26")
    assert latest(client, brand, memo_id)["status"] == "approved"


def test_the_two_days_start_when_the_file_is_ready_not_when_the_run_began(
    client, db, clock, deal, monkeypatch
):
    """A run may begin before midnight and finish after, or be replayed days late."""
    brand, creator, memo_id = deal
    submitted(client, clock, creator, memo_id, (photo(), "image/jpeg"))
    clock.now = datetime(2026, 9, 24, 23, 59, tzinfo=IST)
    store = storage.memory_store()
    write = store.write

    def write_past_midnight(*args, **kwargs):
        write(*args, **kwargs)
        clock.now = datetime(2026, 9, 25, 0, 1, tzinfo=IST)

    monkeypatch.setattr(store, "write", write_past_midnight)
    clean(db, clock)

    [item] = review_items(client, brand)

    assert item["due_on"] == "2026-09-27"


def test_files_left_unchecked_for_an_hour_raise_an_alarm(client, db, clock, deal, caplog):
    """Their creator is not paid until they are checked, and cannot tell why."""
    _, creator, memo_id = deal
    assert cleaning.warn_if_stuck(db, clock.now) is False
    submitted(client, clock, creator, memo_id, (photo(), "image/jpeg"))
    sent = clock.now

    assert cleaning.warn_if_stuck(db, sent + timedelta(hours=1)) is False
    assert cleaning.warn_if_stuck(db, sent + timedelta(hours=1, minutes=1)) is True
    [alarm] = [r for r in caplog.records if "proof_files.stuck" in r.getMessage()]
    assert alarm.levelname == "ERROR"
    assert alarm.getMessage() == "proof_files.stuck oldest_waiting_minutes=61"
    clean(db, clock)
    assert cleaning.warn_if_stuck(db, sent + timedelta(days=1)) is False


@pytest.mark.parametrize("fails", [False, True])
def test_the_hourly_job_asks_and_always_goes_on_to_the_approvals(monkeypatch, fails):
    """Another job than the one it watches, which could not say it had stopped."""
    calls = []

    def ask_if_stuck(db, now):
        calls.append("asked")
        if fails:
            raise RuntimeError("the database went away")

    monkeypatch.setattr(cleaning, "warn_if_stuck", ask_if_stuck)
    monkeypatch.setattr(
        review_clock_jobs.review_clock_service,
        "approve_overdue",
        lambda *args: calls.append("approved"),
    )

    review_clock_jobs.run()

    assert calls == ["asked", "approved"]


def test_work_approved_before_its_files_were_checked_awaits_no_fix(
    client, db, clock, deal
):
    """The brand judged it; what the check finds afterwards changes nothing."""
    brand, creator, memo_id = deal
    first = submit(client, creator, memo_id).json()
    ask(client, brand, memo_id, first["id"])
    clock.advance(timedelta(minutes=1))
    submitted(client, clock, creator, memo_id, BROKEN)
    waiting = latest(client, brand, memo_id)["id"]
    approved = client.post(
        f"{MEMOS_URL}/{memo_id}/proof/{waiting}/approve", headers=brand.headers
    )
    assert approved.status_code == 200, approved.text
    clean(db, clock)

    assert latest(client, brand, memo_id)["status"] == "approved"
    refused_for_a_fix = "fix_awaited" in cancel(client, brand, memo_id).text
    assert not refused_for_a_fix


def test_one_good_file_beside_a_broken_one_is_enough(client, db, clock, deal):
    brand, creator, memo_id = deal
    submitted(client, clock, creator, memo_id, BROKEN, (photo(), "image/jpeg"))
    clean(db, clock)

    clock.advance(timedelta(days=9))

    assert latest(client, brand, memo_id)["status"] == "approved"


def test_broken_proofs_never_use_the_brands_last_request(client, db, clock, deal):
    brand, creator, memo_id = deal
    sent_back_twice(client, clock, brand, creator, memo_id)
    clock.now = datetime(2026, 10, 5, 9, 0, tzinfo=IST)  # the window is over
    for _ in range(2):
        submitted(client, clock, creator, memo_id, BROKEN)
        clean(db, clock)
        clock.advance(timedelta(minutes=1))

    good = submit(client, creator, memo_id).json()

    assert good["changes_can_be_asked"] is True


def test_a_broken_proof_never_starts_the_brands_clock(client, db, clock, deal):
    """The brand's first real request still restarts it (D-025)."""
    brand, creator, memo_id = deal
    submitted(client, clock, creator, memo_id, BROKEN)
    clean(db, clock)
    clock.advance(timedelta(days=1))
    first = submit(client, creator, memo_id).json()  # 18 Sep
    clock.advance(timedelta(days=5))
    ask(client, brand, memo_id, first["id"])
    clock.advance(timedelta(minutes=1))
    submit(client, creator, memo_id)  # 23 Sep: a full window of its own

    [item] = review_items(client, brand)

    assert item["due_on"] == "2026-09-30"


def test_sending_back_files_still_being_checked_uses_the_request(client, db, clock, deal):
    """Or a brand could send each proof back in its first minute, for ever."""
    brand, creator, memo_id = deal
    sent_back_twice(client, clock, brand, creator, memo_id)
    clock.now = datetime(2026, 10, 5, 9, 0, tzinfo=IST)
    submitted(client, clock, creator, memo_id, (photo(), "image/jpeg"))
    unchecked = latest(client, brand, memo_id)
    assert ask(client, brand, memo_id, unchecked["id"]).status_code == 200
    clean(db, clock)
    clock.advance(timedelta(minutes=1))

    again = submit(client, creator, memo_id).json()

    assert again["changes_can_be_asked"] is False


# --- asking for a fix, then cancelling ------------------------------------------------


def test_a_brand_leaves_time_after_we_sent_a_broken_proof_back(client, db, clock, deal):
    brand, creator, memo_id = deal
    submitted(client, clock, creator, memo_id, BROKEN)
    clean(db, clock)

    refused = cancel(client, brand, memo_id)
    assert_problem(refused, 409, "fix_awaited")
    # The brand asked for nothing, so it is never told that it did.
    assert "asked" not in refused.json()["title"] + refused.json()["detail"]


def test_sending_broken_proofs_never_keeps_a_brand_in_the_deal(client, db, clock, deal):
    """Each is back within a minute, so there is nothing for it to answer either."""
    brand, creator, memo_id = deal
    for _ in range(2):  # 17 and 23 September
        submitted(client, clock, creator, memo_id, BROKEN)
        clean(db, clock)
        assert_problem(cancel(client, brand, memo_id), 409, "fix_awaited")
        clock.advance(timedelta(days=6))
    clock.now = datetime(2026, 9, 25, 0, 0, tzinfo=IST)

    assert cancel(client, brand, memo_id).status_code == 200


def test_a_brand_leaves_seven_whole_days_for_the_fix_it_asked_for(
    client, db, clock, deal
):
    brand, creator, memo_id = deal
    proof = submit(client, creator, memo_id).json()
    assert ask(client, brand, memo_id, proof["id"]).status_code == 200  # 17 Sep

    refused = cancel(client, brand, memo_id)
    assert_problem(refused, 409, "fix_awaited")
    assert "24 September 2026" in refused.json()["detail"]
    clock.now = datetime(2026, 9, 24, 23, 59, tzinfo=IST)
    assert_problem(cancel(client, brand, memo_id), 409, "fix_awaited")
    clock.now = datetime(2026, 9, 25, 0, 0, tzinfo=IST)

    assert cancel(client, brand, memo_id).status_code == 200


def test_a_fix_that_arrives_must_be_answered(client, db, clock, deal):
    brand, creator, memo_id = deal
    proof = submit(client, creator, memo_id).json()
    ask(client, brand, memo_id, proof["id"])
    clock.advance(timedelta(days=6))
    submit(client, creator, memo_id)
    clock.advance(timedelta(days=3))

    assert_problem(cancel(client, brand, memo_id), 409, "proof_awaiting_answer")


def test_a_brand_cannot_cancel_on_files_still_being_checked(client, db, clock, deal):
    """However long the check takes: there is work, and nobody has judged it."""
    brand, creator, memo_id = deal
    submitted(client, clock, creator, memo_id, (photo(), "image/jpeg"))
    clock.advance(timedelta(days=30))

    assert_problem(cancel(client, brand, memo_id), 409, "proof_awaiting_answer")


def test_the_creator_may_leave_while_a_fix_is_awaited(client, db, clock, deal):
    brand, creator, memo_id = deal
    proof = submit(client, creator, memo_id).json()
    ask(client, brand, memo_id, proof["id"])

    assert cancel(client, creator, memo_id, "withdraw").status_code == 200


# --- how the cancellation is recorded (D-255) -----------------------------------------


def ended_as(client, user, memo_id, move="cancel") -> str:
    ended = cancel(client, user, memo_id, move)
    assert ended.status_code == 200, ended.text
    return ended.json()["cancellation_kind"]


def test_a_brand_sent_only_broken_files_leaves_early(client, db, clock, deal):
    brand, creator, memo_id = deal
    for _ in range(2):
        submitted(client, clock, creator, memo_id, BROKEN, BROKEN_TOO)
        clean(db, clock)
        clock.advance(timedelta(minutes=1))
    clock.advance(timedelta(days=8))

    assert ended_as(client, brand, memo_id) == "withdrawn_early"
    last = db.scalars(
        select(DealRecordEntry)
        .where(DealRecordEntry.deal_memo_id == memo_id)
        .order_by(DealRecordEntry.sequence.desc())
    ).first()
    assert last.facts == {"cancellation_kind": "withdrawn_early"}


def test_work_the_brand_approved_counts_whatever_the_check_then_found(
    client, db, clock, deal
):
    """It judged it, and owes the money."""
    brand, creator, memo_id = deal
    submitted(client, clock, creator, memo_id, BROKEN)
    proof_id = latest(client, brand, memo_id)["id"]
    approved = client.post(
        f"{MEMOS_URL}/{memo_id}/proof/{proof_id}/approve", headers=brand.headers
    )
    assert approved.status_code == 200, approved.text
    clean(db, clock)

    assert ended_as(client, brand, memo_id) == "cancelled_by_brand"


@pytest.mark.parametrize(
    ("sent", "checked", "kind"),
    [
        (BROKEN, True, "withdrawn_early"),
        # Our check never finished: the brand saw nothing, and our delay is
        # not its record.
        (BROKEN, False, "withdrawn_early"),
        ("photo", False, "withdrawn_early"),
        ("photo", True, "cancelled_by_brand"),
    ],
    ids=["broken", "broken, unchecked", "good, unchecked", "good"],
)
def test_asking_for_a_fix_before_the_check_decides_nothing(
    client, db, clock, deal, sent, checked, kind
):
    brand, creator, memo_id = deal
    file = (photo(), "image/jpeg") if sent == "photo" else sent
    submitted(client, clock, creator, memo_id, file)
    proof_id = latest(client, brand, memo_id)["id"]
    assert ask(client, brand, memo_id, proof_id).status_code == 200
    if checked:
        clean(db, clock)
    clock.advance(timedelta(days=8))

    assert ended_as(client, brand, memo_id) == kind


def test_the_creator_who_sent_only_broken_files_did_start(client, db, clock, deal):
    _, creator, memo_id = deal
    submitted(client, clock, creator, memo_id, BROKEN)
    clean(db, clock)

    assert ended_as(client, creator, memo_id, "withdraw") == "cancelled_by_creator"


@pytest.mark.parametrize("first", ["broken", "real"])
def test_one_piece_of_real_work_is_enough_to_count(client, db, clock, deal, first):
    """Whichever came first, a broken file never hides the work beside it."""
    brand, creator, memo_id = deal

    def broken():
        submitted(client, clock, creator, memo_id, BROKEN)
        clean(db, clock)
        clock.advance(timedelta(minutes=1))

    def real():
        assert submit(client, creator, memo_id).status_code == 201
        proof_id = latest(client, brand, memo_id)["id"]
        assert ask(client, brand, memo_id, proof_id).status_code == 200
        clock.advance(timedelta(minutes=1))

    for step in (broken, real) if first == "broken" else (real, broken):
        step()
    clock.advance(timedelta(days=8))

    assert ended_as(client, brand, memo_id) == "cancelled_by_brand"


def test_a_draft_is_work_whatever_the_proof_was(client, db, clock, deal):
    brand, creator, memo_id = deal
    submitted(client, clock, creator, memo_id, BROKEN)
    clean(db, clock)
    db.add(
        ContentDraft(
            deal_memo_id=memo_id,
            round=1,
            status="submitted",
            body="A script",
            created_at=clock.now,
            updated_at=clock.now,
        )
    )
    db.commit()
    clock.advance(timedelta(days=8))

    assert ended_as(client, brand, memo_id) == "cancelled_by_brand"
