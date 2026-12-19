"""Work out who is really calling, for rate limiting.

Behind a load balancer every request arrives from the proxy, so limits keyed
on the socket address would put all users in one bucket: one attacker could
lock everyone out. X-Forwarded-For fixes that, but anyone can send it, so it
is trusted only when the connection itself comes from a proxy we configured
(TRUSTED_PROXIES). Empty by default: trust nothing.

**The website's server is a caller of its own** (D-231, the outsider review's
CO5). Sign-in, renewing a session and logging out reach us from the website's
server, not the browser, so the socket and every proxy hop name that server,
and the browser's own X-Forwarded-For is whatever the browser wrote. The
website's server therefore works out the person's address from its own edge
and sends it signed: `X-Colyv-Client-IP` with `X-Colyv-Client-Signature:
t=<unix seconds>,s=<hex HMAC-SHA256>` over the address, the time, the method
and the path, with a key only the two servers hold (`CLIENT_IP_KEYS`). A valid
signature under 30 s old names the caller; anything else is ignored, and the
address is worked out as above, so a forged or stale header is never worse
than no header. A bad signature alarms the founders, once an hour per
process: it means a forgery, or keys out of step after a rotation.
"""

import hashlib
import hmac
import ipaddress
import logging
import re
import threading
import time
from functools import lru_cache

from starlette.requests import Request

from app.core.config import settings

logger = logging.getLogger(__name__)

FORWARDED_FOR = "x-forwarded-for"
SIGNED_ADDRESS = "x-colyv-client-ip"
SIGNATURE = "x-colyv-client-signature"
UNKNOWN = "unknown"
# Long enough for two servers' clocks to differ by a few seconds and a slow
# hop; short enough that a header seen in a log is useless soon after.
SIGNATURE_MAX_AGE_SECONDS = 30
ALARM_EVERY_SECONDS = 3600
_TIMESTAMP = re.compile(r"[0-9]{1,12}")
_DIGEST = re.compile(r"[0-9a-f]{64}")

# The clocks, read here so tests can move them (testing.md section 5). The
# wall clock, because the signature's time is written by another server.
_now = time.time
_monotonic = time.monotonic
# When each reason last alarmed. Per reason, so malformed headers anyone can
# send ("malformed", "not_an_address") never use up the hour of the reasons
# that say more ("mismatch", "stale", "not_a_person"). A stranger can still
# forge "mismatch" or "stale"; only "not_a_person", checked after a good
# signature, is certain to be our own fault (D-231 point 1). Under a lock, as
# requests run on several threads.
_last_alarm: dict[str, float] = {}
_alarm_lock = threading.Lock()


@lru_cache(maxsize=8)
def _parse_networks(
    raw: str,
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    """Read the setting into networks, ignoring anything unparseable."""
    networks = []
    for entry in raw.split(","):
        entry = entry.strip()
        if not entry:
            continue
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            continue
    return tuple(networks)


def trusted_networks() -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    return _parse_networks(settings.trusted_proxies)


def _is_trusted(address: str) -> bool:
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(parsed in network for network in trusted_networks())


def signing_message(timestamp: int, address: str, method: str, path: str) -> bytes:
    """What the website's server signs. Versioned, so a change of shape can
    never be read as the old one."""
    return (
        f"colyv-client-ip-v1\n{timestamp}\n{address}\n{method.upper()}\n{path}".encode()
    )


def sign(key: bytes, timestamp: int, address: str, method: str, path: str) -> str:
    """The signature header's value. The website's server does the same in
    `frontend/apps/web/src/lib/server/client-address.ts`."""
    digest = hmac.new(
        key, signing_message(timestamp, address, method, path), hashlib.sha256
    ).hexdigest()
    return f"t={timestamp},s={digest}"


# Addresses that are never a person on the internet: private, loopback and
# link-local. The website's server refuses to sign them too, so one here
# means a fault on that side (an edge that does not append, D-231).
_NOT_A_PERSON = tuple(
    ipaddress.ip_network(network)
    for network in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "100.64.0.0/10",  # shared space, which an AWS VPC may use
        "127.0.0.0/8",
        "169.254.0.0/16",
        "0.0.0.0/8",
        "::1/128",
        "::/128",
        "fc00::/7",
        "fe80::/10",
    )
)


def _usable(
    address: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """One person, one spelling: an IPv4 address written as IPv6
    (`::ffff:a.b.c.d`) is the IPv4 address, so it shares that limit; a zone
    (`%eth0`) names a network card, not a person, and is dropped."""
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return address.ipv4_mapped
        return ipaddress.IPv6Address(int(address))
    return address


def _alarm(reason: str) -> None:
    """At error level once an hour per reason and process, so error tracking
    tells the founders without a flood; at warning level otherwise."""
    now = _monotonic()
    with _alarm_lock:
        last = _last_alarm.get(reason)
        loud = last is None or now - last >= ALARM_EVERY_SECONDS
        if loud:
            _last_alarm[reason] = now
    if loud:
        logger.error("client_ip.bad_signature reason=%s", reason)
    else:
        logger.warning("client_ip.bad_signature reason=%s", reason)


def _why_refused(request: Request, address: str, keys: tuple[bytes, ...]) -> str | None:
    """None when the signed address may be used, otherwise why not."""
    try:
        parsed = _usable(ipaddress.ip_address(address))
    except ValueError:
        return "not_an_address"
    fields = dict(
        part.strip().split("=", 1)
        for part in request.headers.get(SIGNATURE, "").split(",")
        if "=" in part
    )
    raw_time, given = fields.get("t", ""), fields.get("s", "")
    # Checked by pattern first: `compare_digest` raises on anything but
    # ASCII, and `int` refuses digits `isdigit` accepts, such as "²".
    if not _TIMESTAMP.fullmatch(raw_time) or not _DIGEST.fullmatch(given):
        return "malformed"
    timestamp = int(raw_time)
    if abs(_now() - timestamp) > SIGNATURE_MAX_AGE_SECONDS:
        return "stale"
    message = signing_message(timestamp, address, request.method, request.url.path)
    if not any(
        hmac.compare_digest(hmac.new(key, message, hashlib.sha256).hexdigest(), given)
        for key in keys
    ):
        return "mismatch"
    # Only after a good signature: then it was our website that signed a
    # private address, a fault on our own side, never a stranger's junk.
    if any(
        parsed in network
        for network in _NOT_A_PERSON
        if parsed.version == network.version
    ):
        return "not_a_person"
    return None


def _signed_address(request: Request) -> str | None:
    """The address the website's server signed, if it is valid."""
    address = request.headers.get(SIGNED_ADDRESS)
    if address is None:
        return None
    keys = settings.client_ip_key_list()
    if not keys:
        return None  # local development: nothing is signed
    reason = _why_refused(request, address.strip(), keys)
    if reason is not None:
        _alarm(reason)
        return None
    return str(_usable(ipaddress.ip_address(address.strip())))


def client_ip(request: Request) -> str:
    """The caller's address: the one the website's server signed, else the
    socket address, or the client behind a trusted proxy.

    X-Forwarded-For is read right to left, skipping our own proxies, so a
    forged value prepended by the caller is never used.
    """
    signed = _signed_address(request)
    if signed is not None:
        return signed

    socket_address = request.client.host if request.client else UNKNOWN
    if not _is_trusted(socket_address):
        return socket_address

    forwarded = request.headers.get(FORWARDED_FOR, "")
    for candidate in reversed(
        [part.strip() for part in forwarded.split(",") if part.strip()]
    ):
        if not _is_trusted(candidate):
            try:
                ipaddress.ip_address(candidate)
            except ValueError:
                break  # malformed entry: stop and fall back
            return candidate
    # Every hop is one of ours, or the header is missing or malformed.
    return socket_address
