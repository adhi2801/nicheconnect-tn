"""Alerts reach the browsers people chose, and only as they chose (E1, D-254).

A fake push service answers over the real client, so what is tested is the
request as it would leave. Every alert is read back with the browser's keys.
"""

import json
import logging
import os
import uuid
from datetime import datetime, time, timedelta

import httpx2
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy import delete, select, update

from app.core import web_push
from app.core.clock import IST
from app.core.deadline import Deadline
from app.modules.auth import push_service
from app.modules.auth import service as login
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_phone_change import AccountPhoneChange
from app.modules.auth.models.auth_session import AuthSession
from app.modules.auth.models.push_subscription import PushSubscription
from app.modules.notifications import delivery_service, preference_service
from app.modules.notifications.delivery_models import NotificationDelivery
from app.modules.notifications.models import Notification
from tests.factories import build_campaign, create_account, unique_test_phone
from tests.query_counts import count_queries
from tests.web_push_browser import CONTACT, PUSH_KEY

NOON = datetime(2026, 9, 15, 12, 0, tzinfo=IST)
SIGNER = web_push.signer(PUSH_KEY, CONTACT)


class Browser:
    """One person's browser: its keys, its row, and what it was shown."""

    def __init__(self, db, account_id, at, host="fcm.googleapis.com"):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.secret = os.urandom(16)
        self.point = self.key.public_key().public_bytes(
            Encoding.X962, PublicFormat.UncompressedPoint
        )
        self.endpoint = f"https://{host}/send/{uuid.uuid4().hex}"
        self.session = uuid.uuid4()
        db.add(
            AuthSession(
                account_id=account_id,
                family_id=self.session,
                token_hash=uuid.uuid4().hex * 2,
                expires_at=at + timedelta(days=30),
                created_at=at,
            )
        )
        row = PushSubscription(
            account_id=account_id,
            browser="chrome",
            endpoint=self.endpoint,
            public_key=self.point,
            auth_secret=self.secret,
            session_id=self.session,
            last_seen_at=at,
            created_at=at,
        )
        db.add(row)
        db.flush()
        self.id = row.id

    def read(self, body: bytes) -> dict:
        salt, theirs = body[:16], body[21:86]
        shared = self.key.exchange(
            ec.ECDH(),
            ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs),
        )
        info = b"WebPush: info\x00" + self.point + theirs
        keying = web_push._derive(shared, self.secret, info, 32)
        key = web_push._derive(keying, salt, b"Content-Encoding: aes128gcm\x00", 16)
        nonce = web_push._derive(keying, salt, b"Content-Encoding: nonce\x00", 12)
        plain = AESGCM(key).decrypt(nonce, body[86:], None)
        assert plain[-1:] == b"\x02"
        return json.loads(plain[:-1])


class PushService:
    """Answers what it is told to, and keeps every request."""

    def __init__(self):
        self.requests: list[httpx2.Request] = []
        self.answers: dict[str, object] = {}
        self.during = lambda: None

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        self.during()
        answer = self.answers.get(str(request.url), 201)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, httpx2.Response):
            return answer
        return httpx2.Response(answer)

    def shown_to(self, browser: Browser) -> list[dict]:
        return [
            browser.read(r.content)
            for r in self.requests
            if str(r.url) == browser.endpoint
        ]


class World:
    def __init__(self, db):
        self.db = db
        self.now = NOON
        self.service = PushService()
        self.client = httpx2.Client(transport=httpx2.MockTransport(self.service))
        self.account_id = create_account(db, "creator").id
        self.browser = Browser(db, self.account_id, NOON - timedelta(days=2))

    def tell(self, kind="note_added", *, account_id=None, at=None, **fields):
        notice = Notification(
            account_id=account_id or self.account_id,
            notification_type=kind,
            created_at=at or self.now,
            **fields,
        )
        self.db.add(notice)
        self.db.flush()
        return notice

    def run(self, **fields) -> delivery_service.SendingRun:
        self.db.flush()
        return delivery_service.run(
            self.db, self.client, SIGNER, lambda: self.now, jitter=lambda: 0.0, **fields
        )

    def rows(self) -> list[NotificationDelivery]:
        return list(
            self.db.scalars(
                select(NotificationDelivery)
                .order_by(NotificationDelivery.created_at, NotificationDelivery.id)
                .execution_options(populate_existing=True)
            )
        )

    def ends(self) -> list[tuple[str, str | None]]:
        return [(row.state, row.reason) for row in self.rows()]

    def prefer(self, **fields):
        values = {
            "quiet_from": None,
            "quiet_until": None,
            "digest": "off",
            "digest_hour": 19,
            "muted_types": [],
            **fields,
        }
        preference_service.save(self.db, self.account_id, now=self.now, **values)


@pytest.fixture
def world(db) -> World:
    # Only this test's rows: the shared database may hold others' leftovers.
    db.execute(delete(PushSubscription))
    db.execute(delete(NotificationDelivery))
    return World(db)


# --- what is sent ----------------------------------------------------------------------


def test_a_notice_reaches_the_browser_once(world):
    world.tell()

    assert world.run().sent == 1
    world.now += timedelta(minutes=1)
    assert world.run() == delivery_service.SendingRun(0, 0, 0, 0, 0)

    [told] = world.service.shown_to(world.browser)
    assert told == {"v": 1, "about": "account", "count": 1, "urgent": False}
    [row] = world.rows()
    assert (row.state, row.sent_at, row.tries) == ("sent", NOON, 1)


def test_the_request_is_signed_kept_a_day_and_says_nothing_outside(world):
    world.tell("payment_not_received", details={"campaign_title": "Pongal sarees"})

    world.run()

    [request] = world.service.requests
    assert request.headers["TTL"] == "86400"
    assert request.headers["Urgency"] == "high"
    assert request.headers["Authorization"].startswith("vapid t=")
    assert len(request.headers["Topic"]) == 32
    [told] = world.service.shown_to(world.browser)
    assert told["urgent"] is True
    # Neither the browser's screen nor the push service is told what or whose.
    assert "Pongal" not in json.dumps(told)
    assert "payment" not in json.dumps(told) + str(request.headers)
    assert str(world.account_id) not in str(request.headers)


def test_every_browser_of_theirs_and_nobody_elses(world, db):
    second = Browser(db, world.account_id, NOON - timedelta(days=1))
    stranger = Browser(db, create_account(db, "brand").id, NOON - timedelta(days=1))
    world.tell()

    assert world.run().sent == 2

    assert len(world.service.shown_to(world.browser)) == 1
    assert len(world.service.shown_to(second)) == 1
    assert world.service.shown_to(stranger) == []


def test_turning_on_never_replays_the_past(world, db):
    """Not even the last day's, to a browser turned on this minute."""
    world.tell(at=NOON - timedelta(hours=1))
    new = Browser(db, world.account_id, NOON - timedelta(minutes=1))

    world.run()

    assert len(world.service.shown_to(world.browser)) == 1
    assert world.service.shown_to(new) == []


def test_what_is_a_day_old_is_not_news(world):
    world.tell(at=NOON - timedelta(hours=24))

    assert world.run().planned == 0


def test_a_notice_committed_late_is_not_passed_over(world):
    world.tell()
    world.run()
    world.now += timedelta(minutes=5)
    world.tell(at=NOON - timedelta(minutes=1))  # older than one already sent

    assert world.run().sent == 1


# --- what they chose ---------------------------------------------------------------------


def test_muted_stays_in_the_app_and_urgent_never_does(world):
    world.prefer(muted_types=["note_added"])
    world.tell("note_added")
    world.tell("payment_not_received")

    assert world.run().sent == 1

    assert sorted(world.ends(), key=str) == [("dropped", "muted"), ("sent", None)]


def test_quiet_hours_hold_until_morning_and_urgent_goes_at_night(world):
    world.now = NOON.replace(hour=23)
    world.tell("note_added")
    world.tell("payment_not_received")
    assert world.run().sent == 1

    world.now += timedelta(hours=8, minutes=59)
    assert world.run().sent == 0
    world.now += timedelta(minutes=1)
    assert world.run().sent == 1


def test_a_digest_is_one_alert_with_how_many(world):
    world.prefer(digest="daily", digest_hour=19)
    for _ in range(3):
        world.tell()
    assert world.run().sent == 0

    world.now = NOON.replace(hour=19)
    assert world.run().sent == 3

    [told] = world.service.shown_to(world.browser)
    assert (told["about"], told["count"]) == ("digest", 3)


def test_muting_while_it_waits_is_heard(world):
    world.now = NOON.replace(hour=23)
    world.tell("note_added")
    world.run()
    world.prefer(muted_types=["note_added"], quiet_from=time(22), quiet_until=time(8))

    world.now += timedelta(hours=9)
    world.run()

    assert world.service.requests == []
    assert world.ends() == [("dropped", "muted")]


def test_what_was_read_in_the_app_is_not_sent(world):
    world.tell(read_at=NOON)

    world.run()

    assert world.service.requests == []
    assert world.ends() == [("dropped", "already_seen")]


def test_two_security_notices_are_two_alerts(world):
    world.tell("session_ended")
    world.tell("session_ended")

    assert world.run().sent == 2

    topics = {request.headers["Topic"] for request in world.service.requests}
    assert len(topics) == 2


# --- when it does not work -----------------------------------------------------------------


@pytest.mark.parametrize(
    "answer", [503, 429, 408, httpx2.ConnectError("no"), httpx2.ReadTimeout("slow")]
)
def test_a_service_in_trouble_is_tried_three_times_then_left(world, answer):
    world.service.answers[world.browser.endpoint] = answer
    world.tell("session_ended")

    assert world.run().waiting == 1
    world.now += timedelta(seconds=59)
    world.run()
    assert len(world.service.requests) == 1  # its wait is not over
    world.now += timedelta(seconds=1)
    assert world.run().waiting == 1
    world.now += timedelta(minutes=2)
    assert world.run().failed == 1
    world.now += timedelta(hours=2)
    world.run()

    assert len(world.service.requests) == 3
    assert world.ends() == [("failed", "tries_spent")]


def test_the_wait_a_service_asks_for_is_kept_up_to_an_hour(world, db):
    patient = Browser(db, world.account_id, NOON - timedelta(days=1))
    for browser, seconds in ((world.browser, "600"), (patient, "999999")):
        world.service.answers[browser.endpoint] = httpx2.Response(
            429, headers={"Retry-After": seconds}
        )
    world.tell()

    world.run()

    waits = {row.subscription_id: row.send_at - NOON for row in world.rows()}
    assert waits == {
        world.browser.id: timedelta(minutes=10),
        patient.id: timedelta(hours=1),
    }


@pytest.mark.parametrize("status", [404, 410])
def test_a_browser_that_is_gone_is_forgotten(world, db, status):
    world.service.answers[world.browser.endpoint] = status
    world.tell()

    assert world.run().failed == 1

    assert db.scalars(select(PushSubscription)).all() == []
    assert world.ends() == [("failed", "browser_gone")]


def test_a_refusal_is_told_to_us_and_not_tried_again(world, caplog):
    world.service.answers[world.browser.endpoint] = 403
    world.tell()

    with caplog.at_level(logging.WARNING):
        world.run()
    world.now += timedelta(hours=1)
    world.run()

    assert len(world.service.requests) == 1
    assert world.ends() == [("failed", "refused")]
    assert "alerts.refused status=403" in caplog.text
    assert world.browser.endpoint not in caplog.text


def test_one_service_down_does_not_hold_up_another(world, db):
    down = [
        Browser(db, world.account_id, NOON - timedelta(days=1), "x.push.apple.com")
        for _ in range(6)
    ]
    for browser in down:
        world.service.answers[browser.endpoint] = httpx2.ConnectError("no")
    world.tell()

    result = world.run()

    assert (result.sent, result.waiting) == (1, 6)
    asked = [r for r in world.service.requests if r.url.host == "x.push.apple.com"]
    assert len(asked) == delivery_service.FAILURES_BEFORE_REST
    # Those left alone spent no try.
    assert sorted(row.tries for row in world.rows()) == [0, 0, 0, 1, 1, 1, 1]


def test_an_account_deleted_while_it_is_sent_stops_nobody_elses(world, db):
    other = create_account(db, "brand").id
    theirs = Browser(db, other, NOON - timedelta(days=1))
    world.tell("session_ended", at=NOON - timedelta(minutes=2))
    world.tell("session_ended", account_id=other)

    def delete_the_first():
        world.service.during = lambda: None
        db.execute(
            delete(Notification).where(Notification.account_id == world.account_id)
        )
        db.execute(
            delete(PushSubscription).where(
                PushSubscription.account_id == world.account_id
            )
        )
        db.commit()

    world.service.during = delete_the_first

    world.run()

    assert len(world.service.shown_to(theirs)) == 1


def test_a_browser_turned_off_while_it_waits_gets_nothing(world, db):
    world.now = NOON.replace(hour=23)
    world.tell()
    world.run()
    db.execute(delete(PushSubscription))
    db.commit()

    world.now += timedelta(hours=9)
    world.run()

    assert world.service.requests == []
    assert world.ends() == [("dropped", "turned_off")]


def test_a_browser_that_changed_hands_never_shows_the_last_persons(world, db):
    """The next person signs in there and turns alerts on: a live login of
    theirs, so only whose notice it is keeps it off their screen."""
    world.now = NOON.replace(hour=23)
    world.tell()
    world.run()
    row = db.get(PushSubscription, world.browser.id)
    next_person = create_account(db, "brand").id
    theirs = Browser(db, next_person, world.now)
    row.account_id = next_person
    row.session_id = db.get(PushSubscription, theirs.id).session_id
    db.commit()

    world.now += timedelta(hours=9)
    world.run()

    assert db.get(PushSubscription, world.browser.id) is not None
    assert world.service.requests == []
    assert world.ends() == [("dropped", "turned_off")]


@pytest.mark.parametrize("ended", ["suspended", "deleted"])
def test_an_account_that_ended_is_told_nothing(world, db, ended):
    world.now = NOON.replace(hour=23)
    world.tell()
    world.run()
    account = db.get(Account, world.account_id)
    if ended == "suspended":
        account.suspended_at, account.suspension_reason = world.now, "spam"
    else:
        account.deletion_requested_at = account.deleted_at = world.now
        account.deletion_takes_effect_at = world.now + timedelta(days=30)
        account.phone = None
    db.commit()

    world.now += timedelta(hours=9)
    world.run()

    assert world.service.requests == []
    assert world.ends() == [("dropped", "turned_off")]


def test_after_a_day_down_old_news_is_not_sent(world):
    world.now = NOON.replace(hour=23)
    world.tell()
    world.run()

    world.now += timedelta(hours=9 + 24, minutes=1)
    world.run()

    assert world.service.requests == []
    assert world.ends() == [("dropped", "too_late")]


def test_a_try_lost_to_a_crash_is_still_a_try(world, db):
    world.tell()
    # Not an Exception: the process itself is ending, so nothing tidies up.
    world.service.during = lambda: (_ for _ in ()).throw(KeyboardInterrupt())
    for _ in range(3):
        with pytest.raises(KeyboardInterrupt):
            world.run()

    world.run()

    assert len(world.service.requests) == 3
    assert world.ends() == [("failed", "tries_spent")]


def test_urgent_goes_first_when_time_is_short(world, db):
    """Even past an ordinary one that has waited longer."""
    world.tell("note_added", at=NOON - timedelta(minutes=5))
    delivery_service.plan(db, NOON - timedelta(minutes=5))
    world.tell("session_ended")
    ticks = iter([0.0, 0.0])
    budget = Deadline(1.0, clock=lambda: next(ticks, 5.0))

    world.run(budget=budget)

    told = world.service.shown_to(world.browser)
    assert [alert["urgent"] for alert in told] == [True]


# --- one person's trouble is not everyone's ----------------------------------------------


@pytest.mark.parametrize("raised", [UnicodeError("label"), ValueError("anything")])
def test_an_alert_that_breaks_stops_nobody_elses_and_ends(world, db, caplog, raised):
    """The review's: a made-up address that cannot be looked up raised in the
    middle of the run, first in line again every minute."""
    bad = create_account(db, "creator").id
    broken = Browser(db, bad, NOON - timedelta(days=1), "x.push.apple.com")
    world.service.answers[broken.endpoint] = raised
    world.tell("alert_test", account_id=bad, at=NOON - timedelta(minutes=2))
    world.tell("session_ended")

    result = world.run()

    assert (result.sent, result.waiting) == (1, 1)
    assert len(world.service.shown_to(world.browser)) == 1
    assert f"alerts.one_failed kind={type(raised).__name__}" in caplog.text
    assert str(raised) not in caplog.text
    for _ in range(2):
        world.now += timedelta(hours=2)
        world.run()
    assert ("failed", "tries_spent") in world.ends()
    assert result.failed == 0


def test_one_that_breaks_before_its_try_is_counted_ends_too(world, monkeypatch):
    world.tell("session_ended")
    monkeypatch.setattr(
        delivery_service,
        "message_for",
        lambda *_: (_ for _ in ()).throw(ValueError("before the call")),
    )

    world.run()

    [row] = world.rows()
    assert (row.state, row.tries) == ("waiting", 1)
    assert row.send_at > world.now
    for _ in range(2):
        world.now += timedelta(hours=2)
        world.run()
    assert world.ends() == [("failed", "tries_spent")]


def test_a_plan_that_fails_still_sends_what_is_planned(world, monkeypatch, caplog):
    world.tell("session_ended")
    delivery_service.plan(world.db, world.now)
    monkeypatch.setattr(
        delivery_service, "plan", lambda *_: (_ for _ in ()).throw(ValueError("x"))
    )

    assert world.run().sent == 1
    assert "alerts.plan_failed kind=ValueError" in caplog.text


def test_we_are_warned_even_when_alerts_break(world, monkeypatch):
    asked = []
    monkeypatch.setattr(
        delivery_service, "warn_if_failing", lambda *_: asked.append(1) or False
    )
    world.service.answers[world.browser.endpoint] = UnicodeError()
    world.tell("session_ended")

    world.run()

    assert asked == [1]


def test_many_alerts_for_a_service_that_is_down_hold_up_nobody(world, db, monkeypatch):
    monkeypatch.setattr(delivery_service, "SEND_AT_MOST", 5)
    for _ in range(20):
        other = create_account(db, "creator").id
        down = Browser(db, other, NOON - timedelta(days=1), "x.push.apple.com")
        world.service.answers[down.endpoint] = 503
        world.tell("session_ended", account_id=other, at=NOON - timedelta(minutes=5))
    world.tell("session_ended")

    world.run()

    assert len(world.service.shown_to(world.browser)) == 1


def test_a_service_that_hangs_rests_after_two_people_waited(world, db):
    """Other hosts of the same service, too: Microsoft and Apple use many."""
    hung = []
    for number in range(3):
        other = create_account(db, "creator").id
        host = f"h{number}.notify.windows.com"
        browser = Browser(db, other, NOON - timedelta(days=1), host)
        world.service.answers[browser.endpoint] = httpx2.ReadTimeout("slow")
        world.tell("session_ended", account_id=other, at=NOON - timedelta(minutes=5))
        hung.append(host)

    def slow():
        if world.service.requests[-1].url.host in hung:
            world.now += timedelta(seconds=10)

    world.service.during = slow
    world.tell("session_ended")

    world.run()

    asked = [r.url.host for r in world.service.requests]
    assert len([host for host in asked if host in hung]) == 2
    assert len(world.service.shown_to(world.browser)) == 1


def trouble_for(world, db, answer, *, people=1, browsers=1, host="fcm.googleapis.com"):
    """Others whose browsers answer that, each with an older urgent alert."""
    for _ in range(people):
        other = create_account(db, "creator").id
        for _ in range(browsers):
            theirs = Browser(db, other, NOON - timedelta(days=1), host)
            world.service.answers[theirs.endpoint] = answer
        world.tell("session_ended", account_id=other, at=NOON - timedelta(minutes=5))


@pytest.mark.parametrize("answer", [429, 503])
def test_one_persons_failures_never_rest_everyone_on_chrome(world, db, answer):
    """Every Chrome browser shares one address (the second review)."""
    trouble_for(world, db, answer, browsers=5)
    world.tell("session_ended")

    result = world.run()

    assert (result.sent, result.waiting) == (1, 5)
    # And that person's own are left alone after three.
    assert len(world.service.requests) == delivery_service.FAILURES_BEFORE_REST + 1


def test_being_told_too_many_is_about_one_browser(world, db):
    """However many people are told it, nobody else is made to wait."""
    trouble_for(world, db, 429, people=4)
    world.tell("session_ended")

    assert world.run().sent == 1


def test_a_service_failing_three_people_rests_for_all(world, db):
    trouble_for(world, db, 503, people=6)

    assert world.run().waiting == 6
    assert len(world.service.requests) == delivery_service.ACCOUNTS_BEFORE_ALL_FAIL


def test_scattered_failures_rest_nobody(world, db):
    """Three people in a row, never three among many who were answered."""
    for n in range(12):
        other = create_account(db, "creator").id
        theirs = Browser(db, other, NOON - timedelta(days=1))
        if n % 3 == 0:
            world.service.answers[theirs.endpoint] = 503
        world.tell("session_ended", account_id=other, at=NOON - timedelta(minutes=20 - n))

    result = world.run()

    assert (result.sent, result.waiting) == (8, 4)
    assert len(world.service.requests) == 12


def test_a_browser_that_answers_clears_its_owners_failures(world, db):
    """Three failures in a row, not three in all."""
    trouble = delivery_service._Trouble()
    later = web_push.Answer(web_push.Outcome.TRY_LATER, 429)
    taken = web_push.Answer(web_push.Outcome.ACCEPTED, 201)
    for answer in (later, later, taken, later, later):
        trouble.after(world.account_id, "fcm.googleapis.com", answer, timedelta())
        assert not trouble.rests(world.account_id, "fcm.googleapis.com")
    trouble.after(world.account_id, "fcm.googleapis.com", later, timedelta())
    assert trouble.rests(world.account_id, "fcm.googleapis.com")


def test_made_up_apple_addresses_never_hold_up_a_real_safari(world, db):
    """However many people register them, and however long they hang."""
    for n in range(2):
        other = create_account(db, "creator").id
        theirs = Browser(db, other, NOON - timedelta(days=1), f"{n}-x.push.apple.com")
        world.service.answers[theirs.endpoint] = httpx2.ReadTimeout("slow")
        world.tell("session_ended", account_id=other, at=NOON - timedelta(minutes=5))

    def slow():
        if world.service.requests[-1].url.host != "web.push.apple.com":
            world.now += timedelta(seconds=10)

    world.service.during = slow
    real = Browser(db, world.account_id, NOON - timedelta(days=1), "web.push.apple.com")
    world.tell("session_ended")

    world.run()

    assert len(world.service.shown_to(real)) == 1


def test_one_persons_hanging_address_rests_only_theirs(world, db):
    host = "1-courier.push.apple.com"
    trouble_for(world, db, httpx2.ReadTimeout("slow"), browsers=3, host=host)

    def slow():
        if world.service.requests[-1].url.host == host:
            world.now += timedelta(seconds=10)

    world.service.during = slow
    real = Browser(db, world.account_id, NOON - timedelta(days=1), "web.push.apple.com")
    world.tell("session_ended")

    world.run()

    assert len(world.service.shown_to(real)) == 1
    assert len([r for r in world.service.requests if r.url.host == host]) == 1


@pytest.mark.parametrize(
    ("where", "name", "told"),
    [
        (push_service, "forget_expired", "forget"),
        (delivery_service, "_drop_turned_off", "drop"),
        (delivery_service, "plan", "plan"),
    ],
)
def test_whichever_step_fails_the_rest_go_on(
    world, monkeypatch, caplog, where, name, told
):
    world.tell("session_ended")
    delivery_service.plan(world.db, world.now)
    monkeypatch.setattr(where, name, lambda *_: (_ for _ in ()).throw(ValueError("x")))

    assert world.run().sent == 1
    assert f"alerts.{told}_failed kind=ValueError" in caplog.text


def test_we_are_warned_though_sending_failed(world, monkeypatch):
    asked = []
    monkeypatch.setattr(
        delivery_service, "warn_if_failing", lambda *_: asked.append(1) or False
    )
    monkeypatch.setattr(
        delivery_service, "send_due", lambda *_, **__: (_ for _ in ()).throw(ValueError())
    )

    world.run()

    assert asked == [1]


def test_one_that_cannot_even_be_put_off_stops_nobody(world, db, monkeypatch):
    other = create_account(db, "creator").id
    broken = Browser(db, other, NOON - timedelta(days=1))
    world.service.answers[broken.endpoint] = ValueError()
    world.tell("session_ended", account_id=other, at=NOON - timedelta(minutes=5))
    world.tell("session_ended")
    monkeypatch.setattr(
        delivery_service, "_put_off", lambda *_: (_ for _ in ()).throw(ValueError())
    )

    assert world.run().sent == 1


def test_made_up_hosts_that_fail_at_once_never_rest_the_real_service(world, db):
    """Or three of them would stop everyone who uses Safari."""
    for number in range(5):
        other = create_account(db, "creator").id
        made_up = Browser(
            db, other, NOON - timedelta(days=1), f"no{number}.push.apple.com"
        )
        world.service.answers[made_up.endpoint] = httpx2.ConnectError("no such host")
        world.tell("session_ended", account_id=other, at=NOON - timedelta(minutes=5))
    real = Browser(db, world.account_id, NOON - timedelta(days=1), "web.push.apple.com")
    world.tell("session_ended")

    world.run()

    assert len(world.service.shown_to(real)) == 1


def test_an_alert_put_off_for_two_days_is_not_sent(world):
    world.prefer(digest="daily", digest_hour=11)
    notice = world.tell("note_added", at=NOON)
    world.run()
    [row] = world.rows()
    row.send_at = NOON + timedelta(hours=48)
    world.now = NOON + timedelta(hours=48, seconds=1)

    world.run()

    assert world.service.requests == []
    assert world.ends() == [("dropped", "too_late")]
    assert notice.read_at is None


def test_a_retry_waits_for_quiet_hours_to_end(world):
    world.prefer(quiet_from=time(22), quiet_until=time(8))
    world.now = NOON.replace(hour=21, minute=59)
    world.service.answers[world.browser.endpoint] = 503
    world.tell("note_added")
    world.run()
    world.service.answers = {}
    world.now = NOON.replace(hour=22, minute=30)

    assert world.run().waiting == 1
    [row] = world.rows()
    assert row.send_at == NOON.replace(hour=8) + timedelta(days=1)
    world.now = row.send_at
    assert world.run().sent == 1


def test_a_login_that_ran_out_shows_nothing_more(world, db):
    """A shop's computer nobody logged out of."""
    world.now = NOON + timedelta(days=28)  # it was made two days before NOON
    world.tell("session_ended")

    world.run()

    assert world.service.requests == []
    assert db.get(PushSubscription, world.browser.id, populate_existing=True) is None


def test_a_login_that_ran_out_is_never_sent_to_forgotten_or_not(world, monkeypatch):
    monkeypatch.setattr(push_service, "forget_expired", lambda *_: 0)
    world.now = NOON + timedelta(days=28)
    world.tell("session_ended")

    world.run()

    assert world.service.requests == []


@pytest.mark.parametrize(
    ("case", "told"),
    [
        ("kept", 1),
        ("asked by it", 0),
        ("logged in after it was asked", 0),
        ("run out before it was asked", 0),
    ],
)
@pytest.mark.parametrize("change", ["deletion", "phone"])
def test_a_login_kept_to_cancel_a_change_is_still_told(world, db, change, case, told):
    """D-176 keeps the owner's login alive past its 30 days while somebody's
    request waits, so its alerts go on; by the rule its renewal is judged by."""
    late = case == "run out before it was asked"
    asked_at = NOON + timedelta(days=28 if late else 25, hours=1)
    world.now = NOON + timedelta(days=29)
    by = world.browser.session if case == "asked by it" else uuid.uuid4()
    if case == "logged in after it was asked":
        db.execute(
            update(AuthSession)
            .where(AuthSession.family_id == world.browser.session)
            .values(created_at=asked_at + timedelta(hours=1))
        )
    account = db.get_one(Account, world.account_id)
    if change == "deletion":
        account.deletion_requested_at = asked_at
        account.deletion_requested_by_session = by
        account.deletion_takes_effect_at = asked_at + timedelta(days=30)
    else:
        db.add(
            AccountPhoneChange(
                role=account.role,
                proved_by="login",
                account_id=account.id,
                new_phone=unique_test_phone(),
                requested_at=asked_at,
                requested_by_session=by,
                without_current_number=True,
                takes_effect_at=asked_at + timedelta(days=7),
            )
        )
    db.flush()
    world.tell("session_ended")

    assert world.run().sent == told
    kept = push_service.browsers_of(db, world.account_id)
    assert len(kept) == told


def test_a_phone_change_the_number_made_void_keeps_no_login_told(world, db):
    asked_at = NOON + timedelta(days=25)
    world.now = NOON + timedelta(days=29)
    db.add(
        AccountPhoneChange(
            role=db.get_one(Account, world.account_id).role,
            proved_by="login",
            account_id=world.account_id,
            new_phone=unique_test_phone(),
            requested_at=asked_at,
            requested_by_session=uuid.uuid4(),
            without_current_number=True,
            takes_effect_at=asked_at + timedelta(days=7),
        )
    )
    # The current number signed in since, so it was not lost (D-110).
    login.issue_session(
        db,
        db.get_one(Account, world.account_id),
        uuid.uuid4(),
        asked_at + timedelta(hours=1),
    )
    db.flush()
    world.tell("session_ended")

    assert world.run().sent == 0


def test_a_last_try_that_breaks_never_blocks_the_rest(world, db, monkeypatch):
    """Cut off in its third call by a crash, with a newer one beside it."""
    campaign = build_campaign(db)
    db.add(campaign)
    db.flush()
    for _ in range(2):
        world.tell("payment_not_received", campaign_id=campaign.id)
    delivery_service.plan(db, world.now)
    spent = world.rows()[0]
    spent.tries = delivery_service.MAX_TRIES
    db.commit()
    monkeypatch.setattr(
        delivery_service, "message_for", lambda *_: (_ for _ in ()).throw(ValueError())
    )

    for _ in range(3):
        world.run()
        world.now += timedelta(hours=2)

    assert world.ends() == [("failed", "tries_spent")] * 2


def test_the_log_says_how_many_are_left_and_how_late(world, caplog):
    """What says one sender is no longer enough (ARCHITECTURE_SCALE.md, S11)."""
    caplog.set_level(logging.INFO)
    for _ in range(4):
        world.tell("session_ended")
    delivery_service.plan(world.db, world.now)
    world.now += timedelta(minutes=3)
    ticks = iter([0.0, 0.0])

    world.run(budget=Deadline(1.0, clock=lambda: next(ticks, 5.0)))

    assert "left=3 late_s=180" in caplog.text


@pytest.mark.parametrize(("digest_hour", "sent"), [(21, 0), (23, 1)])
def test_a_late_digest_rings_only_at_an_hour_they_chose(world, digest_hour, sent):
    """Put off into the night it waits for morning; one asked for at night
    was asked for."""
    world.prefer(
        digest="daily", digest_hour=digest_hour, quiet_from=time(22), quiet_until=time(8)
    )
    world.tell("note_added")
    world.run()
    [row] = world.rows()
    row.send_at = NOON.replace(hour=23)
    world.now = NOON.replace(hour=23)

    assert world.run().sent == sent


def test_an_ordinary_update_never_replaces_an_urgent_one(world, db):
    """The service keeps only the newest of a topic for a phone that is off."""
    campaign = build_campaign(db)
    db.add(campaign)
    db.flush()
    world.tell("payment_not_received", campaign_id=campaign.id)
    world.tell("note_added", campaign_id=campaign.id)

    world.run()

    topics = {r.headers["Topic"] for r in world.service.requests}
    assert len(world.service.requests) == len(topics) == 2
    assert [a["urgent"] for a in world.service.shown_to(world.browser)] == [True, False]


def test_urgent_ones_are_planned_before_a_crowd(world, db, monkeypatch):
    monkeypatch.setattr(delivery_service, "PLAN_AT_MOST", 1)
    world.tell("campaign_alert", at=NOON - timedelta(minutes=5))
    world.tell("session_ended")

    world.run()

    [alert] = world.service.shown_to(world.browser)
    assert alert["urgent"] is True


# --- telling us --------------------------------------------------------------------------


def planned(world, state, reason, count, account_id=None):
    for _ in range(count):
        notice = world.tell(account_id=account_id)
        world.db.add(
            NotificationDelivery(
                notification_id=notice.id,
                channel="push",
                subscription_id=world.browser.id,
                state=state,
                reason=reason,
                urgent=False,
                collapse_key="digest",
                send_at=world.now,
                sent_at=world.now if state == "sent" else None,
                created_at=world.now,
                updated_at=world.now,
            )
        )
    world.db.commit()


@pytest.mark.parametrize(
    ("sent", "failed", "gone", "warned"),
    [
        (8, 2, 0, True),
        (9, 1, 0, False),
        (0, 9, 0, False),
        (0, 10, 0, True),
        (8, 1, 30, False),
    ],
)
def test_we_are_warned_when_alerts_stop_arriving(
    world, caplog, sent, failed, gone, warned
):
    planned(world, "sent", None, sent)
    planned(world, "failed", "refused", failed)
    planned(world, "failed", "browser_gone", gone)

    assert delivery_service.warn_if_failing(world.db, world.now) is warned
    assert ("alerts.failing" in caplog.text) is warned

    # An hour later it is over.
    later = world.now + timedelta(hours=1)
    assert delivery_service.warn_if_failing(world.db, later) is False


def test_the_warning_says_how_many_people_it_is_about(world, db, caplog):
    """One person's ten made-up browsers must not read as an outage."""
    planned(world, "failed", "refused", 10)
    planned(world, "sent", None, 1, create_account(db, "creator").id)
    assert delivery_service.warn_if_failing(db, world.now) is True
    assert "failed=10 people=1" in caplog.text

    planned(world, "failed", "refused", 1, create_account(db, "creator").id)
    assert delivery_service.warn_if_failing(db, world.now) is True
    assert "failed=11 people=2" in caplog.text


def test_planning_costs_the_same_however_many(world, db):
    world.tell()
    with count_queries() as one:
        delivery_service.plan(db, world.now)
    for _ in range(5):
        other = create_account(db, "creator").id
        Browser(db, other, NOON - timedelta(days=1))
        world.tell(account_id=other)
    with count_queries() as five:
        assert delivery_service.plan(db, world.now) == 5

    assert len(one) == len(five)
