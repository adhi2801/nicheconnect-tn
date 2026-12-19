"""Properties of the signed address (D-231): one person, one spelling, and
never a private address, for every address, not a handful of examples.

The examples live in `test_client_ip_signed.py`; these generate addresses.
"""

import ipaddress

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.core import client_ip as client_ip_module
from app.core.client_ip import _NOT_A_PERSON, client_ip
from tests.core.test_client_ip_signed import (
    KEY,
    NOW,
    OLD_KEY,
    WEBSITE,
    make_request,
    signed,
)


@pytest.fixture(autouse=True)
def keys_and_clock(monkeypatch):
    """The same keys and clock as the example tests."""
    from pydantic import SecretStr

    from app.core.config import settings

    monkeypatch.setattr(
        settings, "client_ip_keys", SecretStr(f"{KEY.decode()},{OLD_KEY.decode()}")
    )
    monkeypatch.setattr(settings, "trusted_proxies", "")
    client_ip_module._parse_networks.cache_clear()
    monkeypatch.setattr(client_ip_module, "_now", lambda: NOW)
    monkeypatch.setattr(client_ip_module, "_last_alarm", {})
    yield
    client_ip_module._parse_networks.cache_clear()


def _not_a_person(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return any(
        address in network
        for network in _NOT_A_PERSON
        if address.version == network.version
    )


public_v4 = st.ip_addresses(v=4).filter(lambda a: not _not_a_person(a))
public_v6 = st.ip_addresses(v=6).filter(
    lambda a: a.ipv4_mapped is None and not _not_a_person(a)
)
# Written out here, not read from the code, so a range dropped from
# `_NOT_A_PERSON` fails this test instead of quietly leaving it too.
NEVER_A_PERSON = tuple(
    ipaddress.ip_network(network)
    for network in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "0.0.0.0/8",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
    )
)
blocked = st.sampled_from(NEVER_A_PERSON).flatmap(
    lambda network: st.integers(
        int(network.network_address), int(network.broadcast_address)
    ).map(
        lambda n: (
            ipaddress.IPv4Address(n) if network.version == 4 else ipaddress.IPv6Address(n)
        )
    )
)


@given(public_v4)
def test_an_ipv4_address_counts_as_itself_however_it_is_written(address):
    """Signed as `a.b.c.d` or as `::ffff:a.b.c.d`, it is one person."""
    plain = str(address)

    assert client_ip(make_request(signed(plain))) == plain
    assert client_ip(make_request(signed(f"::ffff:{plain}"))) == plain


@given(public_v6)
def test_every_ipv6_spelling_counts_as_its_short_form(address):
    """The full, exploded spelling and the short one are one person."""
    short = str(address)

    assert client_ip(make_request(signed(address.exploded))) == short
    assert client_ip(make_request(signed(short.upper()))) == short


@given(blocked)
def test_no_private_loopback_link_local_or_shared_address_is_ever_accepted(address):
    """Even with a good signature: these are never a person on the internet."""
    assert client_ip(make_request(signed(str(address)))) == WEBSITE
