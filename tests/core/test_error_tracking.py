"""Error tracking: crashes reach Sentry once, personal data never does (D-074).

Nothing here talks to Sentry. A transport that keeps each event in a list
stands in for the network, so the tests read exactly what would have left
the process.
"""

import json
import logging
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
import sentry_sdk
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport
from sqlalchemy.exc import DBAPIError

from app.core.config import Settings
from app.core.error_tracking import init_error_tracking, redact
from app.core.errors import register_error_handlers
from app.core.unexpected_error import UnexpectedErrorMiddleware
from app.modules.auth import known_device
from app.modules.auth.models.push_subscription import PushSubscription
from tests.core.test_config import load
from tests.factories import FIXED_NOW, create_account

DSN = "https://0123456789abcdef0123456789abcdef@o1.ingest.de.sentry.io/42"
PHONE = "+919876543210"
TOKEN = "eyJhbGciOiJIUzI1NiJ9.secret-access-token"
REQUEST_ID_LIKE = "0b1f8a3c-5d2e-4f6a-9b7c-123456789012"


class Collect(Transport):
    """Keeps every envelope instead of sending it."""

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        super().__init__(options)
        self.envelopes: list[Envelope] = []

    def capture_envelope(self, envelope: Envelope) -> None:
        self.envelopes.append(envelope)

    @property
    def events(self) -> list[dict[str, Any]]:
        found = (envelope.get_event() for envelope in self.envelopes)
        return [event for event in found if event is not None]


def stop_tracking() -> None:
    """Back to no client at all, and the scopes emptied, as before any test began.

    `sentry_sdk.init(dsn=None)` is not that: it binds a client with no
    transport that still counts as active, so every later log line in the
    process became a breadcrumb on the isolation scope, and once more than
    100 had been dropped a later check-in carried `breadcrumbs` and `_meta`
    (found by the whole suite run serially, 5 December 2026). Each fixture
    that starts Sentry calls this before it starts and after it ends.
    """
    client = sentry_sdk.get_client()
    sentry_sdk.get_global_scope().set_client(None)
    for scope in (sentry_sdk.get_isolation_scope(), sentry_sdk.get_current_scope()):
        scope.clear()
    client.close()


@pytest.fixture
def sent() -> Iterator[Collect]:
    stop_tracking()
    transport = Collect()
    assert init_error_tracking(
        load(sentry_dsn=DSN, app_release="abc1234", environment="staging"),
        transport=transport,
    )
    try:
        yield transport
    finally:
        # Back to no client, so no other test reports or remembers anything.
        stop_tracking()


def make_app() -> FastAPI:
    app = FastAPI()
    register_error_handlers(app)
    app.add_middleware(UnexpectedErrorMiddleware)

    @app.post("/crash")
    async def crash(request: Request) -> None:
        phone = PHONE  # a local variable the trace must not carry
        raise RuntimeError(f"duplicate key: Key (phone)=({phone}) already exists")

    @app.get("/log-error")
    def log_error() -> dict[str, str]:
        logging.getLogger("app.test").error("otp.send_failed for %s", PHONE)
        return {"status": "ok"}

    @app.get("/missing")
    def missing() -> None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404)

    @app.get("/unavailable")
    def unavailable() -> None:
        from fastapi import HTTPException

        raise HTTPException(status_code=503)

    return app


def text_of(event: dict[str, Any]) -> str:
    return json.dumps(event, default=str)


# --- on and off ---------------------------------------------------------------------------


def test_off_without_a_dsn():
    assert init_error_tracking(load()) is False


def test_once_stopped_nothing_is_kept_for_the_tests_after():
    """A test's Sentry must not outlive it: no active client, no breadcrumbs."""
    stop_tracking()
    assert init_error_tracking(
        load(sentry_dsn=DSN, app_release="abc1234", environment="staging"),
        transport=Collect(),
    )
    logging.getLogger("app.test").warning("while tracking")

    stop_tracking()
    for line in range(150):
        logging.getLogger("app.test").warning("after the stop %d", line)

    assert not sentry_sdk.get_client().is_active()
    for scope in (sentry_sdk.get_isolation_scope(), sentry_sdk.get_current_scope()):
        # Scope keeps its breadcrumbs privately; nothing public reads them.
        assert (list(scope._breadcrumbs), scope._n_breadcrumbs_truncated) == ([], 0)


def test_an_empty_dsn_means_off():
    assert load(sentry_dsn="", app_release="").sentry_dsn is None


@pytest.mark.parametrize(
    "dsn",
    [
        "http://0123456789abcdef0123456789abcdef@o1.ingest.sentry.io/42",  # not https
        "https://o1.ingest.sentry.io/42",  # no key
        "https://0123456789abcdef0123456789abcdef@o1.ingest.sentry.io/",  # no project
        "not a dsn",
    ],
)
def test_a_malformed_dsn_stops_the_app(dsn):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{**load().model_dump(mode="json"), "sentry_dsn": dsn})


# --- a crash -------------------------------------------------------------------------------


def test_a_crash_is_reported_once_with_its_release_and_environment(sent):
    response = TestClient(make_app(), raise_server_exceptions=False).post("/crash")

    assert response.status_code == 500
    assert len(sent.events) == 1
    event = sent.events[0]
    assert event["exception"]["values"][-1]["type"] == "RuntimeError"
    assert event["release"] == "abc1234"
    assert event["environment"] == "staging"


def test_a_crash_report_carries_no_personal_data(sent):
    TestClient(make_app(), raise_server_exceptions=False).post(
        f"/crash?phone={PHONE}",
        json={"phone": PHONE, "upi_id": "priya@okaxis"},
        headers={"Authorization": f"Bearer {TOKEN}", "Cookie": f"session={TOKEN}"},
    )

    text = text_of(sent.events[0])
    assert PHONE not in text and "9876543210" not in text
    assert TOKEN not in text
    assert "priya@okaxis" not in text
    request = sent.events[0]["request"]
    assert "data" not in request
    assert "query_string" not in request
    assert "cookies" not in request
    assert "user" not in sent.events[0]


def test_a_direct_offer_link_token_never_reaches_a_report(sent):
    """The link's token is the whole credential for an offer (D-189); Sentry's
    own list matches whole header names, so `Offer-Token` must be on ours."""
    link_token = "ab12" * 16
    TestClient(make_app(), raise_server_exceptions=False).post(
        "/crash", headers={"Offer-Token": link_token}
    )

    assert link_token not in text_of(sent.events[0])


def test_a_step_up_code_never_reaches_a_report(sent):
    """The extra confirmation's code proves the person just signed in again;
    Sentry's own list matches whole header names, so `Step-Up-Code` must be
    on ours."""
    step_up_code = "481926"
    TestClient(make_app(), raise_server_exceptions=False).post(
        "/crash", headers={"Step-Up-Code": step_up_code}
    )

    assert step_up_code not in text_of(sent.events[0])


def test_a_known_device_pass_never_reaches_a_report(sent):
    """A phone's pass past the budget on codes (D-227); Sentry's own list
    matches whole header names, so `Known-Device` must be on ours. A real
    pass is digits and hex, which the text scrubber partly masks anyway, so
    the header's own value is what is checked."""
    device_pass = known_device.pass_for("+919876543210", FIXED_NOW)
    TestClient(make_app(), raise_server_exceptions=False).post(
        "/crash", headers={"Known-Device": device_pass}
    )

    assert sent.events[0]["request"]["headers"]["known-device"] == "[Filtered]"
    assert device_pass.partition(".")[2] not in text_of(sent.events[0])


SIGNED_HEADERS = {
    # The website's signed address and signature (D-231): a person's IP
    # address and a signature good for 30 seconds. Sentry's own list drops
    # X-Forwarded-For and X-Real-IP, never these.
    "X-Colyv-Client-IP": "203.0.113.7",
    "X-Colyv-Client-Signature": "t=1765612800;v1=" + "ab" * 32,
}


@pytest.mark.parametrize(
    ("method", "path"),
    [("post", "/crash"), ("get", "/log-error")],
    ids=["crash", "error line"],
)
def test_the_signed_address_and_its_signature_never_reach_a_report(sent, method, path):
    """A crash, and an error line such as the bad-signature alarm, carry the
    request's headers; both of D-231's must arrive filtered."""
    client = TestClient(make_app(), raise_server_exceptions=False)
    getattr(client, method)(path, headers=SIGNED_HEADERS)

    headers = sent.events[0]["request"]["headers"]
    assert headers["x-colyv-client-ip"] == "[Filtered]"
    assert headers["x-colyv-client-signature"] == "[Filtered]"
    assert "203.0.113.7" not in text_of(sent.events[0])
    assert "ab" * 32 not in text_of(sent.events[0])


def test_a_crash_report_still_says_what_went_wrong(sent):
    TestClient(make_app(), raise_server_exceptions=False).post("/crash")

    value = sent.events[0]["exception"]["values"][-1]["value"]
    assert value == "duplicate key: Key (phone)=([phone]) already exists"


def test_the_stack_trace_carries_no_local_variables(sent):
    TestClient(make_app(), raise_server_exceptions=False).post("/crash")

    frames = sent.events[0]["exception"]["values"][-1]["stacktrace"]["frames"]
    assert frames
    assert all("vars" not in frame for frame in frames)


# --- error lines and ordinary refusals ----------------------------------------------------------


def test_an_error_log_line_is_reported_scrubbed(sent):
    TestClient(make_app()).get("/log-error")

    assert len(sent.events) == 1
    assert sent.events[0]["logentry"]["formatted"] == "otp.send_failed for [phone]"
    assert PHONE not in text_of(sent.events[0])


def test_an_ordinary_refusal_is_not_an_error(sent):
    assert TestClient(make_app()).get("/missing").status_code == 404

    assert sent.events == []


def test_a_deliberate_503_is_not_an_error(sent):
    assert TestClient(make_app()).get("/unavailable").status_code == 503

    assert sent.events == []


# --- the redaction net ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("+919876543210", "[phone]"),
        ("call 98765 43210 now", "call [phone] now"),
        ("91-9876543210", "[phone]"),
        # Each reached Sentry unredacted until 12 October 2026: the pattern knew only
        # 5+5 and unbroken digits, the gap property tests found in item 60.
        ("call 987 654 3210 now", "call [phone] now"),
        ("call 9876 543 210 now", "call [phone] now"),
        ("call 98-76-54-32-10 now", "call [phone] now"),
        ("call 98765.43210 now", "call [phone] now"),
        ("call 09876543210 now", "call [phone] now"),
        ("mail priya@example.in", "mail [email]"),
        ("pay priya@okaxis", "pay [email]"),
        ("account 001234567890123", "account [number]"),
        ("postgresql://app:hunter2@db.internal/app", "postgresql://app:[email]/app"),
    ],
)
def test_personal_data_is_replaced(text, expected):
    assert redact(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        REQUEST_ID_LIKE,
        "request.unhandled_error request_id=" + REQUEST_ID_LIKE,
        "deal DM-1234 at 2026-10-04T10:15:30.123456Z",
        "₹8000 for 3 reels",
        "budget 6000 - 9000, shoot on 2026-10-12",
        "took 9.5 s for 7 rows",
        "a1b2c3d4e5f60718293a4b5c6d7e8f90",  # an event ID
    ],
)
def test_ids_dates_and_amounts_are_kept(text):
    assert redact(text) == text


def test_redaction_reaches_nested_values():
    event = {"extra": {"rows": [{"phone": PHONE}, ("keep", "98765 43210")]}, "level": 40}

    assert redact(event) == {
        "extra": {"rows": [{"phone": "[phone]"}, ["keep", "[phone]"]]},
        "level": 40,
    }


def test_a_row_the_database_refused_is_never_reported(db):
    """Neither the values we sent nor the row Postgres quotes back."""
    secret = "https://fcm.googleapis.com/fcm/send/the-secret"
    row = PushSubscription(
        account_id=create_account(db, "creator").id,
        browser="x)\nsecond2",
        endpoint=secret,
        public_key=b"k" * 65,
        auth_secret=b"s" * 16,
        session_id=uuid.uuid4(),
        last_seen_at=FIXED_NOW,
    )
    db.add(row)
    with pytest.raises(DBAPIError) as refused:
        db.flush()

    told = redact(str(refused.value))

    assert secret in str(refused.value)  # what Postgres itself wrote
    assert "the-secret" not in told and "second2" not in told
    assert "[SQL: INSERT INTO push_subscription" in told


def test_a_refused_row_that_looks_like_a_statement_is_hidden_whole():
    told = redact(
        "new row breaks a rule\nDETAIL:  Failing row contains (note\n[SQL: typed, "
        "the-secret).\n[SQL: INSERT INTO t]"
    )

    assert told == "new row breaks a rule\nDETAIL: [hidden]\n[SQL: INSERT INTO t]"
