"""Turning alerts on and off in a browser (E1, D-254)."""
# ruff: noqa: F401, F811 - the phone tests' own fixtures, used by name

import uuid
from datetime import timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.core import web_push
from app.core.config import settings
from app.modules.auth import erasure
from app.modules.auth.models.account import Account
from app.modules.auth.models.push_subscription import (
    MAX_SUBSCRIPTIONS_PER_ACCOUNT,
    PushSubscription,
)
from tests.modules.auth.test_device_api import (
    Person,
    another_session,
    client,
    clock,
    person,
    sender,
)
from tests.modules.auth.test_refresh_api import LOGOUT_URL
from tests.query_counts import count_queries
from tests.step_up import download_export, log_out_everywhere
from tests.web_push_browser import CONTACT, PUSH_KEY, a_subscription

URL = "/api/v1/me/alert-browsers"


@pytest.fixture(autouse=True)
def switched_on(monkeypatch):
    monkeypatch.setattr(settings, "web_push_private_key", SecretStr(PUSH_KEY))
    monkeypatch.setattr(settings, "web_push_contact", CONTACT)


def turn_on(client, headers: dict, body: dict | None = None):
    return client.put(URL, json=body or a_subscription(), headers=headers)


def endpoints_of(db, account_id) -> set[str]:
    return set(
        db.scalars(
            select(PushSubscription.endpoint).where(
                PushSubscription.account_id == account_id
            )
        )
    )


# --- turning on ----------------------------------------------------------------------


def test_a_browser_is_turned_on_and_its_address_never_returned(client, db, person):
    body = a_subscription()

    response = turn_on(client, person.headers, body)

    assert response.status_code == 200, response.text
    assert set(response.json()) == {"id", "browser", "last_seen_at", "created_at"}
    listed = client.get(URL, headers=person.headers)
    [browser] = listed.json()["browsers"]
    assert browser == response.json()
    for answer in (response.text, listed.text):
        assert body["endpoint"] not in answer
        assert body["keys"]["auth"] not in answer
        assert body["keys"]["p256dh"] not in answer
    assert endpoints_of(db, person.account_id) == {body["endpoint"]}


def test_turning_on_again_refreshes_the_same_browser(client, db, clock, person):
    body = a_subscription()
    first = turn_on(client, person.headers, body).json()
    clock.now += timedelta(minutes=5)
    renewed = {**a_subscription(), "endpoint": body["endpoint"]}

    again = turn_on(client, person.headers, renewed).json()

    assert again["id"] == first["id"]
    assert again["last_seen_at"] > first["last_seen_at"]
    [row] = db.scalars(
        select(PushSubscription).where(PushSubscription.account_id == person.account_id)
    )
    assert row.public_key == web_push.decode(renewed["keys"]["p256dh"])
    assert row.auth_secret == web_push.decode(renewed["keys"]["auth"])


def test_a_shared_computer_stops_showing_the_last_persons_alerts(
    client, db, sender, person
):
    body = a_subscription()
    turn_on(client, person.headers, body)
    next_person = Person(client, sender)

    assert turn_on(client, next_person.headers, body).status_code == 200

    assert endpoints_of(db, person.account_id) == set()
    assert endpoints_of(db, next_person.account_id) == {body["endpoint"]}


def test_a_browser_that_changes_hands_starts_afresh(client, db, clock, sender, person):
    """Alerts begin when this person turned it on, not when the last one did."""
    body = a_subscription()
    turn_on(client, person.headers, body)
    first = clock.now
    clock.now += timedelta(minutes=5)
    assert turn_on(client, person.headers, body).status_code == 200
    made = select(PushSubscription.created_at).where(
        PushSubscription.endpoint == body["endpoint"]
    )
    assert db.scalar(made) == first  # the same person's: only refreshed
    next_person = Person(client, sender)

    turn_on(client, next_person.headers, body)

    assert db.scalar(made) == clock.now


def test_each_account_keeps_its_most_recently_seen_browsers(
    client, db, clock, sender, person
):
    other = Person(client, sender)
    theirs = a_subscription()
    turn_on(client, other.headers, theirs)
    bodies = [a_subscription() for _ in range(MAX_SUBSCRIPTIONS_PER_ACCOUNT + 2)]
    for body in bodies:
        clock.now += timedelta(minutes=1)
        assert turn_on(client, person.headers, body).status_code == 200

    assert endpoints_of(db, person.account_id) == {b["endpoint"] for b in bodies[2:]}
    assert endpoints_of(db, other.account_id) == {theirs["endpoint"]}


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://169.254.169.254/latest/meta-data/",
        "https://localhost:5432/",
        "http://fcm.googleapis.com/fcm/send/a",
        "https://fcm.googleapis.com.evil.example/a",
    ],
)
def test_an_address_that_is_no_push_service_is_never_kept(client, db, person, endpoint):
    response = turn_on(client, person.headers, a_subscription(endpoint=endpoint))

    assert response.status_code == 409
    assert response.json()["code"] == "browser_not_supported"
    assert endpoint not in response.text
    assert endpoints_of(db, person.account_id) == set()


@pytest.mark.parametrize(
    "change",
    [
        {"browser": "opera"},
        {"endpoint": ""},
        {"endpoint": "https://fcm.googleapis.com/" + "a" * 2048},
        {"keys": {"p256dh": "x" * 87}},
        {"keys": {"p256dh": "x" * 87, "auth": "has spaces in it!"}},
        {"extra": 1},
    ],
)
def test_a_malformed_subscription_is_refused(client, person, change):
    assert turn_on(client, person.headers, a_subscription(**change)).status_code == 422


def test_keys_no_browser_made_are_refused(client, person):
    keys = {"p256dh": "A" * 87, "auth": "A" * 22}

    response = turn_on(client, person.headers, a_subscription(keys=keys))

    assert response.json()["code"] == "browser_not_supported"


def test_it_is_rate_limited(client, person):
    body = a_subscription()
    for _ in range(20):
        assert turn_on(client, person.headers, body).status_code == 200

    assert turn_on(client, person.headers, body).status_code == 429


@pytest.mark.parametrize(
    ("method", "path"), [("GET", ""), ("PUT", ""), ("DELETE", f"/{uuid.uuid4()}")]
)
def test_every_route_needs_a_login(client, method, path):
    body = a_subscription() if method == "PUT" else None
    assert client.request(method, URL + path, json=body).status_code == 401


def test_the_list_costs_the_same_however_many_browsers(client, person):
    turn_on(client, person.headers)
    with count_queries() as one:
        client.get(URL, headers=person.headers)
    for _ in range(4):
        turn_on(client, person.headers)
    with count_queries() as five:
        assert len(client.get(URL, headers=person.headers).json()["browsers"]) == 5

    assert len(one) == len(five)


# --- while it is switched off ----------------------------------------------------------


def test_while_off_nothing_is_turned_on_but_anything_can_be_turned_off(
    client, db, person, monkeypatch
):
    on = turn_on(client, person.headers).json()
    assert client.get(URL, headers=person.headers).json()["public_key"]
    assert client.get("/api/v1/features").json()["browser_alerts"]["on"] is True
    monkeypatch.setattr(settings, "web_push_private_key", None)

    refused = turn_on(client, person.headers)
    assert (refused.status_code, refused.json()["code"]) == (
        409,
        client.get("/api/v1/features").json()["browser_alerts"]["off_code"],
    )
    assert client.get("/api/v1/features").json()["browser_alerts"]["on"] is False
    assert client.get(URL, headers=person.headers).json()["public_key"] is None
    assert client.delete(f"{URL}/{on['id']}", headers=person.headers).status_code == 204
    assert endpoints_of(db, person.account_id) == set()


# --- turning off ---------------------------------------------------------------------


def test_only_its_owner_turns_a_browser_off(client, db, sender, person):
    body = a_subscription()
    browser_id = turn_on(client, person.headers, body).json()["id"]
    stranger = Person(client, sender)

    refused = client.delete(f"{URL}/{browser_id}", headers=stranger.headers)

    assert (refused.status_code, refused.json()["code"]) == (404, "browser_not_found")
    assert endpoints_of(db, person.account_id) == {body["endpoint"]}
    gone = client.delete(f"{URL}/{browser_id}", headers=person.headers)
    assert gone.status_code == 204
    assert endpoints_of(db, person.account_id) == set()


def test_logging_out_stops_that_browser_and_no_other(client, db, clock, person):
    here, elsewhere = a_subscription(), a_subscription()
    turn_on(client, person.headers, here)
    turn_on(client, another_session(db, clock, person), elsewhere)

    client.post(LOGOUT_URL, json={"refresh_token": person.refresh})

    assert endpoints_of(db, person.account_id) == {elsewhere["endpoint"]}


def test_logging_out_everywhere_stops_every_browser(client, db, clock, sender, person):
    other = Person(client, sender)
    theirs = a_subscription()
    turn_on(client, other.headers, theirs)
    turn_on(client, person.headers)
    turn_on(client, another_session(db, clock, person))

    response = log_out_everywhere(client, person.headers)

    assert response.status_code < 300, response.text
    assert endpoints_of(db, person.account_id) == set()
    assert endpoints_of(db, other.account_id) == {theirs["endpoint"]}


# --- the person's own data -------------------------------------------------------------


def test_the_export_names_the_browser_and_never_its_address(client, db, sender, person):
    body = a_subscription(browser="firefox")
    turn_on(client, person.headers, body)

    response = download_export(client, person.headers)

    assert response.status_code == 200, response.text
    text = response.text
    assert "alert_browsers" in text
    assert "firefox" in text
    assert body["endpoint"] not in text
    assert body["keys"]["auth"] not in text


def test_erasing_the_account_erases_its_browsers(client, db, person):
    turn_on(client, person.headers)

    erasure.erase_for_account(db, db.get_one(Account, person.account_id))

    assert endpoints_of(db, person.account_id) == set()
