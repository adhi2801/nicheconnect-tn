"""The daily checkpoint and a deal's proof (D-060), with authorities faked.

The authorities' real signatures are tested in test_timestamp_authority.py;
here they are stand-ins, so the tests are about the checkpoint itself.
"""

import logging
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select, text

from app.core.clock import IST
from app.core.deadline import Deadline
from app.modules.deal_memo import anchor_service, merkle, record_service
from app.modules.deal_memo.anchor_models import DealRecordCheckpoint, DealRecordTimestamp
from app.modules.deal_memo.anchor_service import NotInCheckpoint
from app.modules.deal_memo.exceptions import RecordDoesNotMatchCheckpoint
from app.modules.deal_memo.record_models import DealRecordEntry
from app.modules.deal_memo.timestamp_authority import (
    ClockDisagrees,
    Stamp,
    TimestampFailed,
)
from tests.modules.deal_memo.test_deal_record_model import make_memo

# The owner: each test clears the record with the triggers set aside, which
# the app's own login may not do (item 97, tests/owner.py).
pytestmark = pytest.mark.owner

DAY = date(2026, 9, 27)
MIDNIGHT = datetime(2026, 9, 27, 0, 0, tzinfo=IST)
BEFORE = MIDNIGHT - timedelta(hours=3)
AFTER = MIDNIGHT + timedelta(hours=3)


@pytest.fixture(autouse=True)
def empty_record(db):
    """A checkpoint covers every deal, so each test starts from none.

    The record refuses deletion; inside this test's own transaction, which is
    rolled back afterwards, the triggers are set aside for the delete and then
    restored, so the tests below run with append-only fully in force.
    """
    db.execute(text("SET LOCAL session_replication_role = replica"))
    db.execute(delete(DealRecordTimestamp))
    db.execute(delete(DealRecordCheckpoint))
    db.execute(delete(DealRecordEntry))
    db.execute(text("SET LOCAL session_replication_role = origin"))


class FakeAuthority:
    def __init__(self, name: str, *, fails: bool = False, signs_at=None):
        self.name = name
        self.fails = fails
        self.signs_at = signs_at  # a signed time far from ours, when set
        self.asked: list[bytes] = []

    def stamp(self, fingerprint: bytes) -> Stamp:
        self.asked.append(fingerprint)
        if self.fails:
            raise TimestampFailed(f"{self.name} unreachable after 3 attempts")
        if self.signs_at is not None:
            stamp = Stamp(
                token=fake_token(self.name, fingerprint), signed_at=self.signs_at
            )
            raise ClockDisagrees(f"{self.name}'s signed time is far from ours", stamp)
        return Stamp(token=fake_token(self.name, fingerprint), signed_at=MIDNIGHT)


def fake_token(name: str, fingerprint: bytes) -> bytes:
    """A stand-in for a signed token: it names what it signs, so the daily
    re-check can be shown to catch a root rewritten under it."""
    return b"token-from-" + name.encode() + b":" + fingerprint


@pytest.fixture(autouse=True)
def fake_tokens_verify(monkeypatch):
    """The real check reads RFC 3161 signatures (test_timestamp_authority.py);
    here a fake token signs exactly the fingerprint written into it."""
    monkeypatch.setattr(
        anchor_service,
        "token_signs",
        lambda token, fingerprint: token.endswith(b":" + fingerprint),
    )


def deal_with_entries(db, *times: datetime):
    memo = make_memo(db)
    kinds = ["memo_sent", "memo_accepted", "payment_opened"]
    for kind, moment in zip(kinds, times, strict=False):
        record_service.append(
            db,
            memo,
            kind=kind,
            actor_role="system" if kind == "payment_opened" else "brand",
            now=moment,
        )
    return memo


def latest_seal(db, memo_id, cutoff: datetime) -> bytes:
    return db.scalar(
        select(DealRecordEntry.entry_hash)
        .where(
            DealRecordEntry.deal_memo_id == memo_id, DealRecordEntry.recorded_at < cutoff
        )
        .order_by(DealRecordEntry.sequence.desc())
        .limit(1)
    )


# --- building a checkpoint ---------------------------------------------------------


def test_the_root_covers_each_deals_latest_seal_before_midnight(db):
    first = deal_with_entries(db, BEFORE - timedelta(hours=1), BEFORE)
    second = deal_with_entries(db, BEFORE)

    checkpoint = anchor_service.create_checkpoint(db, DAY)

    expected = sorted(
        m.id.bytes + latest_seal(db, m.id, MIDNIGHT) for m in (first, second)
    )
    assert checkpoint.leaf_count == 2
    assert checkpoint.merkle_root == merkle.root(expected)
    assert checkpoint.covers_until == MIDNIGHT


def test_entries_after_midnight_wait_for_the_next_checkpoint(db):
    memo = deal_with_entries(db, BEFORE, AFTER)
    later_only = deal_with_entries(db, AFTER)

    checkpoint = anchor_service.create_checkpoint(db, DAY)

    assert checkpoint.leaf_count == 1
    assert checkpoint.merkle_root == merkle.root(
        [memo.id.bytes + latest_seal(db, memo.id, MIDNIGHT)]
    )
    with pytest.raises(NotInCheckpoint):
        anchor_service.proof_for(db, later_only.id, checkpoint)


def test_a_day_with_no_deals_still_gets_a_checkpoint(db):
    checkpoint = anchor_service.create_checkpoint(db, DAY)

    assert checkpoint.leaf_count == 0
    assert checkpoint.merkle_root == merkle.root([])


def test_a_checkpoint_is_written_once(db):
    deal_with_entries(db, BEFORE)
    first = anchor_service.create_checkpoint(db, DAY)

    again = anchor_service.create_checkpoint(db, DAY)

    assert again.id == first.id
    assert db.scalar(select(func.count()).select_from(DealRecordCheckpoint)) == 1


# --- stamping --------------------------------------------------------------------------


def test_each_authority_stamps_the_root(db):
    deal_with_entries(db, BEFORE)
    checkpoint = anchor_service.create_checkpoint(db, DAY)
    digicert, sectigo = FakeAuthority("digicert"), FakeAuthority("sectigo")

    stamped = anchor_service.stamp_checkpoint(db, checkpoint, [digicert, sectigo])

    assert stamped == ["digicert", "sectigo"]
    assert digicert.asked == sectigo.asked == [checkpoint.merkle_root]
    rows = db.scalars(
        select(DealRecordTimestamp).order_by(DealRecordTimestamp.authority)
    ).all()
    assert [(r.authority, r.token) for r in rows] == [
        ("digicert", fake_token("digicert", checkpoint.merkle_root)),
        ("sectigo", fake_token("sectigo", checkpoint.merkle_root)),
    ]


def test_an_unreachable_authority_leaves_a_visible_gap_and_is_asked_again(db, caplog):
    checkpoint = anchor_service.create_checkpoint(db, DAY)
    caplog.set_level(logging.WARNING)

    stamped = anchor_service.stamp_checkpoint(
        db, checkpoint, [FakeAuthority("digicert"), FakeAuthority("sectigo", fails=True)]
    )

    assert stamped == ["digicert"]
    assert "authority=sectigo" in caplog.text

    digicert_again, sectigo_again = FakeAuthority("digicert"), FakeAuthority("sectigo")
    stamped = anchor_service.stamp_checkpoint(
        db, checkpoint, [digicert_again, sectigo_again]
    )

    assert stamped == ["sectigo"]
    assert digicert_again.asked == []  # already stamped, not asked twice


def test_the_daily_run_restamps_recent_gaps_but_not_old_ones(db):
    recent = anchor_service.create_checkpoint(db, DAY - timedelta(days=3))
    old = anchor_service.create_checkpoint(db, DAY - timedelta(days=30))
    authority = FakeAuthority("digicert")

    run = anchor_service.run_daily(db, MIDNIGHT + timedelta(minutes=10), [authority])

    assert run.checkpoint_day == DAY
    assert set(run.stamped) == {DAY - timedelta(days=3), DAY}
    assert recent.merkle_root in authority.asked
    assert old.id not in {
        r.checkpoint_id for r in db.scalars(select(DealRecordTimestamp)).all()
    }


# --- a deal's proof --------------------------------------------------------------------


def test_every_deals_proof_leads_to_the_stamped_root(db):
    memos = [deal_with_entries(db, BEFORE - timedelta(minutes=i)) for i in range(5)]
    checkpoint = anchor_service.create_checkpoint(db, DAY)

    for memo in memos:
        proof = anchor_service.proof_for(db, memo.id, checkpoint)
        rebuilt = merkle.root_from_path(
            proof.leaf_index,
            checkpoint.leaf_count,
            memo.id.bytes + proof.seal,
            proof.audit_path,
        )
        assert rebuilt == checkpoint.merkle_root


def test_a_backdated_entry_is_caught(db):
    """The point of the checkpoint: an entry slipped in after the day was
    stamped, dated before its cut-off, no longer leads to the stamped root."""
    memo = deal_with_entries(db, BEFORE - timedelta(hours=1))
    checkpoint = anchor_service.create_checkpoint(db, DAY)

    record_service.append(db, memo, kind="memo_accepted", actor_role="brand", now=BEFORE)

    with pytest.raises(RecordDoesNotMatchCheckpoint):
        anchor_service.proof_for(db, memo.id, checkpoint)


def test_the_latest_checkpoint_holding_a_deal_is_found(db):
    memo = deal_with_entries(db, BEFORE)
    anchor_service.create_checkpoint(db, DAY - timedelta(days=1))  # before the deal
    today = anchor_service.create_checkpoint(db, DAY)
    tomorrow = anchor_service.create_checkpoint(db, DAY + timedelta(days=1))

    found = anchor_service.latest_checkpoint_with(db, memo.id)

    assert found is not None
    assert found.id == tomorrow.id
    assert found.id != today.id


def test_a_deal_with_no_record_is_in_no_checkpoint(db):
    memo = make_memo(db)
    anchor_service.create_checkpoint(db, DAY)

    assert anchor_service.latest_checkpoint_with(db, memo.id) is None


def test_a_run_whose_budget_is_spent_still_checkpoints_but_stamps_nothing(db):
    """Item 118 (D-186): the day's checkpoint is always made (no outside call);
    once the budget is spent no day is stamped, and the next run asks again."""
    authority = FakeAuthority("digicert")

    run = anchor_service.run_daily(
        db, MIDNIGHT + timedelta(minutes=10), [authority], budget=Deadline(0)
    )

    assert run.checkpoint_day == DAY
    assert run.stamped == {}
    assert authority.asked == []
    again = anchor_service.run_daily(
        db, MIDNIGHT + timedelta(minutes=10), [authority], budget=Deadline(600)
    )
    assert set(again.stamped) == {DAY}


# --- what reaches a founder (audit C14) ---------------------------------------------

RUN_AT = MIDNIGHT + timedelta(minutes=10)


def errors(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]


def test_today_with_no_stamp_at_all_is_an_error(db, caplog):
    """Both authorities down at once points at our side (the network, the
    clock): a person must look, so it reaches Sentry, not only a warning."""
    caplog.set_level(logging.WARNING)

    anchor_service.run_daily(
        db,
        RUN_AT,
        [FakeAuthority("digicert", fails=True), FakeAuthority("sectigo", fails=True)],
    )

    assert errors(caplog) == [f"checkpoint.unstamped day={DAY.isoformat()}"]


def test_one_authority_down_today_is_only_a_warning(db, caplog):
    caplog.set_level(logging.WARNING)

    anchor_service.run_daily(
        db, RUN_AT, [FakeAuthority("digicert"), FakeAuthority("sectigo", fails=True)]
    )

    assert errors(caplog) == []
    assert "checkpoint.stamp_failed authority=sectigo" in caplog.text


def every_day_of_the_window(db) -> None:
    """A checkpoint for each earlier day of the window, as daily runs make."""
    for back in range(anchor_service.RESTAMP_DAYS, 0, -1):
        anchor_service.create_checkpoint(db, DAY - timedelta(days=back))


def test_a_gap_on_its_last_day_is_an_error_naming_who_is_missing(db, caplog):
    last = DAY - timedelta(days=anchor_service.RESTAMP_DAYS)
    every_day_of_the_window(db)  # the newer days are not their last chance
    caplog.set_level(logging.WARNING)

    anchor_service.run_daily(
        db, RUN_AT, [FakeAuthority("digicert"), FakeAuthority("sectigo", fails=True)]
    )

    assert errors(caplog) == [
        f"checkpoint.stamp_gap_permanent day={last.isoformat()} missing=sectigo"
    ]


def test_a_last_day_fully_stamped_raises_nothing(db, caplog):
    every_day_of_the_window(db)
    caplog.set_level(logging.WARNING)

    anchor_service.run_daily(db, RUN_AT, [FakeAuthority("digicert")])

    assert errors(caplog) == []


def test_the_daily_run_finds_a_record_rewritten_under_an_earlier_checkpoint(db, caplog):
    """A Certificate Transparency monitor's job (RFC 9162 section 8.2), done
    by us: yesterday's checkpoint re-checked, so a backdated entry is found
    by the next run rather than only when a party asks for a proof."""
    yesterday = DAY - timedelta(days=1)
    cutoff = anchor_service.covers_until(yesterday)
    memo = deal_with_entries(db, cutoff - timedelta(hours=2))
    deal_with_entries(db, cutoff - timedelta(hours=2))  # two leaves: one changes
    anchor_service.create_checkpoint(db, yesterday)
    record_service.append(
        db,
        memo,
        kind="memo_accepted",
        actor_role="brand",
        now=cutoff - timedelta(hours=1),
    )
    caplog.set_level(logging.WARNING)

    anchor_service.run_daily(db, RUN_AT, [FakeAuthority("digicert")])

    assert errors(caplog) == [f"checkpoint.mismatch day={yesterday.isoformat()} days=1"]


def test_one_backdated_entry_is_reported_once_naming_its_oldest_day(db, caplog):
    """Review finding 10: every later checkpoint shows the same rewrite;
    one error a run, not one per day, naming the day it first shows in."""
    oldest = DAY - timedelta(days=3)
    memo = deal_with_entries(db, anchor_service.covers_until(oldest) - timedelta(hours=2))
    deal_with_entries(db, anchor_service.covers_until(oldest) - timedelta(hours=2))
    for back in (3, 2, 1):
        anchor_service.create_checkpoint(db, DAY - timedelta(days=back))
    record_service.append(
        db,
        memo,
        kind="memo_accepted",
        actor_role="brand",
        now=anchor_service.covers_until(oldest) - timedelta(hours=1),
    )
    caplog.set_level(logging.WARNING)

    anchor_service.run_daily(db, RUN_AT, [FakeAuthority("digicert")])

    assert errors(caplog) == [f"checkpoint.mismatch day={oldest.isoformat()} days=3"]


def test_a_root_rewritten_to_match_a_rewritten_record_is_caught(db, caplog):
    """Review finding 2: whoever sets the append-only guard aside to backdate
    an entry can rewrite the stored root to match; the signed stamp cannot be."""
    yesterday = DAY - timedelta(days=1)
    cutoff = anchor_service.covers_until(yesterday)
    memo = deal_with_entries(db, cutoff - timedelta(hours=2))
    deal_with_entries(db, cutoff - timedelta(hours=2))
    checkpoint = anchor_service.create_checkpoint(db, yesterday)
    anchor_service.stamp_checkpoint(db, checkpoint, [FakeAuthority("digicert")])
    record_service.append(
        db,
        memo,
        kind="memo_accepted",
        actor_role="brand",
        now=cutoff - timedelta(hours=1),
    )
    leaves = [anchor_service.leaf(m, s) for m, s in anchor_service.leaves_at(db, cutoff)]
    db.execute(text("SET LOCAL session_replication_role = replica"))
    checkpoint.merkle_root = merkle.root(leaves)
    db.flush()
    db.execute(text("SET LOCAL session_replication_role = origin"))
    caplog.set_level(logging.WARNING)

    anchor_service.run_daily(db, RUN_AT, [FakeAuthority("digicert")])

    assert errors(caplog) == [f"checkpoint.mismatch day={yesterday.isoformat()} days=1"]


REAL_TOKEN_SIGNS = anchor_service.token_signs  # read before the fixture swaps it


def test_the_real_check_refuses_a_token_that_is_not_one():
    assert REAL_TOKEN_SIGNS(b"not a token", b"x" * 32) is False


LATE = MIDNIGHT + timedelta(minutes=20)  # both outside clocks, far from ours


def test_two_authorities_agreeing_against_our_clock_are_kept_and_our_clock_flagged(
    db, caplog
):
    """D-217, option B: our clock plays no part in the proof, so two outside
    clocks that agree are kept, and the error says it is ours that is wrong."""
    caplog.set_level(logging.WARNING)

    run = anchor_service.run_daily(
        db,
        RUN_AT,
        [
            FakeAuthority("digicert", signs_at=LATE),
            FakeAuthority("sectigo", signs_at=LATE),
        ],
    )

    assert run.stamped == {DAY: ["digicert", "sectigo"]}
    assert errors(caplog) == ["clock.ours_off authorities=digicert,sectigo"]


def test_one_authority_alone_against_both_clocks_is_refused(db, caplog):
    caplog.set_level(logging.WARNING)

    run = anchor_service.run_daily(
        db, RUN_AT, [FakeAuthority("digicert"), FakeAuthority("sectigo", signs_at=LATE)]
    )

    assert run.stamped == {DAY: ["digicert"]}
    assert errors(caplog) == []
    assert "checkpoint.stamp_failed authority=sectigo" in caplog.text


def test_a_lone_stamp_far_from_our_clock_is_refused(db, caplog):
    """With nothing to agree with, it cannot be told whose clock is wrong."""
    caplog.set_level(logging.WARNING)

    run = anchor_service.run_daily(db, RUN_AT, [FakeAuthority("digicert", signs_at=LATE)])

    assert run.stamped == {}
    assert errors(caplog) == [f"checkpoint.unstamped day={DAY.isoformat()}"]


def test_a_day_the_run_never_reached_is_an_error(db, caplog):
    """Review finding 7: a day with no checkpoint, after the first ever made,
    can never be stamped, so a person is told."""
    anchor_service.create_checkpoint(db, DAY - timedelta(days=3))
    anchor_service.create_checkpoint(db, DAY - timedelta(days=1))
    caplog.set_level(logging.WARNING)

    anchor_service.run_daily(db, RUN_AT, [FakeAuthority("digicert")])

    assert errors(caplog) == [
        f"checkpoint.missing day={(DAY - timedelta(days=2)).isoformat()}"
    ]


def test_today_is_stamped_first_so_a_short_budget_never_costs_it(db, caplog):
    """Review finding 6: today is worth most and is tried before the window."""
    every_day_of_the_window(db)
    authority = FakeAuthority("digicert")

    class OneItem:
        """A budget with room for one day only."""

        def __init__(self) -> None:
            self.asked = 0

        def expired(self) -> bool:
            self.asked += 1
            return self.asked > 1

    run = anchor_service.run_daily(db, RUN_AT, [authority], budget=OneItem())  # type: ignore[arg-type]

    assert set(run.stamped) == {DAY}


def test_an_untouched_record_passes_the_daily_recheck(db, caplog):
    yesterday = DAY - timedelta(days=1)
    deal_with_entries(db, anchor_service.covers_until(yesterday) - timedelta(hours=2))
    anchor_service.create_checkpoint(db, yesterday)
    caplog.set_level(logging.WARNING)

    anchor_service.run_daily(db, RUN_AT, [FakeAuthority("digicert")])

    assert errors(caplog) == []
