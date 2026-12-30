"""Can we reach you, and a test to be sure (E1, D-254)."""
# ruff: noqa: F401, F811 - the phone tests' own fixtures, used by name

import uuid
from datetime import timedelta

import httpx2
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.core import web_push
from app.core.clock import IST
from app.core.config import settings
from app.modules.auth.models.push_subscription import PushSubscription
from app.modules.notifications import delivery_service
from app.modules.notifications.delivery_models import NotificationDelivery
from app.modules.notifications.models import Notification
from tests.modules.auth.test_device_api import Person, client, clock, person, sender
from tests.query_counts import count_queries
from tests.step_up import download_export
from tests.web_push_browser import CONTACT, PUSH_KEY, a_subscription

REACH, TEST = "/api/v1/me/alerts/reach", "/api/v1/me/alerts/test"


@pytest.fixture(autouse=True)
def switched_on(monkeypatch):
    monkeypatch.setattr(settings, "web_push_private_key", SecretStr(PUSH_KEY))
    monkeypatch.setattr(settings, "web_push_contact", CONTACT)


def turn_on(client, who) -> str:
    response = client.put(
        "/api/v1/me/alert-browsers", json=a_subscription(), headers=who.headers
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def reach(client, who) -> dict:
    response = client.get(REACH, headers=who.headers)
    assert response.status_code == 200, response.text
    return response.json()


def send(db, clock, answer: int) -> list[httpx2.Request]:
    asked: list[httpx2.Request] = []

    def service(request):
        asked.append(request)
        return httpx2.Response(answer)

    http = httpx2.Client(transport=httpx2.MockTransport(service))
    signer = web_push.signer(PUSH_KEY, CONTACT)
    delivery_service.run(db, http, signer, lambda: clock.now)
    return asked


def daily_digest(client, clock, person) -> None:
    """Quiet now, and everything not urgent kept for the evening."""
    local = clock.now.astimezone(IST)
    quiet = {
        "quiet_from": f"{local - timedelta(hours=1):%H:%M}",
        "quiet_until": f"{local + timedelta(hours=1):%H:%M}",
        "digest": "daily",
        "digest_hour": 19,
        "muted_types": [],
    }
    saved = client.put(
        "/api/v1/me/notification-preferences", json=quiet, headers=person.headers
    )
    assert saved.status_code == 200, saved.text


def test_nobody_is_reached_until_a_browser_is_on(client, person):
    assert reach(client, person) == {"reachable": False, "browsers": []}

    browser_id = turn_on(client, person)

    found = reach(client, person)
    assert found["reachable"] is True
    [browser] = found["browsers"]
    assert browser["id"] == browser_id
    assert (browser["last_result"], browser["last_result_at"]) == (None, None)


def test_a_test_goes_out_as_a_real_alert_and_its_result_is_shown(
    client, db, clock, person
):
    turn_on(client, person)
    daily_digest(client, clock, person)

    response = client.post(TEST, headers=person.headers)

    assert (response.status_code, response.json()) == (202, {"browsers": 1})
    mine = [r for r in send(db, clock, 201) if r.headers["Urgency"] == "high"]
    assert mine
    found = reach(client, person)
    assert found["reachable"] is True
    assert found["browsers"][0]["last_result"] == "sent"
    listed = client.get("/api/v1/notifications", headers=person.headers).json()
    assert listed["items"][0]["notification_type"] == "alert_test"


def test_the_export_says_what_became_of_each_alert(client, db, clock, person):
    turn_on(client, person)
    client.post(TEST, headers=person.headers)
    send(db, clock, 403)

    found = download_export(client, person.headers).json()["data"]["alerts_sent"]

    [alert] = found
    assert (alert["channel"], alert["state"], alert["reason"]) == (
        "push",
        "failed",
        "refused",
    )
    [notice] = found and [
        n
        for n in download_export(client, person.headers).json()["data"]["notifications"]
        if n["id"] == alert["notification_id"]
    ]
    assert notice["notification_type"] == "alert_test"


def test_when_the_last_alert_failed_we_say_so_until_one_works(client, db, clock, person):
    turn_on(client, person)
    client.post(TEST, headers=person.headers)
    send(db, clock, 403)

    found = reach(client, person)
    assert found["reachable"] is False
    assert found["browsers"][0]["last_result"] == "failed"

    clock.now += timedelta(minutes=2)
    client.post(TEST, headers=person.headers)
    send(db, clock, 201)
    assert reach(client, person)["reachable"] is True


def test_an_alert_waiting_its_moment_never_hides_a_failure(client, db, clock, person):
    turn_on(client, person)
    client.post(TEST, headers=person.headers)
    send(db, clock, 403)
    daily_digest(client, clock, person)
    clock.now += timedelta(minutes=1)
    held = Notification(
        account_id=person.account_id,
        notification_type="note_added",
        created_at=clock.now,
    )
    db.add(held)
    db.commit()
    send(db, clock, 201)

    row = db.scalars(
        select(NotificationDelivery).where(
            NotificationDelivery.notification_id == held.id
        )
    ).one()
    assert (row.state, row.tries) == ("waiting", 0)
    found = reach(client, person)
    assert found["reachable"] is False
    assert found["browsers"][0]["last_result"] == "failed"


def test_a_new_failure_never_hides_the_last_one(client, db, clock, person):
    """Everything is failing: the next alert's first try does not make it well."""
    turn_on(client, person)
    client.post(TEST, headers=person.headers)
    send(db, clock, 403)
    clock.now += timedelta(minutes=1)
    client.post(TEST, headers=person.headers)
    send(db, clock, 503)

    assert reach(client, person)["reachable"] is False


@pytest.mark.parametrize("answer", [201, 403])
def test_a_browsers_last_owner_tells_the_next_one_nothing(
    client, db, clock, sender, person, answer
):
    body = a_subscription()
    client.put("/api/v1/me/alert-browsers", json=body, headers=person.headers)
    client.post(TEST, headers=person.headers)
    send(db, clock, answer)
    next_person = Person(client, sender)
    client.put("/api/v1/me/alert-browsers", json=body, headers=next_person.headers)

    [browser] = reach(client, next_person)["browsers"]

    assert browser["last_result"] is None


def test_a_test_asked_for_again_with_the_same_key_is_one_test(client, db, person):
    turn_on(client, person)
    headers = {**person.headers, "Idempotency-Key": uuid.uuid4().hex}

    answers = [client.post(TEST, headers=headers).status_code for _ in range(2)]

    assert answers == [202, 202]
    tests = select(Notification).where(
        Notification.account_id == person.account_id,
        Notification.notification_type == "alert_test",
    )
    assert len(db.scalars(tests).all()) == 1


def test_one_working_browser_is_enough(client, db, clock, person):
    turn_on(client, person)
    client.post(TEST, headers=person.headers)
    send(db, clock, 403)
    clock.now += timedelta(minutes=1)
    turn_on(client, person)

    assert reach(client, person)["reachable"] is True


def test_while_it_is_being_tried_again_it_is_waiting(client, db, clock, person):
    turn_on(client, person)
    client.post(TEST, headers=person.headers)
    send(db, clock, 503)

    assert reach(client, person)["browsers"][0]["last_result"] == "waiting"


def test_a_test_is_refused_with_nothing_to_send_to(client, db, person, monkeypatch):
    refused = client.post(TEST, headers=person.headers)
    assert (refused.status_code, refused.json()["code"]) == (409, "no_alerts_to_test")

    turn_on(client, person)
    monkeypatch.setattr(settings, "web_push_private_key", None)
    refused = client.post(TEST, headers=person.headers)
    assert refused.json()["code"] == "browser_alerts_unavailable"
    assert reach(client, person)["reachable"] is False
    tests = select(Notification).where(
        Notification.account_id == person.account_id,
        Notification.notification_type == "alert_test",
    )
    assert db.scalars(tests).all() == []


def test_nobody_sees_or_tests_another_persons(client, db, sender, person):
    turn_on(client, person)
    stranger = Person(client, sender)

    assert reach(client, stranger) == {"reachable": False, "browsers": []}
    assert client.post(TEST, headers=stranger.headers).status_code == 409


@pytest.mark.parametrize(("method", "path"), [("GET", REACH), ("POST", TEST)])
def test_both_need_a_login(client, method, path):
    assert client.request(method, path).status_code == 401


def test_tests_are_rate_limited(client, person):
    turn_on(client, person)
    for _ in range(3):
        assert client.post(TEST, headers=person.headers).status_code == 202

    assert client.post(TEST, headers=person.headers).status_code == 429


def test_the_answer_costs_the_same_however_many_browsers(client, person):
    turn_on(client, person)
    with count_queries() as one:
        reach(client, person)
    for _ in range(4):
        turn_on(client, person)
    with count_queries() as five:
        assert len(reach(client, person)["browsers"]) == 5

    assert len(one) == len(five)
