"""Direct offers and the people in them: export and erasure (D-189, the
privacy impact assessment).

The creator's offers are in the creator's export, and the one that became
its deal in the brand's; the brand's number, and every keyed hash, are in
nobody's. A departing creator's offers that never became a deal are
erased with the account; one that did stays, as the deal's history, its
number and name already gone; nobody else's offer is touched. A stopped
offer keeps none of its terms (D-207). The login codes sent to a number no
account holds stay, counted by its caps, until the hourly job finds them
older than 24 hours (D-207, "purge after 24 h"), however its offers ended
and whether or not another still waits (its addendum of 3 December 2026).
"""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, insert, select, text

from app.core.rate_limit import limiter
from app.main import app
from app.modules.auth import service as login
from app.modules.auth.models.account import Account
from app.modules.auth.models.creator import Creator
from app.modules.auth.models.otp_challenge import OTP_TTL, OtpChallenge
from app.modules.auth.sender import FakeOtpSender, get_otp_sender
from app.modules.auth.service import CODES_COUNTED_FOR
from app.modules.deal_memo import direct_offer_service as offers
from app.modules.deal_memo.direct_offer_models import DIRECT_OFFER_LIFETIME, DirectOffer
from app.modules.me import export_service
from app.modules.me.account_deletion_registry import KEPT
from tests.deal_flow import brand_user, creator_user
from tests.direct_offers import (
    CODE_URL,
    OFFERS_URL,
    STOP_URL,
    accept,
    code_for,
    link,
    offer_body,
    phone_of,
    sent,
    switch_on,
)
from tests.factories import fake_phone

REQUEST_URL = "/api/v1/auth/otp/request"


@pytest.fixture
def on(monkeypatch) -> None:
    switch_on(monkeypatch)


@pytest.fixture
def sender(client) -> Iterator[FakeOtpSender]:
    fake = FakeOtpSender()
    app.dependency_overrides[get_otp_sender] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_otp_sender, None)


def section(db, account_id, clock) -> list[dict]:
    account = db.get_one(Account, account_id)
    for found in export_service.collect_sections(db, account, clock.now):
        if found.name == "direct_offers":
            return found.records
    raise AssertionError("no direct_offers section")


def creator_id_of(db, user) -> object:
    return db.scalars(
        select(Creator.id).where(Creator.account_id == user.account_id)
    ).one()


def test_the_creator_exports_every_offer_and_never_a_number(
    client, db, clock, on, sender
):
    creator, bystander = creator_user(db, clock), creator_user(db, clock)
    phone = fake_phone()
    waiting = sent(client, creator)
    accepted_offer = sent(client, creator, phone)
    accept(client, sender, accepted_offer, phone)
    sent(client, bystander)
    stored = db.get_one(DirectOffer, waiting["id"])

    rows = section(db, creator.account_id, clock)

    assert {row["id"] for row in rows} == {waiting["id"], accepted_offer["id"]}
    by_id = {row["id"]: row for row in rows}
    assert by_id[waiting["id"]]["brand_name"] == "Amma Sweets"
    assert by_id[accepted_offer["id"]]["status"] == "accepted"
    text = repr(rows)
    assert stored.recipient_phone is not None
    assert stored.recipient_phone not in text and phone not in text
    assert stored.recipient_phone_hash not in text and stored.token_hash not in text
    assert all(
        not ({"recipient_phone", "recipient_phone_hash", "token_hash"} & set(row))
        for row in rows
    )


def test_the_brand_exports_the_offer_that_became_its_deal(client, db, clock, on, sender):
    """Two brands, each made by accepting an offer (testing.md section 2: two
    of every kind), so a missing brand condition cannot pass by luck."""
    creator = creator_user(db, clock)
    phone, other_phone = fake_phone(), fake_phone()
    offer = sent(client, creator, phone)
    other_offer = sent(client, creator, other_phone)
    sent(client, creator)
    brand_account = accept(client, sender, offer, phone).json()["account"]["id"]
    other_account = accept(client, sender, other_offer, other_phone).json()["account"][
        "id"
    ]

    rows = section(db, brand_account, clock)
    other_rows = section(db, other_account, clock)

    assert [row["id"] for row in rows] == [offer["id"]]
    assert [row["id"] for row in other_rows] == [other_offer["id"]]


def test_erasing_a_creator_erases_offers_that_never_became_deals(
    client, db, clock, on, sender
):
    creator, bystander = creator_user(db, clock), creator_user(db, clock)
    phone = fake_phone()
    waiting = sent(client, creator)
    withdrawn = sent(client, creator)
    client.post(f"{OFFERS_URL}/{withdrawn['id']}/withdraw", headers=creator.headers)
    deal = sent(client, creator, phone)
    accept(client, sender, deal, phone)
    others = sent(client, bystander)

    offers.erase_for_creator(db, creator_id_of(db, creator))
    db.flush()

    left = set(
        db.scalars(
            select(DirectOffer.id).where(
                DirectOffer.id.in_(
                    [waiting["id"], withdrawn["id"], deal["id"], others["id"]]
                )
            )
        ).all()
    )
    assert {str(offer_id) for offer_id in left} == {deal["id"], others["id"]}


def test_the_whole_erasure_takes_a_creator_s_offers_with_it(client, db, clock, on):
    from tests.modules.me.test_account_deletion_erasure import due, person, run

    creator, bystander = creator_user(db, clock), creator_user(db, clock)
    mine = sent(client, creator)
    theirs = sent(client, bystander)
    due(db, person(db, creator), clock)

    assert run(db, clock).erased == 1

    ids = {mine["id"], theirs["id"]}
    left = {
        str(found)
        for found in db.scalars(select(DirectOffer.id).where(DirectOffer.id.in_(ids)))
    }
    assert left == {theirs["id"]}


def test_the_registry_keeps_only_offers_that_became_deals():
    kept = {table for kind in KEPT for table in kind.tables}

    assert "direct_offer" in kept
    assert frozenset({"direct_offer"}) == offers.EXPORTED_TABLES


def test_a_stopped_offer_is_exported_with_none_of_its_terms(client, db, clock, on):
    """A stop erases every term (D-207); the creator's export still reads the
    row cleanly, as the block it is, with nothing of the terms in it."""
    creator = creator_user(db, clock)
    offer = sent(client, creator)
    client.post(STOP_URL, headers=link(offer["link_token"]))

    (row,) = section(db, creator.account_id, clock)

    assert row["status"] == "stopped"
    assert row["deliverable_items"] == []
    erased = set(row) - {
        "id",
        "status",
        "currency",
        "deliverable_items",
        "expires_at",
        "ended_at",
        "created_at",
        "updated_at",
    }
    assert {key: row[key] for key in erased} == dict.fromkeys(erased)
    assert "terms_sha256" in erased and "content_due_on" in erased


# --- the number's codes: purged after 24 hours (D-207, "purge after 24 h") -------

ENDINGS = ["withdraw", "stop", "expire", "erase"]
# Just past and just inside every cap's window (auth.service.CODES_COUNTED_FOR).
PAST_THE_WINDOW = CODES_COUNTED_FOR + timedelta(minutes=1)
INSIDE_THE_WINDOW = CODES_COUNTED_FOR - timedelta(minutes=1)


def end(kind: str, client, db, clock, creator, offer: dict) -> None:
    """End `offer` the way `kind` names: each path that ends a waiting offer."""
    if kind == "withdraw":
        response = client.post(
            f"{OFFERS_URL}/{offer['id']}/withdraw", headers=creator.headers
        )
        assert response.status_code == 200, response.text
    elif kind == "stop":
        response = client.post(STOP_URL, headers=link(offer["link_token"]))
        assert response.status_code == 204, response.text
    elif kind == "expire":
        assert offers.expire_and_erase(db, clock.now + DIRECT_OFFER_LIFETIME).expired
    else:
        offers.erase_for_creator(db, creator_id_of(db, creator))
        db.flush()


def codes_for(db, phone: str) -> int:
    db.expire_all()
    return db.scalar(
        select(func.count()).select_from(OtpChallenge).where(OtpChallenge.phone == phone)
    )


def job_at(db, at) -> int:
    """One run of the hourly job at `at`; how many codes it deleted."""
    return offers.expire_and_erase(db, at).codes_deleted


@pytest.mark.parametrize("ending", ENDINGS)
def test_a_number_s_codes_stay_when_its_offer_ends_and_go_after_24_hours(
    client, db, clock, on, sender, ending
):
    """However the offer ends, its number's code stays, still counted by the
    caps; the job keeps it while it is inside every cap's 24 hours and
    deletes it once past them. Someone signing up meanwhile, a code for a
    number with no account and no offer made inside the window, keeps it."""
    creator = creator_user(db, clock)
    phone, signing_up = fake_phone(), fake_phone()
    sent_at = clock.now
    offer = sent(client, creator, phone)
    if ending == "expire":
        # Asked an hour before it runs out, so the expiry's own run of the
        # job finds the code inside the window.
        clock.advance(DIRECT_OFFER_LIFETIME - timedelta(hours=1))
    code_for(client, sender, offer["link_token"], phone)
    asked_at = clock.now

    if ending == "expire":
        assert offers.expire_and_erase(db, sent_at + DIRECT_OFFER_LIFETIME).expired
    else:
        end(ending, client, db, clock, creator, offer)

    assert codes_for(db, phone) == 1
    clock.now = asked_at + PAST_THE_WINDOW - timedelta(minutes=5)
    asked = client.post(REQUEST_URL, json={"phone": signing_up})
    assert asked.status_code == 202, asked.text
    job_at(db, asked_at + INSIDE_THE_WINDOW)
    assert codes_for(db, phone) == 1
    assert job_at(db, asked_at + PAST_THE_WINDOW) >= 1
    assert codes_for(db, phone) == 0
    assert codes_for(db, signing_up) == 1


def test_the_job_deletes_old_codes_even_while_another_offer_to_the_number_waits(
    client, db, clock, on, sender
):
    """Another creator's offer to the number still waits, but a code past
    every cap's 24 hours counts for nothing, so the job deletes it anyway
    (D-207, addendum of 3 December 2026). A code inside the window stays,
    so the waiting offer's holder still meets the number's caps."""
    creator, other_creator = creator_user(db, clock), creator_user(db, clock)
    phone = fake_phone()
    offer = sent(client, creator, phone)
    waiting = sent(client, other_creator, phone)
    code_for(client, sender, offer["link_token"], phone)
    old_at = clock.now
    end("withdraw", client, db, clock, creator, offer)
    clock.advance(timedelta(hours=23))
    code_for(client, sender, waiting["link_token"], phone)
    recent_at = clock.now

    assert job_at(db, old_at + PAST_THE_WINDOW) >= 1

    kept = db.scalars(
        select(OtpChallenge.created_at).where(OtpChallenge.phone == phone)
    ).all()
    assert kept == [recent_at]
    assert db.get_one(DirectOffer, waiting["id"]).status == "sent"


def test_the_job_never_touches_the_login_codes_of_a_number_an_account_holds(
    client, db, clock, on, sender
):
    """A held number's login codes are its holder's own and stay, however
    old; the direct offer's code to the same number goes after 24 hours
    (D-235)."""
    creator, brand = creator_user(db, clock), brand_user(db, clock)
    phone = phone_of(db, brand)
    offer = sent(client, creator, phone)
    code_for(client, sender, offer["link_token"], phone)
    assert client.post(REQUEST_URL, json={"phone": phone}).status_code == 202
    asked_at = clock.now
    end("withdraw", client, db, clock, creator, offer)
    logins_before = db.scalar(
        select(func.count())
        .select_from(OtpChallenge)
        .where(OtpChallenge.phone == phone, OtpChallenge.purpose == "login")
    )
    assert logins_before >= 1

    job_at(db, asked_at + PAST_THE_WINDOW)

    left = db.scalars(
        select(OtpChallenge.purpose).where(OtpChallenge.phone == phone)
    ).all()
    assert sorted(left) == ["login"] * logins_before


def test_withdrawing_and_sending_again_never_resets_the_number_s_caps(
    client, db, clock, on, sender, unlimited
):
    """The abuse an immediate purge allowed, and then the outsider review's
    DM1: a creator holding the links, withdrawing and sending again, asking
    three codes each time. Since D-235 a withdrawn offer keeps its place in
    the creator's weekly 3, and the number has 3 offer codes a day from
    every offer, so the loop gets 3 codes in all, the first offer's, and a
    fourth offer is never sent."""
    creator = creator_user(db, clock)
    phone = fake_phone()
    answers, sends = [], []
    for _ in range(4):
        response = client.post(
            OFFERS_URL, json=offer_body(phone), headers=creator.headers
        )
        sends.append(response.status_code)
        if response.status_code != 201:
            continue
        offer = response.json()
        for _ in range(3):
            answers.append(
                client.post(CODE_URL, headers=link(offer["link_token"])).status_code
            )
        end("withdraw", client, db, clock, creator, offer)
        clock.advance(timedelta(minutes=11))

    assert sends == [201, 201, 201, 429]
    assert answers == [202] * 3 + [429] * 6
    assert len([code for code in sender.sent if code.phone == phone]) == 3


def test_codes_are_counted_for_exactly_one_day():
    """The purge's age is pinned to the literal, not to the caps it is
    derived from: a shorter one (the 10 minutes of the guesses' window, or
    `min` in place of `max`) would let the job reset the 10 a day."""
    assert timedelta(days=1) == CODES_COUNTED_FOR


def test_ten_codes_a_day_hold_with_the_job_running_every_hour(client, db, clock, sender):
    """A number no account holds (a sign-up never finished) asks for 10
    codes spread across a day, the hourly job running at a quarter past
    every hour between them: the job deletes none still inside the day, so
    the 11th within the day is refused. Once the first code is a day old the
    job may delete it, and one more is sent."""
    phone = fake_phone()
    first_at = clock.now
    asks = [first_at + timedelta(hours=2, minutes=20) * n for n in range(10)]
    eleventh = first_at + timedelta(hours=23, minutes=50)
    runs = [first_at + timedelta(minutes=15) + timedelta(hours=h) for h in range(25)]

    def ask(at) -> int:
        for run in [run for run in runs if clock.now <= run < at]:
            job_at(db, run)
        clock.now = at
        limiter.reset()  # the number's own caps, not the per-IP limit
        return client.post(REQUEST_URL, json={"phone": phone}).status_code

    answers = [ask(at) for at in asks]
    refused = ask(eleventh)
    kept = codes_for(db, phone)
    after_a_day = ask(first_at + timedelta(days=1, minutes=20))

    assert answers == [202] * 10
    assert refused == 429
    assert kept == 10
    assert after_a_day == 202
    assert codes_for(db, phone) == 10
    assert len([code for code in sender.sent if code.phone == phone]) == 11


# The purge is global: a run deletes every unheld number's codes older than
# its cutoff, not only a test's own. 1971 is the earliest year any test makes
# a code in (the concurrency test's are in 1981, and the hourly-job test runs
# at 1900, making none), so a run at LONG_AGO + a day or two reaches only the
# codes made here, which the `db` fixture never commits, even beside another
# test's leftovers from a killed run.
LONG_AGO = datetime(1971, 1, 1, tzinfo=UTC)


def old_codes(db, ages: list[timedelta]) -> list[str]:
    """One login code per age, made at LONG_AGO + age for numbers no account
    holds, inserted newest first so their order on disk is not their age's;
    the numbers, in the same order as `ages`."""
    phones = [fake_phone() for _ in ages]
    made = sorted(zip(ages, phones, strict=True), reverse=True)
    db.execute(
        insert(OtpChallenge),
        [
            {
                "phone": phone,
                "code_hash": "0" * 64,
                "expires_at": LONG_AGO + age + OTP_TTL,
                "created_at": LONG_AGO + age,
                "updated_at": LONG_AGO + age,
            }
            for age, phone in made
        ],
    )
    return phones


def test_each_run_deletes_at_most_a_batch_of_codes_oldest_first(db):
    """`JOB_BATCH` + 1 codes past the window: the first run deletes exactly
    a batch, the oldest, and leaves the newest; the next run deletes it."""
    ages = [timedelta(seconds=n) for n in range(offers.JOB_BATCH + 1)]
    phones = old_codes(db, ages)
    run_at = LONG_AGO + CODES_COUNTED_FOR + timedelta(hours=1)

    first = job_at(db, run_at)
    left = db.scalars(
        select(OtpChallenge.phone).where(OtpChallenge.phone.in_(phones))
    ).all()
    second = job_at(db, run_at + timedelta(hours=1))

    assert first == offers.JOB_BATCH == 1000
    assert left == [phones[-1]]
    assert second == 1
    assert codes_for(db, phones[-1]) == 0


# Planner switches that leave Postgres only a nested-loop semi join that
# runs the IN subquery again for every row it scans (D-226).
NESTED_LOOP_ONLY = (
    "enable_hashjoin",
    "enable_mergejoin",
    "enable_material",
    "enable_hashagg",
    "enable_sort",
    "enable_seqscan",
)


def old_codes_in_age_order(db, count: int) -> list[str]:
    """`count` login codes past every window, for numbers no account holds,
    inserted oldest first with ids that rise with age (the smallest ids
    there are), so a scan by heap or by primary key meets them oldest
    first; the numbers, oldest first."""
    phones = [fake_phone() for _ in range(count)]
    db.execute(
        insert(OtpChallenge),
        [
            {
                "id": uuid.UUID(int=n + 1),
                "phone": phone,
                "code_hash": "0" * 64,
                "expires_at": LONG_AGO + timedelta(seconds=n) + OTP_TTL,
                "created_at": LONG_AGO + timedelta(seconds=n),
                "updated_at": LONG_AGO + timedelta(seconds=n),
            }
            for n, phone in enumerate(phones)
        ],
    )
    return phones


@pytest.mark.parametrize("limit", [1, 3, 7])
def test_a_run_never_deletes_past_its_limit_whatever_plan_postgres_picks(db, limit):
    """D-226: the rows are chosen once. Planned as a nested-loop semi join,
    a plain `IN (subquery ... LIMIT ... FOR UPDATE SKIP LOCKED)` is run
    again for each row scanned; each run passes over the rows this
    statement has already deleted and takes the next oldest, so one run
    deleted past its limit (1,001 of 1,000 on CI, 10 December 2026). The
    switches push Postgres to that plan, and the rows are met oldest first,
    so without the fix every one of the `limit + 5` codes is deleted, at
    every limit, on every run."""
    phones = old_codes_in_age_order(db, limit + 5)
    for planner_switch in NESTED_LOOP_ONLY:
        db.execute(text(f"SET LOCAL {planner_switch} = off"))

    deleted = login.forget_old_codes_of_unheld_numbers(
        db, LONG_AGO + CODES_COUNTED_FOR + timedelta(hours=1), limit=limit
    )

    assert deleted == limit
    assert [codes_for(db, phone) for phone in phones] == [0] * limit + [1] * 5


def test_a_code_exactly_24_hours_old_is_deleted_and_one_a_moment_younger_kept(db):
    """The boundary: a run at a code's `created_at + CODES_COUNTED_FOR`
    deletes it (`<=`), and keeps a code one microsecond younger, still
    inside every cap's window (item 149 review 2, finding 4)."""
    oldest, younger = old_codes(db, [timedelta(0), timedelta(microseconds=1)])

    deleted = job_at(db, LONG_AGO + CODES_COUNTED_FOR)

    assert deleted == 1
    assert codes_for(db, oldest) == 0
    assert codes_for(db, younger) == 1
