"""A direct offer's codes, under limits of their own (D-235, the outsider
review's DM1 and DM10).

- an offer has 3 codes in its whole life (test_direct_offer_api.py);
- a number has 3 offer codes in any 24 hours, from every creator's offers;
- a creator's offers have 10 codes in a Tamil Nadu day, across every number,
  and the founders are alarmed, once, when the tenth is made;
- none of them is the number's login allowance, either way round;
- an offer code accepts that offer and nothing else, and a login code
  accepts no offer; a code of the other kind sent since neither replaces
  nor spends it; wrong guesses are counted per kind, so guessing at a
  link never locks the number out of signing in;
- a blocked number's codes count like any other's, so no limit tells the
  creator about the block (item 59);
- the hourly job lets a code's record go once it counts for nothing, never
  sooner, and a departing creator's go with them.
"""

import logging
import uuid
from collections.abc import Iterator
from datetime import timedelta

import pytest
from sqlalchemy import func, insert, select, text

from app.main import app
from app.modules.auth.models.otp_challenge import (
    MAX_OTP_ATTEMPTS,
    OtpChallenge,
)
from app.modules.auth.sender import FakeOtpSender, get_otp_sender
from app.modules.auth.service import MAX_VERIFY_ATTEMPTS_PER_WINDOW
from app.modules.deal_memo import direct_offer_rules as rules
from app.modules.deal_memo import direct_offer_service as offers
from app.modules.deal_memo.direct_offer_models import DirectOffer, DirectOfferCode
from app.modules.safety.models import AccountBlock
from tests.deal_flow import brand_user, creator_user
from tests.direct_offers import (
    ACCEPT_URL,
    CODE_URL,
    OFFERS_URL,
    accept_body,
    code_for,
    link,
    phone_of,
    sent,
    switch_on,
)
from tests.factories import fake_phone
from tests.query_counts import count_queries
from tests.step_up import STEP_UP_URL

LOGIN_REQUEST_URL = "/api/v1/auth/otp/request"
LOGIN_VERIFY_URL = "/api/v1/auth/otp/verify"
ALARM = "direct_offer.code_daily_limit_reached"


@pytest.fixture
def on(monkeypatch) -> None:
    switch_on(monkeypatch)


@pytest.fixture
def sender(client) -> Iterator[FakeOtpSender]:
    fake = FakeOtpSender()
    app.dependency_overrides[get_otp_sender] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_otp_sender, None)


def ask(client, offer: dict):
    return client.post(CODE_URL, headers=link(offer["link_token"]))


def code_records(db, offer_ids: list[str]) -> int:
    db.expire_all()
    return db.scalar(
        select(func.count())
        .select_from(DirectOfferCode)
        .where(DirectOfferCode.direct_offer_id.in_(offer_ids))
    )


def test_a_number_has_three_offer_codes_a_day_from_every_offer(
    client, db, clock, on, sender, unlimited
):
    """Four creators' offers to one number: three codes, then the number's
    cap, freed 24 hours after the first. Another number is untouched."""
    phone, other_phone = fake_phone(), fake_phone()
    four = [sent(client, creator_user(db, clock), phone) for _ in range(4)]
    elsewhere = sent(client, creator_user(db, clock), other_phone)
    first_at = clock.now
    for offer in four[:3]:
        assert ask(client, offer).status_code == 202
        clock.advance(timedelta(minutes=1))

    refused = ask(client, four[3])

    assert refused.status_code == 429
    assert refused.json()["code"] == "otp_send_limit_reached"
    assert refused.headers["retry-after"] == str(
        int((first_at + timedelta(days=1) - clock.now).total_seconds())
    )
    assert ask(client, elsewhere).status_code == 202
    clock.now = first_at + timedelta(days=1)
    assert ask(client, four[3]).status_code == 202
    assert len([one for one in sender.sent if one.phone == phone]) == 4


def test_offer_codes_never_use_up_the_number_s_login_codes(
    client, db, clock, on, sender, unlimited
):
    """DM10: three offer codes to a number, and its holder can still ask for
    three login codes at once; the login's own cap then holds as before."""
    phone = fake_phone()
    offer = sent(client, creator_user(db, clock), phone)
    for _ in range(3):
        assert ask(client, offer).status_code == 202

    logins = [
        client.post(LOGIN_REQUEST_URL, json={"phone": phone}).status_code
        for _ in range(4)
    ]

    assert logins == [202, 202, 202, 429]


def test_login_codes_never_use_up_the_number_s_offer_codes(
    client, db, clock, on, sender, unlimited
):
    """The other way round: a day's 10 login codes spent, an offer's code
    still goes."""
    phone = fake_phone()
    offer = sent(client, creator_user(db, clock), phone)
    answers = []
    for _ in range(4):
        for _ in range(3):
            answers.append(
                client.post(LOGIN_REQUEST_URL, json={"phone": phone}).status_code
            )
        clock.advance(timedelta(minutes=11))
    assert answers.count(202) == 10 and answers[-1] == 429

    assert ask(client, offer).status_code == 202


def test_step_up_codes_never_use_up_the_number_s_offer_codes(
    client, db, clock, on, sender, unlimited
):
    """Step-up codes share the login's allowance, never the offer codes':
    the holder of a number checking a risky change three times leaves an
    offer to that number its codes."""
    holder = brand_user(db, clock)
    phone = phone_of(db, holder)
    offer = sent(client, creator_user(db, clock), phone)
    for _ in range(3):
        step = client.post(
            STEP_UP_URL, json={"action": "delete_account"}, headers=holder.headers
        )
        assert step.status_code == 202, step.text

    assert ask(client, offer).status_code == 202


def test_a_creator_s_offers_have_ten_codes_a_tamil_nadu_day(
    client, db, clock, on, sender, unlimited, caplog
):
    """Ten offers to ten numbers, a code each: the eleventh code, at any of
    their links, waits for tomorrow in Tamil Nadu, and the founders are
    alarmed once, by the tenth. Another creator's offer to the same number
    still gets its code."""
    creator = creator_user(db, clock)
    numbers = [fake_phone() for _ in range(rules.DAILY_OFFERS_PER_CREATOR)]
    ten = [sent(client, creator, phone) for phone in numbers]
    caplog.set_level(logging.INFO)

    made = [ask(client, offer).status_code for offer in ten[:-1]]
    # Not a moment early: nine codes raise no alarm, the tenth does.
    assert not [r for r in caplog.records if r.getMessage().startswith(ALARM)]
    made.append(ask(client, ten[-1]).status_code)
    refused = ask(client, ten[0])

    assert made == [202] * rules.DAILY_CODES_PER_CREATOR
    assert refused.status_code == 429
    assert refused.json()["code"] == "direct_offer_code_daily_limit"
    assert refused.headers["retry-after"] == str(rules.seconds_until_tomorrow(clock.now))
    alarms = [r for r in caplog.records if r.getMessage().startswith(ALARM)]
    assert len(alarms) == 1 and alarms[0].levelno == logging.ERROR
    # An id, never a number (backend.md section 9).
    assert not any(phone in alarms[0].getMessage() for phone in numbers)
    other = sent(client, creator_user(db, clock), numbers[0])
    assert ask(client, other).status_code == 202
    clock.advance(timedelta(seconds=rules.seconds_until_tomorrow(clock.now)))
    assert ask(client, ten[0]).status_code == 202


def test_codes_at_offers_sent_on_earlier_days_count_in_today_s_ten(
    client, db, clock, on, sender, unlimited
):
    """The creator's 10 a day counts every code asked today, at offers sent
    today or on any earlier day still inside their 14 days: five sent 13
    days ago and five today, a code each, and the eleventh is refused."""
    creator = creator_user(db, clock)
    old = [sent(client, creator, fake_phone()) for _ in range(5)]
    clock.advance(timedelta(days=13))
    new = [sent(client, creator, fake_phone()) for _ in range(5)]

    made = [ask(client, offer).status_code for offer in old + new]
    refused = ask(client, old[0])

    assert made == [202] * rules.DAILY_CODES_PER_CREATOR
    assert refused.status_code == 429
    assert refused.json()["code"] == "direct_offer_code_daily_limit"


def test_a_withdrawal_hands_back_none_of_the_day_s_codes(
    client, db, clock, on, sender, unlimited
):
    creator = creator_user(db, clock)
    ten = [sent(client, creator, fake_phone()) for _ in range(10)]
    for offer in ten:
        assert ask(client, offer).status_code == 202
    for offer in ten[:5]:
        withdrawn = client.post(
            f"{OFFERS_URL}/{offer['id']}/withdraw", headers=creator.headers
        )
        assert withdrawn.status_code == 200

    offers.expire_and_erase(db, clock.now + timedelta(hours=1))

    refused = ask(client, ten[9])
    assert refused.status_code == 429
    assert refused.json()["code"] == "direct_offer_code_daily_limit"


def test_an_offer_code_signs_nobody_in(client, db, clock, on, sender, unlimited):
    phone = fake_phone()
    offer = sent(client, creator_user(db, clock), phone)
    code = code_for(client, sender, offer["link_token"], phone)

    response = client.post(
        LOGIN_VERIFY_URL, json={"phone": phone, "code": code, "role": "brand"}
    )

    assert response.status_code == 400
    assert response.json()["code"] == "otp_invalid"


def test_a_login_code_accepts_no_offer(client, db, clock, on, sender, unlimited):
    phone = fake_phone()
    offer = sent(client, creator_user(db, clock), phone)
    assert client.post(LOGIN_REQUEST_URL, json={"phone": phone}).status_code == 202
    login_code = sender.last_code_for(phone)
    assert login_code is not None

    response = client.post(
        ACCEPT_URL,
        json=accept_body(login_code, offer["terms_sha256"]),
        headers=link(offer["link_token"]),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "otp_invalid"
    assert db.get_one(DirectOffer, offer["id"]).status == "sent"


def test_a_login_code_sent_since_neither_replaces_nor_spends_the_offer_s(
    client, db, clock, on, sender, unlimited
):
    """Until D-235 the number's latest code of any kind was the one checked,
    so the holder signing in elsewhere made the offer's code useless."""
    phone = fake_phone()
    offer = sent(client, creator_user(db, clock), phone)
    offer_code = code_for(client, sender, offer["link_token"], phone)
    clock.advance(timedelta(seconds=1))
    assert client.post(LOGIN_REQUEST_URL, json={"phone": phone}).status_code == 202

    response = client.post(
        ACCEPT_URL,
        json=accept_body(offer_code, offer["terms_sha256"]),
        headers=link(offer["link_token"]),
    )

    assert response.status_code == 200, response.text
    purposes = db.scalars(
        select(OtpChallenge.purpose).where(
            OtpChallenge.phone == phone, OtpChallenge.consumed_at.is_(None)
        )
    ).all()
    assert purposes == ["login"]


def burn_guesses(client, sender, clock, offer: dict, phone: str) -> None:
    """Two of the offer's codes, each guessed wrong five times: the number's
    10 wrong guesses in 10 minutes, all at the link."""
    for _ in range(MAX_VERIFY_ATTEMPTS_PER_WINDOW // MAX_OTP_ATTEMPTS):
        right = code_for(client, sender, offer["link_token"], phone)
        wrong = "000000" if right != "000000" else "111111"
        for _ in range(MAX_OTP_ATTEMPTS):
            client.post(
                ACCEPT_URL,
                json=accept_body(wrong, offer["terms_sha256"]),
                headers=link(offer["link_token"]),
            )
        # The next code a moment later, as any real one is.
        clock.advance(timedelta(seconds=1))


def test_wrong_guesses_at_a_link_never_lock_the_number_out_of_signing_in(
    client, db, clock, on, sender, unlimited
):
    """DM10: the link's holder guessing wrong ten times leaves the number's
    holder signing in at once (D-235: each kind of code has its own count)."""
    phone = fake_phone()
    offer = sent(client, creator_user(db, clock), phone)
    burn_guesses(client, sender, clock, offer, phone)
    assert client.post(LOGIN_REQUEST_URL, json={"phone": phone}).status_code == 202
    login_code = sender.last_code_for(phone)

    response = client.post(
        LOGIN_VERIFY_URL, json={"phone": phone, "code": login_code, "role": "brand"}
    )

    assert response.status_code == 200, response.text


def test_guesses_at_a_link_are_still_capped(client, db, clock, on, sender, unlimited):
    """Ten wrong in 10 minutes, and even the right code waits."""
    phone = fake_phone()
    offer = sent(client, creator_user(db, clock), phone)
    burn_guesses(client, sender, clock, offer, phone)
    right = code_for(client, sender, offer["link_token"], phone)

    response = client.post(
        ACCEPT_URL,
        json=accept_body(right, offer["terms_sha256"]),
        headers=link(offer["link_token"]),
    )

    assert response.status_code == 429
    assert response.json()["code"] == "otp_verify_limit_reached"
    assert db.get_one(DirectOffer, offer["id"]).status == "sent"


def test_one_offer_s_code_accepts_no_other_offer_to_the_number(
    client, db, clock, on, sender, unlimited
):
    """The proposal's words: an offer code can only accept that offer."""
    phone = fake_phone()
    mine = sent(client, creator_user(db, clock), phone)
    theirs = sent(client, creator_user(db, clock), phone)
    code = code_for(client, sender, mine["link_token"], phone)

    response = client.post(
        ACCEPT_URL,
        json=accept_body(code, theirs["terms_sha256"]),
        headers=link(theirs["link_token"]),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "otp_invalid"
    assert db.get_one(DirectOffer, theirs["id"]).status == "sent"


def test_a_code_asked_at_another_link_since_never_spoils_this_offer_s(
    client, db, clock, on, sender, unlimited
):
    """Until the code was bound to its offer, any later code to the number,
    asked at any creator's link, replaced the one the brand had just been
    sent; a blocked creator's codes, made the same way though never
    delivered, could do it too."""
    phone = fake_phone()
    wanted = sent(client, creator_user(db, clock), phone)
    other = sent(client, creator_user(db, clock), phone)
    code = code_for(client, sender, wanted["link_token"], phone)
    clock.advance(timedelta(seconds=1))
    assert ask(client, other).status_code == 202

    response = client.post(
        ACCEPT_URL,
        json=accept_body(code, wanted["terms_sha256"]),
        headers=link(wanted["link_token"]),
    )

    assert response.status_code == 200, response.text


def test_a_refused_code_is_never_recorded(client, db, clock, on, sender, unlimited):
    """Refused by the number's cap, an attempt counts toward neither the
    offer's 3 nor the creator's 10."""
    phone = fake_phone()
    three = [sent(client, creator_user(db, clock), phone) for _ in range(3)]
    for offer in three:
        assert ask(client, offer).status_code == 202
    fourth = sent(client, creator_user(db, clock), phone)

    for _ in range(2):
        assert ask(client, fourth).status_code == 429

    assert code_records(db, [fourth["id"]]) == 0


def test_a_blocked_number_s_codes_count_like_any_other_s(
    client, db, clock, on, sender, unlimited
):
    """Nothing is delivered to a number whose account blocked the creator,
    but each code is counted: skipped, the fourth would be answered
    differently, and the creator, who holds the link, would learn of the
    block (item 59)."""
    creator, brand = creator_user(db, clock), brand_user(db, clock)
    phone = phone_of(db, brand)
    db.add(
        AccountBlock(
            blocker_account_id=brand.account_id, blocked_account_id=creator.account_id
        )
    )
    db.flush()
    offer = sent(client, creator, phone)

    answers = [ask(client, offer).status_code for _ in range(4)]

    assert answers == [202, 202, 202, 409]
    assert [one for one in sender.sent if one.phone == phone] == []
    assert code_records(db, [offer["id"]]) == 3


def test_the_job_lets_a_code_s_record_go_once_it_counts_for_nothing(
    client, db, clock, on, sender, unlimited
):
    """Kept while its offer waits, however old; kept for 24 hours after it
    was made, however the offer ended; deleted after both."""
    creator = creator_user(db, clock)
    waiting, ended = (
        sent(client, creator, fake_phone()),
        sent(client, creator, fake_phone()),
    )
    for offer in (waiting, ended):
        assert ask(client, offer).status_code == 202
    asked_at = clock.now
    withdrawn = client.post(
        f"{OFFERS_URL}/{ended['id']}/withdraw", headers=creator.headers
    )
    assert withdrawn.status_code == 200

    inside = offers.expire_and_erase(db, asked_at + timedelta(hours=23, minutes=59))
    assert inside.offer_codes_deleted == 0
    assert code_records(db, [ended["id"]]) == 1

    past = offers.expire_and_erase(db, asked_at + timedelta(days=1))
    assert past.offer_codes_deleted == 1
    assert code_records(db, [ended["id"]]) == 0
    assert code_records(db, [waiting["id"]]) == 1


def test_an_offer_s_codes_go_after_a_day_even_where_an_account_holds_the_number(
    client, db, clock, on, sender, unlimited
):
    """A held number's login codes are its own and stay; a direct offer's
    codes to it are not, and go once 24 hours old (D-235)."""
    brand = brand_user(db, clock)
    phone = phone_of(db, brand)
    offer = sent(client, creator_user(db, clock), phone)
    assert ask(client, offer).status_code == 202
    assert client.post(LOGIN_REQUEST_URL, json={"phone": phone}).status_code == 202
    asked_at = clock.now

    offers.expire_and_erase(db, asked_at + timedelta(days=1))

    db.expire_all()
    left = db.scalars(
        select(OtpChallenge.purpose).where(OtpChallenge.phone == phone)
    ).all()
    assert "direct_offer" not in left
    assert "login" in left


def test_only_the_offer_s_latest_code_accepts_it(
    client, db, clock, on, sender, unlimited
):
    """A brand that asks again ("send it again") must type the newer code:
    the older one, asked a second before at the same link, is refused and
    the newer accepts (D-235, the latest code recorded for the offer)."""
    phone = fake_phone()
    offer = sent(client, creator_user(db, clock), phone)
    first = code_for(client, sender, offer["link_token"], phone)
    clock.advance(timedelta(seconds=1))
    second = code_for(client, sender, offer["link_token"], phone)
    # Two random 6-digit codes are equal one time in a million.
    assert first != second

    older = client.post(
        ACCEPT_URL,
        json=accept_body(first, offer["terms_sha256"]),
        headers=link(offer["link_token"]),
    )
    newer = client.post(
        ACCEPT_URL,
        json=accept_body(second, offer["terms_sha256"]),
        headers=link(offer["link_token"]),
    )

    assert older.status_code == 400
    assert older.json()["code"] == "otp_invalid"
    assert newer.status_code == 200, newer.text


def ended_offer_with_old_code_records(
    client, db, clock, count: int, *, on_disk_oldest_first: bool
) -> list[uuid.UUID]:
    """A withdrawn offer with `count` code records older than a day; their
    ids, oldest first. With `on_disk_oldest_first`, inserted oldest first
    with ids rising with age (the smallest ids there are), so a scan by heap
    or by primary key meets them oldest first, the nested-loop plan's worst
    case (D-226). Without, inserted newest first with ids falling with age,
    so neither the heap nor the key gives their age's order and only the
    purge's ORDER BY can."""
    creator = creator_user(db, clock)
    offer = sent(client, creator, fake_phone())
    gone = client.post(f"{OFFERS_URL}/{offer['id']}/withdraw", headers=creator.headers)
    assert gone.status_code == 200
    long_ago = clock.now - timedelta(days=3)
    ids = [
        uuid.UUID(int=n + 1 if on_disk_oldest_first else count - n) for n in range(count)
    ]
    rows = [
        {
            "id": row_id,
            "direct_offer_id": uuid.UUID(offer["id"]),
            "otp_challenge_id": None,
            "created_at": long_ago + timedelta(seconds=n),
            "updated_at": long_ago + timedelta(seconds=n),
        }
        for n, row_id in enumerate(ids)
    ]
    db.execute(insert(DirectOfferCode), rows if on_disk_oldest_first else rows[::-1])
    return ids


def records_left(db, ids: list[uuid.UUID]) -> list[uuid.UUID]:
    db.expire_all()
    return sorted(
        db.scalars(select(DirectOfferCode.id).where(DirectOfferCode.id.in_(ids))).all()
    )


def test_each_run_lets_go_at_most_a_batch_of_code_records_oldest_first(
    client, db, clock, on
):
    """`JOB_BATCH` + 1 records past the day: the first run deletes exactly a
    batch, the oldest, and leaves the newest; the next run deletes it."""
    ids = ended_offer_with_old_code_records(
        client, db, clock, offers.JOB_BATCH + 1, on_disk_oldest_first=False
    )

    first = offers.expire_and_erase(db, clock.now)
    left = records_left(db, ids)
    second = offers.expire_and_erase(db, clock.now + timedelta(hours=1))

    assert first.offer_codes_deleted == offers.JOB_BATCH == 1000
    assert left == [ids[-1]]
    assert second.offer_codes_deleted == 1
    assert records_left(db, ids) == []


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


@pytest.mark.parametrize("limit", [1, 3, 7])
def test_a_run_never_lets_go_past_its_batch_whatever_plan_postgres_picks(
    client, db, clock, on, monkeypatch, limit
):
    """D-226 for the code records: the rows are chosen once (a materialized
    CTE), so a nested-loop plan that runs the subquery again per row never
    deletes past the batch."""
    ids = ended_offer_with_old_code_records(
        client, db, clock, limit + 5, on_disk_oldest_first=True
    )
    monkeypatch.setattr(offers, "JOB_BATCH", limit)
    for planner_switch in NESTED_LOOP_ONLY:
        db.execute(text(f"SET LOCAL {planner_switch} = off"))

    deleted = offers._forget_old_offer_codes(db, clock.now)

    assert deleted == limit
    assert records_left(db, ids) == ids[limit:]


def test_one_code_is_never_recorded_for_two_offers(client, db, clock, on, sender):
    """`uq_direct_offer_code_otp_challenge_id`, written past the app: a
    second record naming the same code is refused by the database."""
    from sqlalchemy.exc import IntegrityError

    phone = fake_phone()
    creator = creator_user(db, clock)
    one, two = sent(client, creator, phone), sent(client, creator, fake_phone())
    assert ask(client, one).status_code == 202
    challenge_id = db.scalar(
        select(DirectOfferCode.otp_challenge_id).where(
            DirectOfferCode.direct_offer_id == uuid.UUID(one["id"])
        )
    )
    assert challenge_id is not None

    with (
        pytest.raises(IntegrityError, match="uq_direct_offer_code_otp_challenge_id"),
        db.begin_nested(),
    ):
        db.execute(
            text(
                "INSERT INTO direct_offer_code "
                "(id, direct_offer_id, otp_challenge_id, created_at, updated_at) "
                "VALUES (:id, :offer, :code, now(), now())"
            ),
            {"id": uuid.uuid4(), "offer": uuid.UUID(two["id"]), "code": challenge_id},
        )


def test_a_departing_creator_s_code_records_all_go(
    client, db, clock, on, sender, unlimited
):
    """Those of the offer that became a deal too: the offer stays as deal
    history, which a code's time is no part of."""
    creator = creator_user(db, clock)
    phone = fake_phone()
    accepted, waiting = sent(client, creator, phone), sent(client, creator, fake_phone())
    code = code_for(client, sender, accepted["link_token"], phone)
    took = client.post(
        ACCEPT_URL,
        json=accept_body(code, accepted["terms_sha256"]),
        headers=link(accepted["link_token"]),
    )
    assert took.status_code == 200, took.text
    assert ask(client, waiting).status_code == 202
    creator_id = db.get_one(DirectOffer, accepted["id"]).creator_id

    offers.erase_for_creator(db, creator_id)
    db.flush()

    assert code_records(db, [accepted["id"], waiting["id"]]) == 0
    assert db.get_one(DirectOffer, accepted["id"]).status == "accepted"


def test_asking_for_a_code_makes_a_fixed_number_of_queries(
    client, db, clock, on, sender, unlimited
):
    """The day's count is one query, by each record's offer, however many
    codes the creator's links already had."""
    creator = creator_user(db, clock)
    few = [sent(client, creator, fake_phone()) for _ in range(2)]
    many = [sent(client, creator, fake_phone()) for _ in range(7)]
    with count_queries() as first:
        assert ask(client, few[0]).status_code == 202
    for offer in many:
        assert ask(client, offer).status_code == 202
    with count_queries() as later:
        assert ask(client, few[1]).status_code == 202

    # The test's own transaction adds savepoints as its commits come; they
    # are not the route's queries.
    def route_queries(statements: list[str]) -> list[str]:
        return [sql for sql in statements if not sql.startswith(("SAVEPOINT", "RELEASE"))]

    assert len(route_queries(later)) == len(route_queries(first))
