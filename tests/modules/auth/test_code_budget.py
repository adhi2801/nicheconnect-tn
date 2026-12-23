"""The budget on login codes across everyone, and the lane past it (D-227).

Against the real Valkey the suite shares, each test under a key prefix of
its own (`tests/conftest.py`). Every cap is shown refusing exactly at its
number and opening again as its window moves; the alarm is shown firing at
its threshold, once, and refusing nothing; the lane is shown letting only
its own number past.
"""

import logging
import threading
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
import redis
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import Settings, settings
from app.core.redis_client import get_redis
from app.main import app
from app.modules.auth import code_budget, known_device
from app.modules.auth.code_budget import block_of, network_of, note_used
from app.modules.auth.exceptions import CodesResting, OtpSendLimitReached, RoleMismatch
from app.modules.auth.models.otp_challenge import LOGIN_PURPOSE, OtpChallenge
from app.modules.auth.sender import FakeOtpSender, get_otp_sender
from app.modules.auth.service import (
    check_phone_code,
    request_otp,
    spend_code,
    verify_otp,
)
from app.modules.auth.step_up_service import request_code
from app.modules.safety.models import AccountBlock
from tests.deal_flow import creator_user
from tests.direct_offers import CODE_URL, link, sent, switch_on
from tests.factories import FIXED_NOW, create_account

pytestmark = pytest.mark.usefixtures("code_budget_as_set")

REQUEST_URL = "/api/v1/auth/otp/request"
VERIFY_URL = "/api/v1/auth/otp/verify"
BUDGET_LOGGER = "app.modules.auth.code_budget"


def phone_in_block(block: int, n: int) -> str:
    """The n-th number of block `block` (10,000 numbers a block)."""
    return f"+91987{block:03d}{n:04d}"


def spread_phone(n: int) -> str:
    """A number in a block of its own, so only the cap under test can refuse."""
    return phone_in_block(n, 0)


def reserve(phone: str, address: str | None, now, *, code_id: str | None = None):
    """code_budget.reserve, under a fresh code id unless one is given."""
    return code_budget.reserve(phone, address, now, code_id=code_id or uuid.uuid4().hex)


def used_codes(count: int, at, first: int = 1000) -> None:
    """`count` codes the budget counted at `at`, each then used."""
    for n in range(count):
        reserve(spread_phone(first + n), None, at, code_id=f"code-{n}")
        note_used(f"code-{n}", at)


def key(name: str) -> str:
    return f"{code_budget.KEY_PREFIX}:{name}"


def count(name: str) -> int:
    return int(get_redis().zcard(key(name)))


def caps(monkeypatch, **values: int) -> None:
    for name, value in values.items():
        monkeypatch.setattr(settings, f"code_budget_{name}", value)


def spend_the_hour() -> None:
    """Leave an hourly cap of 1 spent."""
    reserve(spread_phone(900), None, FIXED_NOW)


def budget_errors(caplog) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == BUDGET_LOGGER and r.levelno == logging.ERROR
    ]


# --- the numbers -----------------------------------------------------------


def test_the_caps_are_the_approved_numbers():
    """Adhi, 9 and 10 December 2026: 120 an hour, 1,000 a day, 20 an hour
    per network, 10 an hour per block; the alarm at 30 codes; passes 90 days."""
    fields = Settings.model_fields
    assert fields["code_budget_per_hour"].default == 120
    assert fields["code_budget_per_day"].default == 1_000
    assert fields["code_budget_per_network_hour"].default == 20
    assert fields["code_budget_per_block_hour"].default == 10
    assert code_budget.GUARD_MIN_SENT == 30
    assert timedelta(days=90) == known_device.DEVICE_PASS_TTL


# --- where a number and an address fall ------------------------------------


def test_a_block_is_the_number_without_its_last_four_digits():
    assert block_of("+919876543210") == "+91987654"
    assert block_of("+919876540000") == block_of("+919876549999")
    assert block_of("+919876550000") != block_of("+919876549999")


@pytest.mark.parametrize(
    ("address", "network"),
    [
        ("2001:db8:1:1::a", "2001:db8:1:1::/64"),
        ("2001:db8:1:1:ffff:ffff:ffff:ffff", "2001:db8:1:1::/64"),
        ("2001:db8:1:2::a", "2001:db8:1:2::/64"),
        ("49.36.10.20", None),
        ("::ffff:49.36.10.20", None),
        ("testclient", None),
        ("", None),
    ],
)
def test_only_an_ipv6_address_has_a_network(address, network):
    """IPv4 gets no network cap: carrier-grade NAT puts thousands of strangers
    behind one address (Adhi, 10 December 2026; review AU5)."""
    assert network_of(address) == network


# --- each cap, exactly at its number, and its window -----------------------


def test_the_hourly_cap_refuses_the_next_code_until_the_oldest_is_an_hour_old(
    monkeypatch,
):
    caps(monkeypatch, per_hour=3)
    for n in range(3):
        reserve(spread_phone(n), None, FIXED_NOW + timedelta(minutes=n))

    with pytest.raises(CodesResting) as refused:
        reserve(spread_phone(3), None, FIXED_NOW + timedelta(minutes=10))
    assert refused.value.headers == {"Retry-After": str(50 * 60)}

    with pytest.raises(CodesResting):
        reserve(spread_phone(4), None, FIXED_NOW + timedelta(minutes=59, seconds=59))
    reserve(spread_phone(5), None, FIXED_NOW + timedelta(hours=1))


def test_the_daily_cap_counts_a_whole_day_not_the_hour(monkeypatch):
    caps(monkeypatch, per_day=4)
    for n in range(4):
        reserve(spread_phone(n), None, FIXED_NOW + timedelta(hours=5 * n))

    with pytest.raises(CodesResting) as refused:
        reserve(spread_phone(4), None, FIXED_NOW + timedelta(hours=20))
    assert refused.value.headers == {"Retry-After": str(4 * 3600)}
    reserve(spread_phone(5), None, FIXED_NOW + timedelta(hours=24))


def test_a_block_of_numbers_has_its_own_cap_for_an_hour(monkeypatch):
    caps(monkeypatch, per_block_hour=3)
    for n in range(3):
        reserve(phone_in_block(1, n), None, FIXED_NOW)

    with pytest.raises(CodesResting):
        reserve(phone_in_block(1, 3), None, FIXED_NOW + timedelta(minutes=59))
    reserve(phone_in_block(2, 0), None, FIXED_NOW)
    reserve(phone_in_block(1, 4), None, FIXED_NOW + timedelta(hours=1))


def test_an_ipv6_network_has_its_own_cap_for_an_hour(monkeypatch):
    caps(monkeypatch, per_network_hour=2)
    reserve(spread_phone(0), "2001:db8:1:1::a", FIXED_NOW)
    reserve(spread_phone(1), "2001:db8:1:1::b", FIXED_NOW)

    with pytest.raises(CodesResting):
        reserve(spread_phone(2), "2001:db8:1:1::c", FIXED_NOW + timedelta(minutes=59))
    reserve(spread_phone(3), "2001:db8:1:2::a", FIXED_NOW)
    reserve(spread_phone(4), "2001:db8:1:1::d", FIXED_NOW + timedelta(hours=1))


def test_one_ipv4_address_is_never_capped_as_a_network(monkeypatch):
    caps(monkeypatch, per_network_hour=2)
    for n in range(6):
        reserve(spread_phone(n), "49.36.10.20", FIXED_NOW)
    for n in range(6, 9):
        reserve(spread_phone(n), "::ffff:49.36.10.20", FIXED_NOW)


def test_a_refused_code_is_counted_nowhere(monkeypatch):
    caps(monkeypatch, per_block_hour=1)
    reserve(phone_in_block(1, 0), None, FIXED_NOW)

    with pytest.raises(CodesResting):
        reserve(phone_in_block(1, 1), None, FIXED_NOW)
    assert count("sent") == 1


def test_a_code_a_network_refuses_is_not_counted_in_its_block(monkeypatch):
    caps(monkeypatch, per_network_hour=1)
    reserve(phone_in_block(5, 0), "2001:db8:1:1::a", FIXED_NOW)

    with pytest.raises(CodesResting):
        reserve(phone_in_block(5, 1), "2001:db8:1:1::b", FIXED_NOW)
    assert count(f"block:{block_of(phone_in_block(5, 0))}") == 1
    assert count("sent") == 1


# --- guarded mode: an alarm, never a refusal -------------------------------


def test_codes_nobody_uses_raise_the_alarm_and_still_go(monkeypatch, caplog):
    caps(monkeypatch, per_hour=1_000)
    with caplog.at_level(logging.INFO, logger=BUDGET_LOGGER):
        answers = [reserve(spread_phone(n), None, FIXED_NOW) for n in range(40)]

    # The 30th code reaches the threshold with none used; none is refused.
    assert [n for n, a in enumerate(answers) if a.guarded] == [29]
    assert budget_errors(caplog) == ["auth.code_budget_guarded"]


def test_a_quarter_used_keeps_the_alarm_quiet(monkeypatch, caplog):
    caps(monkeypatch, per_hour=1_000)
    used_codes(8, FIXED_NOW)  # 8 of 32 used: exactly a quarter
    with caplog.at_level(logging.INFO, logger=BUDGET_LOGGER):
        answers = [reserve(spread_phone(n), None, FIXED_NOW) for n in range(24)]

    assert not any(a.guarded for a in answers)
    assert budget_errors(caplog) == []


def test_just_under_a_quarter_used_raises_the_alarm(monkeypatch):
    caps(monkeypatch, per_hour=1_000)
    used_codes(7, FIXED_NOW)  # 7 used: under a quarter of the 30th code's 30

    answers = [reserve(spread_phone(n), None, FIXED_NOW) for n in range(23)]
    assert answers[22].guarded


def test_a_code_used_twice_counts_once():
    reserve(spread_phone(0), None, FIXED_NOW, code_id="one-code")
    note_used("one-code", FIXED_NOW)
    note_used("one-code", FIXED_NOW)

    assert count("used") == 1


def test_a_code_sent_past_the_budget_is_never_counted_used():
    """A code a pass let past the budget was never in its count, so using it
    must not raise the share used (re-review of 11 December 2026, finding
    5: 50 returning sign-ins an hour kept the alarm from ever sounding)."""
    note_used("sent-on-a-pass", FIXED_NOW)

    assert count("used") == 0


def test_returning_sign_ins_on_a_pass_never_quiet_the_alarm(monkeypatch):
    caps(monkeypatch, per_hour=1_000)
    for n in range(50):
        note_used(f"lane-{n}", FIXED_NOW)

    answers = [reserve(spread_phone(n), None, FIXED_NOW) for n in range(30)]
    assert answers[29].guarded


def test_codes_used_more_than_an_hour_ago_no_longer_count(monkeypatch):
    caps(monkeypatch, per_hour=1_000)
    used_codes(10, FIXED_NOW)
    later = FIXED_NOW + timedelta(hours=1)

    answers = [reserve(spread_phone(n), None, later) for n in range(30)]
    assert answers[29].guarded


# --- the alarms reach the founders once, not once a request ----------------


def test_a_spent_cap_alarms_once_then_quietly_refuses(monkeypatch, caplog):
    caps(monkeypatch, per_hour=1)
    reserve(spread_phone(0), "2001:db8:1:1::a", FIXED_NOW)

    with caplog.at_level(logging.INFO, logger=BUDGET_LOGGER):
        for n in range(1, 5):
            with pytest.raises(CodesResting):
                reserve(spread_phone(n), "2001:db8:1:1::a", FIXED_NOW)
    assert budget_errors(caplog) == ["auth.code_budget_spent scope=hour"]
    assert "98" not in caplog.text and "2001" not in caplog.text


def test_the_alarm_sounds_again_the_next_hour(monkeypatch, caplog):
    caps(monkeypatch, per_hour=1)
    reserve(spread_phone(0), None, FIXED_NOW)
    with pytest.raises(CodesResting):
        reserve(spread_phone(1), None, FIXED_NOW)
    # The alarm key ends with the hour, or each alarm would sound once ever.
    assert 0 < get_redis().pttl(key("alarm:hour")) <= 3_600_000
    get_redis().delete(key("alarm:hour"))  # what the hour's expiry does
    caplog.clear()

    with (
        caplog.at_level(logging.INFO, logger=BUDGET_LOGGER),
        pytest.raises(CodesResting),
    ):
        reserve(spread_phone(2), None, FIXED_NOW)
    assert budget_errors(caplog) == ["auth.code_budget_spent scope=hour"]


# --- failing closed --------------------------------------------------------


class _Unreachable:
    def eval(self, *args, **kwargs):
        raise redis.ConnectionError("no route to host")


@pytest.fixture(autouse=True)
def refusing(monkeypatch):
    """Most tests here prove the caps as they refuse; the app starts with
    refusing off (alarm only, Adhi, 11 December 2026), proven below."""
    monkeypatch.setattr(settings, "code_budget_refuses", True)


@pytest.fixture(autouse=True)
def no_outage_alarmed_yet(monkeypatch):
    """Each test starts as a process that has not yet reported an outage."""
    monkeypatch.setattr(code_budget, "_unreachable_alarmed_at", None)


def test_an_outage_reaches_the_founders_once_an_hour_not_per_request(monkeypatch, caplog):
    monkeypatch.setattr(code_budget, "get_redis", lambda: _Unreachable())
    ticks = iter([1_000.0, 1_001.0, 1_000.0 + 3_600])
    monkeypatch.setattr(code_budget, "_clock", lambda: next(ticks))

    with caplog.at_level(logging.INFO, logger=BUDGET_LOGGER):
        for n in range(3):
            with pytest.raises(CodesResting):
                reserve(spread_phone(n), None, FIXED_NOW)

    assert [r.levelname for r in caplog.records] == ["ERROR", "WARNING", "ERROR"]


def test_a_budget_that_cannot_be_counted_sends_nothing(monkeypatch, caplog):
    monkeypatch.setattr(code_budget, "get_redis", lambda: _Unreachable())

    with caplog.at_level(logging.ERROR), pytest.raises(CodesResting) as refused:
        reserve(spread_phone(0), None, FIXED_NOW)
    assert refused.value.headers == {"Retry-After": "60"}
    assert "auth.code_budget_unreachable" in caplog.text


def test_a_use_that_cannot_be_counted_never_fails_the_sign_in(db, monkeypatch, caplog):
    phone = spread_phone(0)
    pending = request_otp(db, phone, FIXED_NOW, address=None)
    monkeypatch.setattr(code_budget, "get_redis", lambda: _Unreachable())

    with caplog.at_level(logging.ERROR):
        result = verify_otp(db, phone, pending.code, "creator", FIXED_NOW)
    assert result.access_token
    assert "auth.code_budget_unreachable" in caplog.text


def test_a_known_phone_gets_its_code_when_the_budget_cannot_be_counted(db, monkeypatch):
    monkeypatch.setattr(code_budget, "get_redis", lambda: _Unreachable())
    phone = spread_phone(0)

    pending = request_otp(
        db,
        phone,
        FIXED_NOW,
        address=None,
        device_pass=known_device.pass_for(phone, FIXED_NOW),
    )
    assert pending.code


# --- at once ---------------------------------------------------------------


def test_requests_at_once_never_pass_the_cap_together(monkeypatch):
    caps(monkeypatch, per_hour=5)
    threads = 20
    barrier = threading.Barrier(threads)
    outcomes: list[str] = []
    lock = threading.Lock()

    def ask(n: int) -> None:
        barrier.wait()
        try:
            reserve(spread_phone(n), None, FIXED_NOW)
            result = "sent"
        except CodesResting:
            result = "resting"
        with lock:
            outcomes.append(result)

    workers = [threading.Thread(target=ask, args=(n,)) for n in range(threads)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()

    assert outcomes.count("sent") == 5
    assert outcomes.count("resting") == threads - 5
    assert count("sent") == 5


# --- the lane: a phone that signed in before -------------------------------


def test_a_pass_holds_only_for_its_own_number_until_it_ends():
    phone = spread_phone(0)
    device_pass = known_device.pass_for(phone, FIXED_NOW)

    assert known_device.holds(phone, device_pass, FIXED_NOW + timedelta(days=89))
    assert not known_device.holds(phone, device_pass, FIXED_NOW + timedelta(days=90))
    assert not known_device.holds(spread_phone(1), device_pass, FIXED_NOW)


@pytest.mark.parametrize(
    "device_pass",
    [
        None,
        "",
        "garbage",
        "123.",
        ".abc",
        "١٢٣.abc",
        "9" * 200,
        "99999999999.zz",
        # Non-ASCII in the MAC made compare_digest raise, a 500 on a
        # public route (re-review of 11 December 2026, finding 4).
        "9999999999.\u00e9",
        "9999999999." + "\u00e9" * 64,
        "9999999999." + "A" * 64,
    ],
)
def test_anything_else_is_no_pass(device_pass):
    assert not known_device.holds(spread_phone(0), device_pass, FIXED_NOW)


def test_a_pass_whose_end_was_changed_is_refused():
    phone = spread_phone(0)
    ends, _, mac = known_device.pass_for(phone, FIXED_NOW).partition(".")

    assert not known_device.holds(phone, f"{int(ends) + 86_400}.{mac}", FIXED_NOW)


def test_a_known_phone_gets_its_code_past_a_spent_budget(db, monkeypatch):
    caps(monkeypatch, per_hour=1)
    spend_the_hour()
    phone = spread_phone(0)
    its_pass = known_device.pass_for(phone, FIXED_NOW)

    request_otp(db, phone, FIXED_NOW, address=None, device_pass=its_pass)
    assert count("sent") == 1  # the lane's code is not counted

    with pytest.raises(CodesResting):
        request_otp(db, spread_phone(1), FIXED_NOW, address=None, device_pass=its_pass)


def test_the_lane_keeps_the_numbers_own_caps(db):
    phone = spread_phone(0)
    its_pass = known_device.pass_for(phone, FIXED_NOW)
    for _ in range(3):
        request_otp(db, phone, FIXED_NOW, address=None, device_pass=its_pass)

    with pytest.raises(OtpSendLimitReached):
        request_otp(db, phone, FIXED_NOW, address=None, device_pass=its_pass)


# --- where codes are sent and used -----------------------------------------


def test_a_login_code_past_the_budget_is_never_made(db, monkeypatch):
    caps(monkeypatch, per_hour=1)
    spend_the_hour()

    with pytest.raises(CodesResting):
        request_otp(db, spread_phone(1), FIXED_NOW, address=None)
    made = db.scalars(select(OtpChallenge).where(OtpChallenge.phone == spread_phone(1)))
    assert made.all() == []


def test_a_number_refused_by_its_own_cap_spends_no_budget(db):
    phone = spread_phone(0)
    for _ in range(3):
        request_otp(db, phone, FIXED_NOW, address=None)
    assert count("sent") == 3

    with pytest.raises(OtpSendLimitReached):
        request_otp(db, phone, FIXED_NOW, address=None)
    assert count("sent") == 3


def test_a_step_up_code_is_never_held_back_or_counted(db, monkeypatch):
    """It goes only to the signed-in person's own number, so a spent budget
    never stops "log out everywhere" in a takeover (D-227)."""
    caps(monkeypatch, per_hour=1)
    spend_the_hour()
    account = create_account(db, "creator", phone=spread_phone(0))

    code = request_code(db, account, "log_out_everywhere", "", FIXED_NOW)
    assert code.method == "phone_code"
    assert count("sent") == 1


def test_a_right_code_counts_as_used_only_once_spent(db):
    phone = spread_phone(0)
    pending = request_otp(db, phone, FIXED_NOW, address=None)

    check_phone_code(
        db, phone, pending.code, FIXED_NOW, purpose=LOGIN_PURPOSE
    )  # matched, not spent
    assert count("used") == 0

    verify_otp(db, phone, pending.code, "creator", FIXED_NOW)
    assert count("used") == 1


def test_a_spend_rolled_back_is_never_counted(db):
    """Counted after the commit, so a sign-in undone after its spend (a
    phone change refused as PhoneInUse) counts nothing, even when the same
    session commits something else later (re-review of 11 December 2026,
    finding 8)."""
    undone, kept = spread_phone(0), spread_phone(1)
    for phone in (undone, kept):
        request_otp(db, phone, FIXED_NOW, address=None)
    code = {
        c.phone: c
        for c in db.scalars(
            select(OtpChallenge).where(OtpChallenge.phone.in_((undone, kept)))
        )
    }

    spend_code(code[undone], FIXED_NOW)
    db.rollback()
    assert count("used") == 0

    spend_code(code[kept], FIXED_NOW)
    db.commit()
    used = get_redis().zrange(key("used"), 0, -1)
    assert used == [str(code[kept].id)]


def test_a_right_code_a_later_check_refuses_is_not_counted(db):
    phone = spread_phone(0)
    create_account(db, "admin", phone=phone)
    pending = request_otp(db, phone, FIXED_NOW, address=None)

    with pytest.raises(RoleMismatch):
        verify_otp(db, phone, pending.code, "brand", FIXED_NOW)
    assert count("used") == 0


# --- through the routes ----------------------------------------------------


def test_the_login_route_answers_503_when_the_budget_rests(client, monkeypatch):
    caps(monkeypatch, per_hour=1)
    spend_the_hour()

    response = client.post(REQUEST_URL, json={"phone": spread_phone(0)})

    assert response.status_code == 503
    assert response.json()["code"] == "codes_resting"
    assert int(response.headers["Retry-After"]) == 3600


def test_the_login_route_caps_the_callers_ipv6_network(client, monkeypatch):
    caps(monkeypatch, per_network_hour=1)
    one_network = TestClient(app, client=("2001:db8:1:1::a", 50000))
    another = TestClient(app, client=("2001:db8:1:2::a", 50000))

    first = one_network.post(REQUEST_URL, json={"phone": spread_phone(0)})
    assert first.status_code == 202
    refused = one_network.post(REQUEST_URL, json={"phone": spread_phone(1)})
    assert refused.status_code == 503
    assert refused.json()["code"] == "codes_resting"
    assert another.post(REQUEST_URL, json={"phone": spread_phone(2)}).status_code == 202


def test_a_sign_in_hands_the_phone_a_pass_that_opens_the_lane(client, monkeypatch):
    fake = FakeOtpSender()
    app.dependency_overrides[get_otp_sender] = lambda: fake
    phone = spread_phone(0)
    assert client.post(REQUEST_URL, json={"phone": phone}).status_code == 202
    signed_in = client.post(
        VERIFY_URL,
        json={"phone": phone, "code": fake.last_code_for(phone), "role": "creator"},
    )
    its_pass = signed_in.json()["device_pass"]
    assert known_device.holds(phone, its_pass, FIXED_NOW)

    caps(monkeypatch, per_hour=1)  # the sign-in's own code has spent it
    lane = client.post(
        REQUEST_URL, json={"phone": phone}, headers={"Known-Device": its_pass}
    )
    assert lane.status_code == 202
    without = client.post(REQUEST_URL, json={"phone": phone})
    assert without.status_code == 503


def test_the_offer_code_route_caps_the_link_openers_network(
    client, db, clock, monkeypatch
):
    switch_on(monkeypatch)
    creator = creator_user(db, clock)
    offers = [sent(client, creator, spread_phone(n)) for n in range(2)]
    caps(monkeypatch, per_network_hour=1)
    opener = TestClient(app, client=("2001:db8:1:1::a", 50000))

    first = opener.post(CODE_URL, headers=link(offers[0]["link_token"]))
    assert first.status_code == 202
    refused = opener.post(CODE_URL, headers=link(offers[1]["link_token"]))
    assert refused.status_code == 503
    assert refused.json()["code"] == "codes_resting"


def test_a_code_to_a_number_that_blocks_the_creator_still_spends_the_budget(
    client, db, clock, monkeypatch
):
    """Nothing is delivered, but the budget counts it: skipping it would
    answer a blocked number differently once the budget is spent, and so
    reveal the block (item 59, D-227)."""
    switch_on(monkeypatch)
    creator = creator_user(db, clock)
    phone = spread_phone(0)
    holder = create_account(db, "brand", phone=phone)
    offer = sent(client, creator, phone)
    db.add(
        AccountBlock(blocker_account_id=holder.id, blocked_account_id=creator.account_id)
    )
    db.flush()

    answer = client.post(CODE_URL, headers=link(offer["link_token"]))

    assert answer.status_code == 202
    assert count("sent") == 1


# --- every code is spent through spend_code --------------------------------

# Files that may set `consumed_at` themselves: none of them on a login code.
OWN_CONSUMED_AT = {
    "app/modules/auth/service.py",  # spend_code itself
    "app/modules/auth/passkeys.py",  # a passkey challenge row
    "app/modules/auth/step_up_service.py",  # a step-up code, never budgeted
}


def test_no_path_opens_a_savepoint_that_could_count_a_spend_early():
    """Spent codes are counted when the session commits; a savepoint
    released would fire that early, before the outer commit could still
    roll back, so the app opens none (review of 12 December 2026, finding
    4)."""
    root = Path(__file__).resolve().parents[3]
    opening = [
        path.relative_to(root).as_posix()
        for path in (root / "app").rglob("*.py")
        if "begin_nested(" in path.read_text(encoding="utf-8")
    ]

    assert opening == []


def test_a_closed_session_forgets_what_it_spent(db):
    """A session closed before it commits counts nothing at a later commit
    (review of 12 December 2026, finding 4)."""
    phone = spread_phone(0)
    request_otp(db, phone, FIXED_NOW, address=None)
    challenge = db.scalars(select(OtpChallenge).where(OtpChallenge.phone == phone)).one()

    spend_code(challenge, FIXED_NOW)
    db.close()
    db.commit()

    assert count("used") == 0


def test_only_spend_code_marks_a_login_code_used():
    """A login code spent anywhere but `spend_code` would never be counted
    used, so the alarm would read an attack into honest sign-ins
    (re-review of 11 December 2026, finding 7)."""
    root = Path(__file__).resolve().parents[3]
    setting = [
        path.relative_to(root).as_posix()
        for path in (root / "app").rglob("*.py")
        if ".consumed_at = " in path.read_text(encoding="utf-8")
    ]

    assert set(setting) == OWN_CONSUMED_AT


# --- alarm only, as the app starts (Adhi, 11 December 2026) ----------------


def test_the_app_starts_alarming_not_refusing():
    """Refusing waits for the website to keep the pass and for admin login
    to give one; until then a spent budget would lock out everyone."""
    assert Settings.model_fields["code_budget_refuses"].default is False


def test_a_reached_cap_alarms_once_and_the_code_still_goes(monkeypatch, caplog):
    monkeypatch.setattr(settings, "code_budget_refuses", False)
    caps(monkeypatch, per_hour=1)
    reserve(spread_phone(0), None, FIXED_NOW)

    with caplog.at_level(logging.INFO, logger=BUDGET_LOGGER):
        for n in range(1, 4):
            reserve(spread_phone(n), None, FIXED_NOW)

    assert count("sent") == 4  # every code went, and was counted
    assert budget_errors(caplog) == ["auth.code_budget_spent scope=hour refused=false"]
    assert caplog.text.count("auth.code_budget_reached scope=hour") == 2


@pytest.mark.parametrize(
    ("cap", "phones", "address"),
    [
        ("per_block_hour", lambda n: phone_in_block(7, n), None),
        ("per_network_hour", spread_phone, "2001:db8:1:1::a"),
        ("per_day", spread_phone, None),
    ],
)
def test_no_cap_refuses_while_refusing_is_off(monkeypatch, cap, phones, address):
    monkeypatch.setattr(settings, "code_budget_refuses", False)
    caps(monkeypatch, **{cap.removeprefix("code_budget_"): 1})

    for n in range(3):
        reserve(phones(n), address, FIXED_NOW)
    assert count("sent") == 3


def test_an_unreachable_budget_lets_the_code_go_while_refusing_is_off(
    db, monkeypatch, caplog
):
    monkeypatch.setattr(settings, "code_budget_refuses", False)
    monkeypatch.setattr(code_budget, "get_redis", lambda: _Unreachable())

    with caplog.at_level(logging.ERROR, logger=BUDGET_LOGGER):
        pending = request_otp(db, spread_phone(0), FIXED_NOW, address=None)
    assert pending.code
    assert "auth.code_budget_unreachable" in caplog.text


def test_the_login_route_sends_the_code_past_a_spent_budget_while_refusing_is_off(
    client, monkeypatch
):
    monkeypatch.setattr(settings, "code_budget_refuses", False)
    caps(monkeypatch, per_hour=1)
    spend_the_hour()

    answer = client.post(REQUEST_URL, json={"phone": spread_phone(1)})
    assert answer.status_code == 202


def test_a_second_cap_reached_in_the_same_call_never_silences_the_first(
    monkeypatch, caplog
):
    """With the hour spent and the block spent at once, the hour's alarm
    still reaches the founders (review of 12 December 2026, finding 1)."""
    monkeypatch.setattr(settings, "code_budget_refuses", False)
    caps(monkeypatch, per_hour=1, per_block_hour=1)
    reserve(phone_in_block(3, 0), None, FIXED_NOW)

    with caplog.at_level(logging.INFO, logger=BUDGET_LOGGER):
        reserve(phone_in_block(3, 1), None, FIXED_NOW)

    assert budget_errors(caplog) == ["auth.code_budget_spent scope=hour refused=false"]


@pytest.mark.parametrize("refuses", [False, True])
@pytest.mark.parametrize(
    ("cap", "phones", "address", "scope"),
    [
        ("per_block_hour", lambda n: phone_in_block(8, n), None, "block"),
        ("per_network_hour", spread_phone, "2001:db8:1:1::a", "network"),
    ],
)
def test_the_block_and_network_caps_alarm_once_an_hour(
    monkeypatch, caplog, refuses, cap, phones, address, scope
):
    """Every cap reached reaches the founders, once an hour per scope,
    whichever block or network it is (review of 12 December 2026,
    finding 2)."""
    monkeypatch.setattr(settings, "code_budget_refuses", refuses)
    caps(monkeypatch, **{cap: 1})
    reserve(phones(0), address, FIXED_NOW)

    with caplog.at_level(logging.INFO, logger=BUDGET_LOGGER):
        for n in range(1, 4):
            try:
                reserve(phones(n), address, FIXED_NOW)
            except CodesResting:
                assert refuses
    suffix = "" if refuses else " refused=false"
    assert budget_errors(caplog) == [f"auth.code_budget_spent scope={scope}{suffix}"]
    assert 0 < get_redis().pttl(key(f"alarm:{scope}")) <= 3_600_000
