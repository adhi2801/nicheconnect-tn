"""The person's address, signed by the website's server (D-231, the outsider
review's CO5).

Every refusal is checked to fall back to the address worked out without the
signed header, never to the address it claims; every part the signature
covers is changed on purpose; and the shared test vector pins the website's
signer (`frontend/apps/web/src/lib/client-address.test.ts`) to this one.
"""

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from starlette.requests import Request

from app.core import client_ip as client_ip_module
from app.core.client_ip import SIGNATURE_MAX_AGE_SECONDS, client_ip, sign
from app.core.config import settings
from app.core.rate_limit import per_account
from tests.core.test_config import load

KEY = b"a" * 40
OLD_KEY = b"b" * 40
NOW = 1_765_600_000
PATH = "/api/v1/auth/otp/verify"
WEBSITE = "10.0.1.20"  # the website server's own address, as the socket shows it
PERSON = "203.0.113.9"

# The shared test vector: the website's signer must produce exactly this.
VECTOR = "t=1765600000,s=22eea61db75823904114008c52b61e93c7d1b67c121f2808a600840f6110af43"


def make_request(
    headers: dict[str, str],
    *,
    method: str = "POST",
    path: str = PATH,
    socket_address: str = WEBSITE,
) -> Request:
    scope: dict[str, Any] = {
        "type": "http",
        "method": method,
        "path": path,
        "headers": [
            (k.lower().encode(), v.encode("latin-1")) for k, v in headers.items()
        ],
        "client": (socket_address, 50000),
        "state": {},
    }
    return Request(scope)


def signed(
    address: str = PERSON,
    *,
    key: bytes = KEY,
    at: int = NOW,
    method: str = "POST",
    path: str = PATH,
) -> dict[str, str]:
    return {
        "X-Colyv-Client-IP": address,
        "X-Colyv-Client-Signature": sign(key, at, address, method, path),
    }


@pytest.fixture(autouse=True)
def keys_and_clock(monkeypatch):
    """The keys `KEY,OLD_KEY` (signing with the first), the wall clock at
    NOW, the alarm reset, and no trusted proxy."""
    from pydantic import SecretStr

    monkeypatch.setattr(
        settings, "client_ip_keys", SecretStr(f"{KEY.decode()},{OLD_KEY.decode()}")
    )
    monkeypatch.setattr(settings, "trusted_proxies", "")
    client_ip_module._parse_networks.cache_clear()
    monkeypatch.setattr(client_ip_module, "_now", lambda: NOW)
    monkeypatch.setattr(client_ip_module, "_last_alarm", {})
    yield
    client_ip_module._parse_networks.cache_clear()


# --- accepted ----------------------------------------------------------------


def test_the_shared_test_vector():
    assert sign(KEY, NOW, PERSON, "POST", PATH) == VECTOR


def test_a_valid_signature_names_the_person_not_the_website():
    assert client_ip(make_request(signed())) == PERSON


def test_the_signed_address_wins_over_a_trusted_proxy_s_header(monkeypatch):
    """Through our own load balancer, X-Forwarded-For would name the website."""
    monkeypatch.setattr(settings, "trusted_proxies", "10.0.0.0/16")
    client_ip_module._parse_networks.cache_clear()
    headers = {**signed(), "X-Forwarded-For": f"198.51.100.1, {WEBSITE}"}

    assert client_ip(make_request(headers, socket_address="10.0.0.5")) == PERSON


def test_the_old_key_is_still_accepted_during_a_rotation():
    assert client_ip(make_request(signed(key=OLD_KEY))) == PERSON


@pytest.mark.parametrize(
    "skew", [-SIGNATURE_MAX_AGE_SECONDS, 0, SIGNATURE_MAX_AGE_SECONDS]
)
def test_a_signature_up_to_thirty_seconds_either_way_is_accepted(skew):
    assert client_ip(make_request(signed(at=NOW + skew))) == PERSON


def test_an_ipv6_address_is_returned_in_its_short_form():
    assert (
        client_ip(make_request(signed("2001:0db8:0000:0000:0000:0000:0000:0001")))
        == "2001:db8::1"
    )


def test_the_limiter_counts_the_signed_person_on_a_signed_out_route():
    assert per_account(make_request(signed())) == PERSON


# --- refused, falling back to the website's own address ------------------------


@pytest.mark.parametrize(
    ("name", "headers"),
    [
        ("a key we do not hold", signed(key=b"c" * 40)),
        ("older than 30 s", signed(at=NOW - SIGNATURE_MAX_AGE_SECONDS - 1)),
        ("more than 30 s ahead", signed(at=NOW + SIGNATURE_MAX_AGE_SECONDS + 1)),
        (
            "another address than signed",
            {**signed(), "X-Colyv-Client-IP": "198.51.100.7"},
        ),
        ("no signature", {"X-Colyv-Client-IP": PERSON}),
        ("not an address", signed("not-an-ip")),
        (
            "an upper-case digest",
            {
                **signed(),
                "X-Colyv-Client-Signature": VECTOR.upper()
                .replace("T=", "t=")
                .replace(",S=", ",s="),
            },
        ),
        ("a short digest", {**signed(), "X-Colyv-Client-Signature": VECTOR[:-2]}),
        (
            "a time in other digits",
            {
                **signed(),
                "X-Colyv-Client-Signature": VECTOR.replace("t=1765600000", "t=²"),
            },
        ),
        (
            "a digest that is not ASCII",
            {**signed(), "X-Colyv-Client-Signature": "t=1765600000,s=" + "é" * 64},
        ),
    ],
)
def test_anything_but_a_valid_signature_is_ignored(name, headers):
    assert client_ip(make_request(headers)) == WEBSITE, name


@pytest.mark.parametrize(
    ("name", "method", "path"),
    [
        ("sent as another method", "GET", PATH),
        ("sent to another path", "POST", "/api/v1/auth/refresh"),
    ],
)
def test_a_signature_is_good_only_for_the_method_and_path_it_was_made_for(
    name, method, path
):
    """Signed for POST to the code check, sent elsewhere. Signing for the
    other route and sending here could not fail: a server that ignored the
    method or path would still compare against this route's."""
    assert client_ip(make_request(signed(), method=method, path=path)) == WEBSITE, name


def test_another_path_signed_for_itself_is_accepted():
    refresh = "/api/v1/auth/refresh"
    request = make_request(signed(path=refresh), path=refresh)

    assert client_ip(request) == PERSON


def test_without_keys_the_header_is_ignored_and_nobody_is_alarmed(monkeypatch, caplog):
    """Local development signs nothing."""
    monkeypatch.setattr(settings, "client_ip_keys", None)
    caplog.set_level("WARNING", logger="app.core.client_ip")

    assert client_ip(make_request(signed())) == WEBSITE
    assert caplog.text == ""


def test_a_request_without_the_header_is_not_alarming(caplog):
    """The phone apps call the API directly and send none."""
    caplog.set_level("WARNING", logger="app.core.client_ip")

    assert client_ip(make_request({}, socket_address="198.51.100.4")) == "198.51.100.4"
    assert caplog.text == ""


@given(
    address=st.text(max_size=60),
    signature=st.text(max_size=120),
)
def test_no_header_ever_raises_or_names_an_unsigned_address(address, signature):
    """Whatever a caller writes, the answer is the website's own address."""
    latin = {
        "X-Colyv-Client-IP": address.encode("latin-1", "replace").decode("latin-1"),
        "X-Colyv-Client-Signature": signature.encode("latin-1", "replace").decode(
            "latin-1"
        ),
    }
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(client_ip_module, "_alarm", lambda reason: None)
        assert client_ip(make_request(latin)) == WEBSITE


# --- the alarm ---------------------------------------------------------------


def test_a_bad_signature_alarms_once_an_hour_and_never_logs_the_signature(
    monkeypatch, caplog
):
    clock = iter([0.0, 10.0, 3600.0])
    monkeypatch.setattr(client_ip_module, "_monotonic", lambda: next(clock))
    caplog.set_level("WARNING", logger="app.core.client_ip")
    forged = signed(key=b"c" * 40)

    for _ in range(3):
        client_ip(make_request(forged))

    levels = [record.levelname for record in caplog.records]
    assert levels == ["ERROR", "WARNING", "ERROR"]
    assert all("reason=mismatch" in record.getMessage() for record in caplog.records)
    assert forged["X-Colyv-Client-Signature"].split("s=")[1] not in caplog.text
    assert "c" * 40 not in caplog.text


def test_a_malformed_header_never_silences_a_mismatch(monkeypatch, caplog):
    """A malformed header in the same hour still leaves a mismatch its own
    error. A stranger can forge a mismatch too (D-231 point 1); this proves
    only that the malformed kind never hides one."""
    monkeypatch.setattr(client_ip_module, "_monotonic", lambda: 0.0)
    caplog.set_level("WARNING", logger="app.core.client_ip")
    junk = {"X-Colyv-Client-IP": PERSON, "X-Colyv-Client-Signature": "junk"}

    client_ip(make_request(junk))
    client_ip(make_request(junk))
    client_ip(make_request(signed(key=b"c" * 40)))

    assert [(r.levelname, r.getMessage().rsplit("=", 1)[1]) for r in caplog.records] == [
        ("ERROR", "malformed"),
        ("WARNING", "malformed"),
        ("ERROR", "mismatch"),
    ]


# --- the setting -------------------------------------------------------------


def test_the_keys_are_required_outside_local_and_test():
    with pytest.raises(ValidationError, match="CLIENT_IP_KEYS must be set"):
        load(environment="production", client_ip_keys=None)


def test_local_runs_without_keys():
    assert load(client_ip_keys=None).client_ip_key_list() == ()


def test_a_short_key_is_refused():
    with pytest.raises(ValidationError, match="at least 32"):
        load(client_ip_keys="a" * 40 + ",short")


def test_the_placeholder_is_refused():
    with pytest.raises(ValidationError, match="placeholder"):
        load(client_ip_keys="change-me-generate-a-client-ip-key-0000")


def test_a_key_shared_with_another_key_is_refused():
    with pytest.raises(ValidationError, match="differ from every other key"):
        load(secret_key="d" * 40, client_ip_keys="d" * 40)


def test_a_key_shared_with_the_platform_token_key_is_refused():
    with pytest.raises(ValidationError, match="differ from every other key"):
        load(platform_token_key="e" * 40, client_ip_keys=f"{'f' * 40},{'e' * 40}")


def test_the_same_key_listed_twice_is_refused():
    with pytest.raises(ValidationError, match="same key twice"):
        load(client_ip_keys=f"{'g' * 40}, {'g' * 40}")


def test_the_list_is_read_in_order_with_spaces_and_empty_entries_dropped():
    settings_ = load(client_ip_keys=f" {'e' * 40} , ,{'f' * 40}")

    assert settings_.client_ip_key_list() == (b"e" * 40, b"f" * 40)


# --- one person, one spelling; never a private address (review findings 6 and 12) ---


@pytest.mark.parametrize(
    ("written", "counted"),
    [
        ("::ffff:203.0.113.9", "203.0.113.9"),
        ("2001:db8::1%eth0", "2001:db8::1"),
    ],
    ids=["IPv4 written as IPv6", "a zone"],
)
def test_one_address_is_counted_in_one_spelling(written, counted):
    assert client_ip(make_request(signed(written))) == counted


@pytest.mark.parametrize(
    "address",
    [
        "10.1.2.3",
        "172.16.0.9",
        "192.168.1.1",
        "100.64.0.1",
        "127.0.0.1",
        "169.254.1.1",
        "::1",
        "fd00::1",
        "fe80::1%eth0",
        "::ffff:10.1.2.3",
    ],
)
def test_a_signed_private_address_is_refused_as_not_a_person(address, caplog):
    """Signed with our key: the website signed a private address, our fault."""
    caplog.set_level("WARNING", logger="app.core.client_ip")

    assert client_ip(make_request(signed(address))) == WEBSITE
    assert "reason=not_a_person" in caplog.text


def test_an_unsigned_private_address_is_a_bad_signature_not_our_fault(caplog):
    """A stranger's junk naming a private address must not alarm as a fault
    on our own side: the signature is judged first."""
    caplog.set_level("WARNING", logger="app.core.client_ip")
    headers = {**signed("10.1.2.3", key=b"c" * 40)}

    assert client_ip(make_request(headers)) == WEBSITE
    assert "reason=mismatch" in caplog.text
    assert "not_a_person" not in caplog.text
