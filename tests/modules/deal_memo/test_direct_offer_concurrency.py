"""Direct offers' "only one wins" rules, raced on real committed connections (D-189).

testing.md section 4: several requests released together on a barrier, the
moment between check and write held open (`slow_writes`), exactly one
success, the rest clean domain errors, and a consistent final state.

- two acceptances of one link make one brand and one deal: the number's
  lock and its single-use code;
- an acceptance racing a withdrawal, or a "stop these": the offer's lock,
  so one lands wholly before the other, never both;
- a creator's 10 offers a Tamil Nadu day: the creator's row lock;
- one number's 10 offers a week, from different creators: the number's
  advisory lock;
- one creator's 3 offers a week to one number: the creator's row lock and
  the number's advisory lock, either of which alone queues them (so no
  break of one lock alone can fail this test; each lock has its own above);
- a "stop these" and a send to its number at once: the number's advisory
  lock, which both take, and the send's check for a stop made under it;
  in the other order, the stop waits for the send and ends the offer it
  sent, since a stop ends every offer that creator left waiting there;
- a "stop these" and a code on that creator's other link to the number:
  the number's lock, which the code takes too, and the code's check for a
  stop made under it;
- a "stop these" and the creator's erasure at once: both lock the
  creator's offers oldest id first, so one waits for the other and neither
  is killed as a deadlock (D-207), driven by a held row and
  `pg_blocking_pids`;
- a code asked for after a withdrawal or the job's expiry committed: the
  offer read again under the code's locks (D-207);
- an offer's third code, asked several times at once: the number's lock,
  which every code at the link takes (D-235);
- a creator's tenth code of the day, asked at their links to different
  numbers at once: the creator's codes' advisory lock (D-235), the only
  lock those requests share.
"""

import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import delete, func, select, text

from app.core.config import settings
from app.core.errors import DomainError
from app.db.session import SessionLocal
from app.modules.auth import service as login
from app.modules.auth.models.account import Account
from app.modules.auth.models.creator import Creator
from app.modules.auth.models.otp_challenge import OTP_TTL, OtpChallenge
from app.modules.deal_memo import direct_offer_notices as notices
from app.modules.deal_memo import direct_offer_rules as rules
from app.modules.deal_memo import direct_offer_service as offers
from app.modules.deal_memo.direct_offer_models import (
    DIRECT_OFFER_LIFETIME,
    DirectOffer,
    DirectOfferCode,
)
from app.modules.deal_memo.exceptions import (
    DirectOfferAlreadyAccepted,
    DirectOfferCodeDailyLimit,
    DirectOfferCodesUsedUp,
    DirectOfferCreatorNumberLimit,
    DirectOfferDailyLimit,
    DirectOfferExpired,
    DirectOfferNotFound,
    DirectOfferNumberLimit,
    DirectOfferStopped,
    DirectOfferStoppedByRecipient,
    DirectOfferWithdrawn,
)
from tests.factories import build_creator, create_account, unique_test_phone
from tests.modules.conftest import CONCURRENCY_NOW
from tests.owner import owner_engine
from tests.record_cleanup import remove_deal_records

NOW = CONCURRENCY_NOW


@pytest.fixture(autouse=True)
def on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "direct_offers_enabled", True)
    monkeypatch.setattr(notices, "LINK_PAGE_NOTICE", "Test wording, not a notice.")
    monkeypatch.setattr(settings, "msg91_direct_offer_template", "test_direct_offer_code")


def run_together(*works: Callable[[Any], Any]) -> list[Any]:
    """Run each `work(session)` in its own thread, released together."""
    barrier = threading.Barrier(len(works))
    results: list[Any] = [None] * len(works)

    def worker(index: int) -> None:
        with SessionLocal() as session:
            barrier.wait()
            try:
                results[index] = works[index](session)
            except Exception as exc:  # collected and asserted by the test
                session.rollback()
                results[index] = exc

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(len(works))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return results


@dataclass
class World:
    """What a test committed, so it can all be removed afterwards."""

    creators: list[uuid.UUID] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)

    def creator(self) -> Creator:
        with SessionLocal() as session:
            phone = unique_test_phone()
            account = create_account(session, "creator", phone=phone)
            creator = build_creator(
                session, handle=f"do{uuid.uuid4().hex[:12]}", account_id=account.id
            )
            session.add(creator)
            session.commit()
            session.refresh(creator)
            session.expunge(creator)
            self.creators.append(creator.id)
            self.phones.append(phone)
            return creator

    def number(self) -> str:
        phone = unique_test_phone()
        self.phones.append(phone)
        return phone

    def remove(self) -> None:
        with SessionLocal() as session:
            memo_ids = list(
                session.scalars(
                    select(DirectOffer.deal_memo_id).where(
                        DirectOffer.creator_id.in_(self.creators),
                        DirectOffer.deal_memo_id.is_not(None),
                    )
                ).all()
            )
        remove_deal_records(memo_ids)
        # Everything an acceptance made, removed with triggers and foreign
        # keys set aside for this one transaction (tests/record_cleanup.py).
        with owner_engine.begin() as connection:
            connection.execute(text("SET LOCAL session_replication_role = replica"))
            params = {"creators": self.creators, "phones": self.phones, "memos": memo_ids}
            for statement in (
                # Before the offers: with triggers set aside, so is ON
                # DELETE CASCADE, a trigger too.
                "DELETE FROM direct_offer_code WHERE direct_offer_id IN"
                " (SELECT id FROM direct_offer WHERE creator_id = ANY(:creators))",
                "DELETE FROM direct_offer WHERE creator_id = ANY(:creators)",
                "DELETE FROM memo_deliverable WHERE deal_memo_id = ANY(:memos)",
                "DELETE FROM notification WHERE account_id IN"
                " (SELECT id FROM account WHERE phone = ANY(:phones))",
                "DELETE FROM deal_memo WHERE id = ANY(:memos)",
                "DELETE FROM application WHERE creator_id = ANY(:creators)",
                "DELETE FROM campaign WHERE brand_id IN (SELECT b.id FROM brand b"
                " JOIN account a ON a.id = b.account_id WHERE a.phone = ANY(:phones))",
                "DELETE FROM brand WHERE account_id IN"
                " (SELECT id FROM account WHERE phone = ANY(:phones))",
                "DELETE FROM account_attribution WHERE account_id IN"
                " (SELECT id FROM account WHERE phone = ANY(:phones))",
                "DELETE FROM auth_session WHERE account_id IN"
                " (SELECT id FROM account WHERE phone = ANY(:phones))",
                "DELETE FROM creator WHERE id = ANY(:creators)",
                "DELETE FROM account WHERE phone = ANY(:phones)",
                "DELETE FROM otp_challenge WHERE phone = ANY(:phones)",
            ):
                connection.execute(text(statement), params)


@pytest.fixture
def world() -> Iterator[World]:
    made = World()
    try:
        yield made
    finally:
        made.remove()


def terms(phone: str) -> dict[str, Any]:
    return {
        "brand_name": "Amma Sweets",
        "brand_phone": phone,
        "deliverables": "2 Instagram reels about the Diwali sweet box",
        "deliverable_items": [],
        "fee_amount_paise": 900_000,
        "cancellation_fee_paise": 0,
        "approval_window_days": 7,
        "payment_due_days": 7,
        "usage_rights_days": None,
        "content_due_on": (NOW + timedelta(days=20)).date(),
        "disclosure_required": True,
        "draft_review": False,
        "extra_terms": None,
    }


def send(creator: Creator, phone: str, at=NOW) -> offers.SentOffer:
    with SessionLocal() as session:
        return offers.send(session, creator, terms(phone), at)


def code_for(sent: offers.SentOffer) -> str:
    """The code that accepts `sent`, asked at its link as a brand asks for it
    (D-235: only the latest code recorded for an offer accepts it)."""
    with SessionLocal() as session:
        asked = offers.request_code(session, sent.link_token, NOW, address=None)
        assert asked.to_deliver is not None
        return asked.to_deliver.code


def ask_code(sent: offers.SentOffer) -> Callable[[Any], Any]:
    def work(session: Any) -> offers.CodeRequest:
        return offers.request_code(session, sent.link_token, NOW, address=None)

    return work


def codes_of(offer_ids: list[uuid.UUID]) -> int:
    with SessionLocal() as session:
        return (
            session.scalar(
                select(func.count())
                .select_from(DirectOfferCode)
                .where(DirectOfferCode.direct_offer_id.in_(offer_ids))
            )
            or 0
        )


def accept_with(token: str, code: str, sha: str) -> Callable[[Any], Any]:
    def work(session: Any) -> offers.Acceptance:
        return offers.accept(
            session,
            token,
            {
                "brand_name": "Amma Sweets",
                "email": f"owner-{uuid.uuid4().hex[:12]}@example.com",
                "date_of_birth": NOW.date().replace(year=1990),
                "code": code,
                "terms_sha256": sha,
            },
            NOW + timedelta(minutes=1),
        )

    return work


def brands_on(phone: str) -> int:
    with SessionLocal() as session:
        return len(
            session.scalars(
                select(Account.id).where(Account.phone == phone, Account.role == "brand")
            ).all()
        )


def offer_status(offer_id: uuid.UUID) -> str:
    with SessionLocal() as session:
        return session.scalars(
            select(DirectOffer.status).where(DirectOffer.id == offer_id)
        ).one()


def test_two_acceptances_of_one_link_make_one_brand_and_one_deal(world, slow_writes):
    creator, phone = world.creator(), world.number()
    sent = send(creator, phone)
    code = code_for(sent)
    accept = accept_with(sent.link_token, code, sent.offer.terms_sha256)

    results = run_together(accept, accept, accept)

    assert sum(isinstance(r, offers.Acceptance) for r in results) == 1, results
    assert all(isinstance(r, (offers.Acceptance, DomainError)) for r in results), results
    assert brands_on(phone) == 1
    assert offer_status(sent.offer.id) == "accepted"


def withdrawal(sent: offers.SentOffer) -> Callable[[Any], Any]:
    def work(session: Any) -> DirectOffer:
        offer = session.get_one(DirectOffer, sent.offer.id)
        return offers.withdraw(session, offer, NOW + timedelta(minutes=1))

    return work


def stopping(sent: offers.SentOffer) -> Callable[[Any], Any]:
    def work(session: Any) -> str:
        offers.stop(session, sent.link_token, NOW + timedelta(minutes=1))
        return "stopped"

    return work


ENDINGS = {
    "withdrawal": (withdrawal, "withdrawn", DirectOfferWithdrawn),
    "stop": (stopping, "stopped", DirectOfferStopped),
}


@pytest.mark.parametrize("ending", ENDINGS)
def test_an_acceptance_and_an_ending_never_both_land(world, slow_writes, ending):
    make_ending, ended_status, refused_acceptance = ENDINGS[ending]
    for _ in range(3):
        creator, phone = world.creator(), world.number()
        sent = send(creator, phone)
        code = code_for(sent)

        results = run_together(
            accept_with(sent.link_token, code, sent.offer.terms_sha256),
            make_ending(sent),
        )

        accepted = isinstance(results[0], offers.Acceptance)
        ended = not isinstance(results[1], Exception)
        assert accepted != ended, results
        if accepted:
            assert isinstance(results[1], DirectOfferAlreadyAccepted), results
            assert offer_status(sent.offer.id) == "accepted"
            assert brands_on(phone) == 1
        else:
            assert isinstance(results[0], refused_acceptance), results
            assert offer_status(sent.offer.id) == ended_status
            assert brands_on(phone) == 0


def test_a_creator_s_tenth_offer_of_the_day_is_sent_once(world, slow_writes):
    creator = world.creator()
    for _ in range(rules.DAILY_OFFERS_PER_CREATOR - 1):
        send(creator, world.number())
    numbers = [world.number() for _ in range(4)]

    results = run_together(
        *(
            lambda session, phone=phone: offers.send(session, creator, terms(phone), NOW)
            for phone in numbers
        )
    )

    assert sum(isinstance(r, offers.SentOffer) for r in results) == 1, results
    assert sum(isinstance(r, DirectOfferDailyLimit) for r in results) == 3, results
    with SessionLocal() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(DirectOffer)
                .where(DirectOffer.creator_id == creator.id)
            )
            == rules.DAILY_OFFERS_PER_CREATOR
        )


def test_a_number_s_tenth_offer_of_the_week_is_sent_once(world, slow_writes):
    phone = world.number()
    for _ in range(rules.WEEKLY_OFFERS_PER_NUMBER - 1):
        send(world.creator(), phone)
    senders = [world.creator() for _ in range(4)]

    results = run_together(
        *(
            lambda session, creator=creator: offers.send(
                session, creator, terms(phone), NOW
            )
            for creator in senders
        )
    )

    assert sum(isinstance(r, offers.SentOffer) for r in results) == 1, results
    assert sum(isinstance(r, DirectOfferNumberLimit) for r in results) == 3, results
    with SessionLocal() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(DirectOffer)
                .where(
                    DirectOffer.recipient_phone_hash == rules.hash_recipient_phone(phone)
                )
            )
            == rules.WEEKLY_OFFERS_PER_NUMBER
        )


def test_a_creator_s_third_offer_to_a_number_this_week_is_sent_once(world, slow_writes):
    creator, phone = world.creator(), world.number()
    for _ in range(rules.WEEKLY_OFFERS_FROM_CREATOR_TO_NUMBER - 1):
        send(creator, phone)

    results = run_together(
        *(
            lambda session: offers.send(session, creator, terms(phone), NOW)
            for _ in range(4)
        )
    )

    assert sum(isinstance(r, offers.SentOffer) for r in results) == 1, results
    assert sum(isinstance(r, DirectOfferCreatorNumberLimit) for r in results) == 3, (
        results
    )
    with SessionLocal() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(DirectOffer)
                .where(DirectOffer.creator_id == creator.id)
            )
            == rules.WEEKLY_OFFERS_FROM_CREATOR_TO_NUMBER
        )


def test_a_send_waits_for_a_stop_to_its_number_and_is_refused_by_it(world, monkeypatch):
    """The stop is held inside its transaction, after its locks; a send from
    the same creator to the same number, started then, must wait for it and
    find the block, never slip in beside it. Without the shared lock, or with
    the send's check for a stop made before taking it, the send lands while
    the stop is held, and both stand."""
    creator, phone = world.creator(), world.number()
    first = send(creator, phone)
    stopping, release = threading.Event(), threading.Event()
    real_end = offers._end

    def held_end(offer, status, now):
        real_end(offer, status, now)
        if status == "stopped":
            stopping.set()
            release.wait(timeout=10)

    monkeypatch.setattr(offers, "_end", held_end)
    results: dict[str, Any] = {}

    def run(name: str, work: Callable[[Any], Any]) -> None:
        with SessionLocal() as session:
            try:
                results[name] = work(session)
            except Exception as exc:  # collected and asserted below
                session.rollback()
                results[name] = exc

    stopper = threading.Thread(
        target=run,
        args=("stop", lambda session: offers.stop(session, first.link_token, NOW)),
    )
    stopper.start()
    assert stopping.wait(timeout=10)
    sender = threading.Thread(
        target=run,
        args=(
            "send",
            lambda session: offers.send(
                session, creator, terms(phone), NOW + timedelta(minutes=1)
            ),
        ),
    )
    sender.start()
    sender.join(timeout=1)
    sent_while_held = not sender.is_alive()
    release.set()
    stopper.join(timeout=10)
    sender.join(timeout=10)

    assert not sent_while_held, results
    assert results["stop"] is None, results
    assert isinstance(results["send"], DirectOfferStoppedByRecipient), results
    with SessionLocal() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(DirectOffer)
                .where(DirectOffer.creator_id == creator.id)
            )
            == 1
        )


def run_in_thread(results: dict[str, Any], name: str, work: Callable[[Any], Any]):
    """Start `work(session)` on a thread of its own; its answer or its error
    lands in `results[name]`."""

    def run() -> None:
        with SessionLocal() as session:
            try:
                results[name] = work(session)
            except Exception as exc:  # collected and asserted by the test
                session.rollback()
                results[name] = exc

    thread = threading.Thread(target=run)
    thread.start()
    return thread


def offers_from(creator: Creator, phone: str) -> list[str]:
    with SessionLocal() as session:
        return list(
            session.scalars(
                select(DirectOffer.status).where(
                    DirectOffer.creator_id == creator.id,
                    DirectOffer.recipient_phone_hash == rules.hash_recipient_phone(phone),
                )
            ).all()
        )


def test_a_stop_waits_for_a_send_to_its_number_and_ends_the_offer_it_sent(
    world, monkeypatch
):
    """The other order of a stop racing a send: the send is held inside its
    transaction, after the number's lock; a stop at one of the creator's
    earlier links to that number must wait for it, then end the new offer
    too, so no offer from that creator is left waiting at that number. A
    stop that ended only the link tapped leaves the new one sent."""
    creator, phone = world.creator(), world.number()
    first = send(creator, phone)
    sending, release = threading.Event(), threading.Event()
    real_token = rules.new_link_token

    def held_token() -> str:
        sending.set()
        release.wait(timeout=10)
        return real_token()

    monkeypatch.setattr(rules, "new_link_token", held_token)
    results: dict[str, Any] = {}
    sender = run_in_thread(
        results,
        "send",
        lambda session: offers.send(
            session, creator, terms(phone), NOW + timedelta(minutes=1)
        ),
    )
    assert sending.wait(timeout=10)
    stopper = run_in_thread(
        results,
        "stop",
        lambda session: offers.stop(
            session, first.link_token, NOW + timedelta(minutes=2)
        ),
    )
    stopper.join(timeout=1)
    stopped_while_held = not stopper.is_alive()
    release.set()
    sender.join(timeout=10)
    stopper.join(timeout=10)

    assert not stopped_while_held, results
    assert isinstance(results["send"], offers.SentOffer), results
    assert results["stop"] is None, results
    assert sorted(offers_from(creator, phone)) == ["stopped", "stopped"]


def test_a_code_waits_for_a_stop_to_its_number_and_is_refused_by_it(world, monkeypatch):
    """A stop is held inside its transaction, after its locks; a code asked
    for on the creator's other link to that number, started then, must wait
    for it and find that offer stopped, never make a code beside it. Without
    the number's lock in the code's path, the code is made while the stop is
    held, and goes out after the holder said stop."""
    creator, phone = world.creator(), world.number()
    tapped, other = send(creator, phone), send(creator, phone)
    stopping, release = threading.Event(), threading.Event()
    real_end = offers._end

    def held_end(offer, status, now):
        real_end(offer, status, now)
        if status == "stopped":
            stopping.set()
            release.wait(timeout=10)

    monkeypatch.setattr(offers, "_end", held_end)
    results: dict[str, Any] = {}
    stopper = run_in_thread(
        results, "stop", lambda session: offers.stop(session, tapped.link_token, NOW)
    )
    assert stopping.wait(timeout=10)
    asker = run_in_thread(
        results,
        "code",
        lambda session: offers.request_code(
            session, other.link_token, NOW + timedelta(minutes=1), address=None
        ),
    )
    asker.join(timeout=1)
    coded_while_held = not asker.is_alive()
    release.set()
    stopper.join(timeout=10)
    asker.join(timeout=10)

    assert not coded_while_held, results
    assert results["stop"] is None, results
    assert isinstance(results["code"], DirectOfferStopped), results
    assert sorted(offers_from(creator, phone)) == ["stopped", "stopped"]
    with SessionLocal() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(OtpChallenge)
                .where(OtpChallenge.phone == phone)
            )
            == 0
        )


def test_the_hourly_job_skips_an_offer_held_by_an_acceptance(world):
    """The job never waits on an offer an acceptance holds (SKIP LOCKED): it
    leaves it, and the next run finds it accepted or still due."""
    creator, phone = world.creator(), world.number()
    sent = send(creator, phone)
    ran_out = NOW + DIRECT_OFFER_LIFETIME
    holding, release = threading.Event(), threading.Event()

    def hold() -> None:
        with SessionLocal() as session:
            session.execute(
                select(DirectOffer.id)
                .where(DirectOffer.id == sent.offer.id)
                .with_for_update()
            )
            holding.set()
            release.wait(timeout=10)
            session.rollback()

    holder = threading.Thread(target=hold)
    holder.start()
    holding.wait(timeout=10)
    try:
        started = time.monotonic()
        with SessionLocal() as session:
            offers.expire_and_erase(session, ran_out)
        waited = time.monotonic() - started
    finally:
        release.set()
        holder.join(timeout=10)

    assert waited < 2, waited
    assert offer_status(sent.offer.id) == "sent"
    with SessionLocal() as session:
        offers.expire_and_erase(session, ran_out)
    assert offer_status(sent.offer.id) == "expired"


def test_the_hourly_job_skips_a_code_another_transaction_holds(world):
    """The code purge never waits on a login code another transaction holds
    (SKIP LOCKED): it deletes the others and returns, and the next run
    deletes the one it skipped.

    The purge is global: a run deletes every unheld number's codes older
    than its cutoff, not only these. So the codes are made in 1981, a year
    no other test uses; they are committed (the threads need them) and
    removed with the world after. No other test commits a code that old
    (the privacy test's 1971 codes are rolled back), and a killed earlier
    run's leftovers, made at exactly this time, are deleted first. The suite
    runs serially; a purge at a later time in a test running alongside
    could reach these."""
    long_ago = datetime(1981, 1, 1, tzinfo=UTC)
    phones = [world.number() for _ in range(3)]
    with SessionLocal() as session:
        session.execute(delete(OtpChallenge).where(OtpChallenge.created_at == long_ago))
        session.add_all(
            OtpChallenge(
                phone=phone,
                code_hash="0" * 64,
                expires_at=long_ago + OTP_TTL,
                created_at=long_ago,
                updated_at=long_ago,
            )
            for phone in phones
        )
        session.commit()
    held_phone = phones[0]
    run_at = long_ago + login.CODES_COUNTED_FOR + timedelta(hours=1)
    holding, release = threading.Event(), threading.Event()

    def hold() -> None:
        with SessionLocal() as session:
            session.execute(
                select(OtpChallenge.id)
                .where(OtpChallenge.phone == held_phone)
                .with_for_update()
            )
            holding.set()
            release.wait(timeout=10)
            session.rollback()

    holder = threading.Thread(target=hold)
    holder.start()
    assert holding.wait(timeout=10)
    try:
        started = time.monotonic()
        with SessionLocal() as session:
            first = offers.expire_and_erase(session, run_at).codes_deleted
        waited = time.monotonic() - started
    finally:
        release.set()
        holder.join(timeout=10)

    def left() -> list[str]:
        with SessionLocal() as session:
            return list(
                session.scalars(
                    select(OtpChallenge.phone).where(OtpChallenge.phone.in_(phones))
                ).all()
            )

    assert waited < 2, waited
    assert first == 2
    assert left() == [held_phone]
    with SessionLocal() as session:
        assert offers.expire_and_erase(session, run_at).codes_deleted == 1
    assert left() == []


def test_an_offer_erased_while_an_acceptance_waits_is_not_found(world, monkeypatch):
    """A creator's erasure deletes their waiting offers while holding the
    creator's row, which an acceptance waits on; the acceptance then finds
    the offer gone and answers not found, never a raw error."""
    creator, phone = world.creator(), world.number()
    sent = send(creator, phone)
    code = code_for(sent)
    real_check = login.check_phone_code

    def check_then_erase(db, *args, **kwargs):
        challenge = real_check(db, *args, **kwargs)
        with SessionLocal() as other:
            other.execute(delete(DirectOffer).where(DirectOffer.id == sent.offer.id))
            other.commit()
        return challenge

    monkeypatch.setattr(login, "check_phone_code", check_then_erase)

    (result,) = run_together(accept_with(sent.link_token, code, sent.offer.terms_sha256))

    assert isinstance(result, DirectOfferNotFound), result
    assert brands_on(phone) == 0


def test_a_creator_suspended_while_an_acceptance_waits_is_not_found(world, monkeypatch):
    """The link was read while the creator stood; their suspension lands
    before the acceptance locks their row, which it reads again under that
    lock, so no deal is made with a suspended creator."""
    creator, phone = world.creator(), world.number()
    sent = send(creator, phone)
    code = code_for(sent)
    real_check = login.check_phone_code

    def check_then_suspend(db, *args, **kwargs):
        challenge = real_check(db, *args, **kwargs)
        with SessionLocal() as other:
            account = other.get_one(Account, creator.account_id)
            account.suspended_at = NOW
            account.suspension_reason = "fake_profile"
            other.commit()
        return challenge

    monkeypatch.setattr(login, "check_phone_code", check_then_suspend)

    (result,) = run_together(accept_with(sent.link_token, code, sent.offer.terms_sha256))

    assert isinstance(result, DirectOfferNotFound), result
    assert brands_on(phone) == 0
    assert offer_status(sent.offer.id) == "sent"


def backend_pid(session: Any) -> int:
    pid: int = session.scalar(text("SELECT pg_backend_pid()"))
    return pid


def blocked_by(pid: int) -> list[int]:
    """The backends `pid` waits on now (pg_blocking_pids), read from a
    connection of its own."""
    with SessionLocal() as watcher:
        found: list[int] = watcher.scalar(
            text("SELECT pg_blocking_pids(:pid)"), {"pid": pid}
        )
        return found


def wait_until(condition: Callable[[], bool], timeout: float = 10) -> bool:
    """Poll `condition` until it holds, or give up after `timeout` seconds."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return False


@pytest.mark.parametrize("erasure_meets", ["oldest_first", "newest_first"])
def test_a_stop_and_the_creator_s_erasure_at_once_never_deadlock(world, erasure_meets):
    """Driven, not left to luck (testing.md section 4): the row the erasure
    meets first is held, so a creator's erasure, started first, waits on it;
    then a "stop these" on the older link waits too. Released, the erasure
    takes both rows and deletes them, and the stop finds its offer gone: a
    clean not found, never a 500.

    `oldest_first`: the offers' ids and their sending times agree. Before
    D-207 the stop locked the tapped row first and the creator's other
    waiting offers after; tapping the newer link, it held that row while the
    erasure held the older: each waited for the other, and PostgreSQL killed
    one with 40P01. `newest_first`: the older id was sent later, and the
    erasure's session is made to read the creator's offers by their index,
    as a large table would, which meets them newest sent first; a delete
    that locked rows as it met them held the newer while the stop, oldest
    id first, held the older. Since D-207 both lock oldest id first."""
    creator, phone = world.creator(), world.number()
    if erasure_meets == "oldest_first":
        older, newer = send(creator, phone), send(creator, phone)
        tapped, met_first = newer, older
    else:
        older = send(creator, phone, at=NOW + timedelta(hours=1))
        newer = send(creator, phone, at=NOW)
        tapped, met_first = older, newer
    assert older.offer.id < newer.offer.id
    pids: dict[str, int] = {}
    results: dict[str, Any] = {}

    def run(name: str, work: Callable[[Any], Any]) -> threading.Thread:
        def target() -> None:
            with SessionLocal() as session:
                pids[name] = backend_pid(session)
                try:
                    results[name] = work(session)
                except Exception as exc:  # collected and asserted below
                    session.rollback()
                    results[name] = exc

        thread = threading.Thread(target=target, daemon=True)
        thread.start()
        return thread

    def erase(session: Any) -> str:
        if erasure_meets == "newest_first":
            session.execute(text("SET LOCAL enable_seqscan = off"))
        offers.erase_for_creator(session, creator.id)
        session.commit()
        return "erased"

    with SessionLocal() as holder:
        holder_pid = backend_pid(holder)
        holder.execute(
            select(DirectOffer.id)
            .where(DirectOffer.id == met_first.offer.id)
            .with_for_update()
        )
        eraser = run("erase", erase)
        assert wait_until(
            lambda: "erase" in pids and blocked_by(pids["erase"]) == [holder_pid]
        ), "the erasure never waited on the held row"
        stopper = run(
            "stop",
            lambda session: offers.stop(
                session, tapped.link_token, NOW + timedelta(hours=2)
            ),
        )
        assert wait_until(lambda: "stop" in pids and blocked_by(pids["stop"]) != []), (
            "the stop never waited"
        )
        holder.rollback()
    eraser.join(timeout=15)
    stopper.join(timeout=15)

    assert not eraser.is_alive() and not stopper.is_alive(), results
    assert results["erase"] == "erased", results
    assert isinstance(results["stop"], DirectOfferNotFound), results
    assert offers_from(creator, phone) == []


@pytest.mark.parametrize("ending", ["withdraw", "expire"])
def test_a_code_after_an_ending_committed_meanwhile_is_refused(
    world, monkeypatch, ending
):
    """The link was read while the offer waited; a withdrawal, or the job's
    expiry, commits before the code takes its locks. The offer is read again
    under them, so no code is made for an offer that no longer waits."""
    creator, phone = world.creator(), world.number()
    sent = send(creator, phone)
    real_lock_number = offers._lock_number

    def end_then_lock(db: Any, phone_hash: str) -> None:
        with SessionLocal() as other:
            if ending == "withdraw":
                offers.withdraw(other, other.get_one(DirectOffer, sent.offer.id), NOW)
            else:
                offers.expire_and_erase(other, NOW + DIRECT_OFFER_LIFETIME)
        real_lock_number(db, phone_hash)

    monkeypatch.setattr(offers, "_lock_number", end_then_lock)

    (result,) = run_together(
        lambda session: offers.request_code(
            session, sent.link_token, NOW + timedelta(minutes=1), address=None
        )
    )

    expected = DirectOfferWithdrawn if ending == "withdraw" else DirectOfferExpired
    assert isinstance(result, expected), result
    assert offer_status(sent.offer.id) == (
        "withdrawn" if ending == "withdraw" else "expired"
    )
    with SessionLocal() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(OtpChallenge)
                .where(OtpChallenge.phone == phone)
            )
            == 0
        )


def test_an_offer_s_third_code_is_made_once(world, slow_writes):
    creator, phone = world.creator(), world.number()
    sent = send(creator, phone)
    for _ in range(rules.CODES_PER_OFFER - 1):
        with SessionLocal() as session:
            offers.request_code(session, sent.link_token, NOW, address=None)

    results = run_together(*(ask_code(sent) for _ in range(4)))

    assert sum(isinstance(r, offers.CodeRequest) for r in results) == 1, results
    assert sum(isinstance(r, DirectOfferCodesUsedUp) for r in results) == 3, results
    assert codes_of([sent.offer.id]) == rules.CODES_PER_OFFER


def test_a_creator_s_tenth_code_of_the_day_is_made_once(world, slow_writes):
    """Four links to four numbers share no lock but the creator's codes'
    lock, so without it all four count nine and all four are made."""
    creator = world.creator()
    sent = [send(creator, world.number()) for _ in range(rules.DAILY_OFFERS_PER_CREATOR)]
    first, racing = sent[:6], sent[6:]
    asked = 0
    for one in first:
        for _ in range(2):
            if asked < rules.DAILY_CODES_PER_CREATOR - 1:
                with SessionLocal() as session:
                    offers.request_code(session, one.link_token, NOW, address=None)
                asked += 1

    results = run_together(*(ask_code(one) for one in racing))

    assert sum(isinstance(r, offers.CodeRequest) for r in results) == 1, results
    assert sum(isinstance(r, DirectOfferCodeDailyLimit) for r in results) == 3, results
    assert codes_of([one.offer.id for one in sent]) == rules.DAILY_CODES_PER_CREATOR


def test_the_cleanup_leaves_nothing(world):
    """The fixture's removal is itself checked, so a race test never leaves
    rows that would change another test's counts."""
    creator, phone = world.creator(), world.number()
    send(creator, phone)
    world.remove()

    with SessionLocal() as session:
        assert (
            session.scalars(
                select(DirectOffer.id).where(DirectOffer.creator_id == creator.id)
            ).all()
            == []
        )
        assert (
            session.scalars(
                select(OtpChallenge.id).where(OtpChallenge.phone == phone)
            ).all()
            == []
        )
        assert (
            session.scalars(select(Creator.id).where(Creator.id == creator.id)).all()
            == []
        )
    world.creators.clear()
    world.phones.clear()
