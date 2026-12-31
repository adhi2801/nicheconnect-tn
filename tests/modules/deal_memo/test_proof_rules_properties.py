"""When a proof can be seen, answered and left waiting, for any files (D-252),
and whether a brand was sent any work (D-255)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.core.clock import india_date
from app.modules.deal_memo.models import MAX_WINDOW_DAYS, DealMemo
from app.modules.deal_memo.proof_models import DeliverableProof, ProofFile
from app.modules.deal_memo.proof_rules import (
    FIX_DAYS,
    answer_deadline,
    answer_last_day,
    any_work,
    cannot_be_opened,
    first_sent_at,
    fix_awaited_until,
    may_ask_for_changes,
    openable_at,
)
from app.modules.deal_memo.review_clock import MIN_ANSWER_DAYS, approval_last_day

START = datetime(2026, 9, 1, tzinfo=UTC)
minutes = st.integers(min_value=-1, max_value=30 * 24 * 60)
file_kinds = st.tuples(st.sampled_from(["attached", "cleaned", "rejected"]), minutes)


@st.composite
def proofs(draw, at=START, status="submitted"):
    files = [
        ProofFile(
            status=kind,
            cleaned_at=at + timedelta(minutes=after) if kind == "cleaned" else None,
        )
        for kind, after in draw(st.lists(file_kinds, max_size=5))
    ]
    link = (
        "https://www.instagram.com/reel/a/" if not files or draw(st.booleans()) else None
    )
    return DeliverableProof(
        id=uuid.uuid4(),
        status=status,
        created_at=at,
        updated_at=at,
        content_url=link,
        files=files,
    )


windows = st.integers(min_value=1, max_value=MAX_WINDOW_DAYS)


def memo(window: int = 7) -> DealMemo:
    return DealMemo(id=uuid.uuid4(), status="accepted", approval_window_days=window)


@given(proof=proofs(), window=windows)
def test_silence_approves_only_what_could_be_opened_for_two_whole_days(proof, window):
    deal = memo(window)
    something = proof.content_url is not None or any(
        file.status == "cleaned" for file in proof.files
    )
    deadline = answer_deadline(deal, proof, [proof])

    assert (deadline is not None) == something == (openable_at(proof) is not None)
    if deadline is None:
        return
    opened = openable_at(proof)
    assert opened >= proof.created_at
    assert india_date(deadline) - india_date(opened) > timedelta(days=MIN_ANSWER_DAYS)
    # Never sooner than the window both sides agreed.
    assert answer_last_day(deal, proof, [proof]) >= approval_last_day(
        deal, proof, [proof]
    )


@given(first=st.integers(0, 20), later=st.lists(st.integers(1, 20), min_size=1))
def test_the_first_file_that_opens_starts_the_two_days(first, later):
    """Later ones never put it off, or one slow file would hold up a payment."""
    ready = [START + timedelta(days=first + extra) for extra in [0, *later]]
    proof = DeliverableProof(
        id=uuid.uuid4(),
        status="submitted",
        created_at=START,
        updated_at=START,
        files=[ProofFile(status="cleaned", cleaned_at=at) for at in reversed(ready)],
    )

    assert openable_at(proof) == ready[0]


@given(proof=proofs())
def test_only_files_all_refused_with_no_link_can_never_be_opened(proof):
    expected = proof.content_url is None and {f.status for f in proof.files} == {
        "rejected"
    }

    assert cannot_be_opened(proof) == expected
    assert not (cannot_be_opened(proof) and openable_at(proof) is not None)


@given(
    history=st.lists(
        st.one_of(proofs(status="revision_requested"), proofs(status="approved")),
        max_size=4,
    )
)
def test_a_brand_was_sent_work_only_if_it_could_open_or_approved_some(history):
    """Files still being checked are not work yet, nor are refused ones (D-255)."""
    expected = [
        proof
        for proof in history
        if proof.status == "approved"
        or proof.content_url is not None
        or "cleaned" in {file.status for file in proof.files}
    ]

    assert any_work(history) == bool(expected)


@pytest.mark.parametrize(
    ("status", "link", "files", "expected"),
    [
        ("revision_requested", None, ["cleaned"], True),
        ("revision_requested", None, ["rejected", "cleaned"], True),
        ("approved", None, ["rejected"], True),
        ("revision_requested", "https://www.instagram.com/reel/a/", [], True),
        ("revision_requested", None, ["attached"], False),
        ("revision_requested", None, ["rejected"], False),
    ],
)
def test_each_thing_that_counts_as_work_counts_on_its_own(status, link, files, expected):
    """One reason at a time: generated proofs rarely have only one (D-255)."""
    sent = DeliverableProof(
        id=uuid.uuid4(),
        status=status,
        created_at=START,
        updated_at=START,
        content_url=link,
        files=[ProofFile(status=kind) for kind in files],
    )

    assert any_work([sent]) is expected


@given(window=windows, broken=st.integers(1, 6), days=st.integers(0, 40))
def test_broken_proofs_change_nothing_about_the_one_that_follows(window, broken, days):
    """As if never sent: the same last day, and the same right to ask."""
    deal = memo(window)
    dead = [
        DeliverableProof(
            id=uuid.uuid4(),
            status="revision_requested",
            created_at=START + timedelta(days=i),
            updated_at=START + timedelta(days=i + 30),
            files=[ProofFile(status="rejected")],
        )
        for i in range(broken)
    ]
    at = START + timedelta(days=broken + days)
    good = DeliverableProof(
        id=uuid.uuid4(),
        status="submitted",
        created_at=at,
        updated_at=at,
        content_url="https://x",
    )
    now = at + timedelta(days=window + 1)

    assert answer_last_day(deal, good, [*dead, good]) == answer_last_day(
        deal, good, [good]
    )
    assert may_ask_for_changes(deal, good, [*dead, good], now) is True


@given(gaps=st.lists(st.integers(1, 40), max_size=5), asked=st.booleans())
def test_a_fix_is_awaited_only_for_the_newest_submission(gaps, asked):
    at, history = START, []
    for gap in [0, *gaps]:
        at += timedelta(days=gap)
        history.append(
            DeliverableProof(
                id=uuid.uuid4(), status="revision_requested", created_at=at, updated_at=at
            )
        )
    history[-1].status = "revision_requested" if asked else "submitted"

    until = fix_awaited_until(history[::-1])

    assert until == (india_date(at) + timedelta(days=FIX_DAYS) if asked else None)
    assert fix_awaited_until([]) is None


def linked(at: datetime, status: str = "submitted", asked_at: datetime | None = None):
    return DeliverableProof(
        id=uuid.uuid4(),
        status=status,
        created_at=at,
        updated_at=asked_at or at,
        content_url="https://x",
    )


@given(proof=proofs(), window=windows)
def test_silence_approves_at_the_midnight_that_ends_the_last_day(proof, window):
    last_day = answer_last_day(memo(window), proof, [proof])
    deadline = answer_deadline(memo(window), proof, [proof])

    assert (last_day is None) == (deadline is None)
    if deadline is not None:
        assert india_date(deadline - timedelta(microseconds=1)) == last_day
        assert india_date(deadline) == last_day + timedelta(days=1)


def test_a_refused_file_is_nothing_to_open_whenever_it_was_checked():
    proof = linked(START)
    proof.content_url = None
    proof.files = [ProofFile(status="rejected", cleaned_at=START)]

    assert openable_at(proof) is None


@given(window=windows, late_by=st.integers(1, 40))
def test_after_a_late_request_the_new_window_is_the_end_of_it(window, late_by):
    """Asked once after the window: the fix has a window of its own, its last
    day included, and then there is no asking again."""
    asked = START + timedelta(days=window + late_by)
    first = linked(START, "revision_requested", asked)
    fix = linked(asked)
    last_day = asked + timedelta(days=window)

    assert may_ask_for_changes(memo(window), fix, [first, fix], last_day) is True
    assert (
        may_ask_for_changes(memo(window), fix, [first, fix], last_day + timedelta(days=1))
        is False
    )


@given(window=windows, data=st.data())
def test_a_request_inside_the_window_never_uses_up_the_late_one(window, data):
    """Its last day included."""
    asked = START + timedelta(days=data.draw(st.integers(0, window)))
    first = linked(START, "revision_requested", asked)
    fix = linked(asked)
    long_after = asked + timedelta(days=window + 1)

    assert may_ask_for_changes(memo(window), fix, [first, fix], long_after) is True


@given(
    status=st.sampled_from(["submitted", "approved", "revision_requested"]),
    deal_status=st.sampled_from(["accepted", "cancelled", "sent"]),
)
def test_only_a_waiting_proof_on_a_live_deal_can_be_sent_back(status, deal_status):
    deal, proof = memo(), linked(START, status)
    deal.status = deal_status

    assert may_ask_for_changes(deal, proof, [proof], START) == (
        status == "submitted" and deal_status == "accepted"
    )


def broken(at: datetime, sent_back_at: datetime, note: str | None = None):
    return DeliverableProof(
        id=uuid.uuid4(),
        status="revision_requested",
        created_at=at,
        updated_at=sent_back_at,
        revision_note=note,
        files=[ProofFile(status="rejected")],
    )


@given(gaps=st.lists(st.integers(0, 40), min_size=1, max_size=12), asked=st.booleans())
def test_more_broken_proofs_never_make_the_brand_wait_longer(gaps, asked):
    """Counted once: from the brand's own request, or else from the first."""
    history, at = [linked(START, "revision_requested")] if asked else [], START
    for gap in gaps:
        at += timedelta(days=gap, minutes=1)
        history.append(broken(at, at))
    since = START if asked else history[0].updated_at

    assert fix_awaited_until(history[::-1]) == india_date(since) + timedelta(
        days=FIX_DAYS
    )


def test_a_request_counts_though_its_files_are_refused_afterwards():
    """The brand asked while they were being checked (D-252)."""
    late = START + timedelta(days=20)
    first = linked(START, "revision_requested", START)
    asked_unseen = broken(START + timedelta(days=1), late, note="Send the reel itself.")
    fix = linked(late + timedelta(minutes=1))
    history = [first, asked_unseen, fix]

    assert may_ask_for_changes(memo(), fix, history, late + timedelta(days=30)) is False
    assert fix_awaited_until(history[:2]) == india_date(late) + timedelta(days=FIX_DAYS)


@given(gaps=st.lists(st.integers(1, 20), min_size=1, max_size=6))
def test_work_is_first_sent_with_the_first_proof_that_could_be_opened(gaps):
    dead = [broken(START + timedelta(days=i), START) for i in range(len(gaps))]
    real = [linked(START + timedelta(days=20 + sum(gaps[: i + 1]))) for i in range(2)]

    # Asked about while it was being checked: still never work (D-252 point 5).
    dead.append(broken(START, START, note="Send the reel itself."))

    assert first_sent_at([*real, *dead]) == real[0].created_at
    assert first_sent_at(dead) is None
    # Approved by the brand before the check refused it: it was judged.
    dead[0].status = "approved"
    assert first_sent_at([*real, *dead]) == dead[0].created_at


@given(asked_first=st.booleans(), days=st.integers(0, 30))
def test_nothing_is_awaited_once_the_brand_has_approved(asked_first, days):
    """Though the files it approved unchecked are refused afterwards."""
    at = START + timedelta(days=days, minutes=1)
    before = linked(START, "revision_requested") if asked_first else broken(START, START)
    approved = broken(at, at)
    approved.status = "approved"

    assert fix_awaited_until([before, approved]) is None


@given(window=windows, late=st.integers(0, 60))
def test_a_file_ready_after_the_window_still_leaves_two_whole_days(window, late):
    ready = START + timedelta(days=window + late)
    proof = linked(START)
    proof.content_url = None
    proof.files = [ProofFile(status="cleaned", cleaned_at=ready)]

    assert answer_last_day(memo(window), proof, [proof]) == india_date(ready) + timedelta(
        days=MIN_ANSWER_DAYS
    )
