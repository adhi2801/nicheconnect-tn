"""Browser alerts: the Web Push protocol, and nothing about whom or why (D-254).

Three published standards, on the `cryptography` package we already hold keys
with, so no other package and no other HTTP client joins (D-186):

- **RFC 8291** encrypts the message for one browser. The push service that
  carries it (Google's, Apple's, Mozilla's, Microsoft's) sees only bytes.
- **RFC 8292** (VAPID) signs each request with our own key, so an address
  taken from our database is of no use to anyone without it.
- **RFC 8030** is the request itself, and what each answer means.

**The browser gives us a web address that our server then calls.** Taken as
it comes, it could point our server at our own network, so only the push
services browsers really use are ever called (`safe_endpoint`), over HTTPS, on
its own port, and no redirect is followed.

Pure but for `send`: tested against the RFC's own worked example.
"""

import base64
import binascii
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from urllib.parse import urlsplit

import httpx2
import jwt
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.core.deadline import Deadline
from app.core.outside_http import exchange

# Chrome (Google's network page) and Firefox (Mozilla's autopush pages).
_HOSTS = frozenset({"fcm.googleapis.com", "updates.push.services.mozilla.com"})
# Safari (Apple's web push page) and Edge (Microsoft's WNS overview: only ever
# this domain, whatever stands before it).
_HOST_SUFFIXES = (".push.apple.com", ".notify.windows.com")
# The one every Safari is given today; Apple asks senders to allow the rest.
_SAFARI_HOST = "web.push.apple.com"
# Real names only before them: an empty or overlong part passes for one of
# theirs, and then cannot even be looked up.
_HOST_LABELS = re.compile(r"([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]+")
_MAX_HOST_LENGTH = 253
MAX_ENDPOINT_LENGTH = 2048

PUBLIC_KEY_BYTES = 65  # an uncompressed P-256 point
AUTH_SECRET_BYTES = 16
_SALT_BYTES = 16
_RECORD_SIZE = 4096
# Every push service must take a body of 4096 bytes (RFC 8030 section 7.2):
# the 86-byte header, the padding mark and the 16-byte tag come out of it.
MAX_MESSAGE_BYTES = _RECORD_SIZE - 86 - 1 - 16
# RFC 8292 section 2 allows at most 24 hours.
_SIGNATURE_LIFETIME = timedelta(hours=12)


class BadSubscription(ValueError):
    """What the browser sent is not a subscription we may call."""


class Outcome(StrEnum):
    """What the push service said (RFC 8030)."""

    # It took the message. Not proof that a phone showed it (section 5).
    ACCEPTED = "accepted"
    # The browser is no longer subscribed: never call this address again.
    GONE = "gone"
    # Busy, or broken for now: worth another try.
    TRY_LATER = "try_later"
    # It will not take this message however often it is sent.
    REFUSED = "refused"


@dataclass(frozen=True)
class Answer:
    outcome: Outcome
    status: int
    # Seconds the service asked us to wait, when it said so.
    retry_after: int | None = None


@dataclass(frozen=True)
class Subscription:
    """One browser's address, and the two keys only it can read with.

    The address is a secret: whoever holds it and our key can alert this
    person. Never logged, and left out of `repr` so no error report holds it.
    """

    endpoint: str
    public_key: bytes
    auth_secret: bytes

    def __repr__(self) -> str:
        return "Subscription(...)"


def encode(data: bytes) -> str:
    """Base64url with no padding, as every one of these standards writes bytes."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def decode(text: str) -> bytes:
    """Raises BadSubscription for anything that is not base64url."""
    try:
        return base64.b64decode(
            text + "=" * (-len(text) % 4), altchars=b"-_", validate=True
        )
    except (binascii.Error, ValueError) as error:
        raise BadSubscription("not base64url") from error


def safe_endpoint(url: str) -> str:
    """The address if it is a known push service's, or BadSubscription."""
    if len(url) > MAX_ENDPOINT_LENGTH or not url.isascii() or not url.isprintable():
        raise BadSubscription("address too long or malformed")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as error:
        raise BadSubscription("malformed address") from error
    host = parts.hostname or ""
    if (
        parts.scheme != "https"
        or parts.netloc.lower() != host  # no user, password or port
        or port is not None
        or parts.fragment
        or "\\" in url
        or " " in url
        or not (host in _HOSTS or host.endswith(_HOST_SUFFIXES))
        or len(host) > _MAX_HOST_LENGTH
        or not _HOST_LABELS.fullmatch(host)
    ):
        raise BadSubscription("not a known push service")
    return url


def service_of(host: str) -> str:
    """Which push service a host belongs to: Apple and Microsoft use many.

    Safari's own host stands apart, so that addresses somebody made up under
    Apple's domain never count against it.
    """
    if host == _SAFARI_HOST:
        return host
    return next((s for s in _HOST_SUFFIXES if host.endswith(s)), host)


def subscription(endpoint: str, p256dh: str, auth: str) -> Subscription:
    """Check what a browser sent. Raises BadSubscription."""
    public_key, auth_secret = decode(p256dh), decode(auth)
    if len(auth_secret) != AUTH_SECRET_BYTES:
        raise BadSubscription("wrong length of secret")
    _public_key(public_key)
    return Subscription(safe_endpoint(endpoint), public_key, auth_secret)


def _public_key(point: bytes) -> ec.EllipticCurvePublicKey:
    if len(point) != PUBLIC_KEY_BYTES:
        raise BadSubscription("wrong length of key")
    try:
        # Refuses a point that is not on the curve.
        return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
    except ValueError as error:
        raise BadSubscription("not a key on the curve") from error


def _point(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def _derive(secret: bytes, salt: bytes, info: bytes, length: int) -> bytes:
    return HKDF(hashes.SHA256(), length=length, salt=salt, info=info).derive(secret)


def encrypt(message: bytes, to: Subscription) -> bytes:
    """The request body for one browser, under keys made for this message alone."""
    return _encrypt(
        message, to, ec.generate_private_key(ec.SECP256R1()), os.urandom(_SALT_BYTES)
    )


def _encrypt(
    message: bytes, to: Subscription, ours: ec.EllipticCurvePrivateKey, salt: bytes
) -> bytes:
    """RFC 8291 section 3.4. The key and the salt are given only by its test:
    either one used twice would let two messages be read."""
    if len(message) > MAX_MESSAGE_BYTES:
        raise ValueError(f"a push holds at most {MAX_MESSAGE_BYTES} bytes")
    our_point = _point(ours)
    shared = ours.exchange(ec.ECDH(), _public_key(to.public_key))
    keying = _derive(
        shared, to.auth_secret, b"WebPush: info\x00" + to.public_key + our_point, 32
    )
    key = _derive(keying, salt, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _derive(keying, salt, b"Content-Encoding: nonce\x00", 12)
    header = (
        salt + _RECORD_SIZE.to_bytes(4, "big") + len(our_point).to_bytes(1) + our_point
    )
    # 0x02 marks the last record, and there is only ever one.
    return header + AESGCM(key).encrypt(nonce, message + b"\x02", None)


@dataclass(frozen=True)
class Signer:
    """Our key for push services, and how one of them can reach us."""

    key: ec.EllipticCurvePrivateKey
    contact: str

    def __repr__(self) -> str:
        return "Signer(...)"

    @property
    def public_key(self) -> str:
        """What a browser is given, so only we can send to it."""
        return encode(_point(self.key))

    def authorization(self, endpoint: str, now: datetime) -> str:
        """RFC 8292: signed for this one push service, for half a day."""
        parts = urlsplit(endpoint)
        token = jwt.encode(
            {
                "aud": f"{parts.scheme}://{parts.netloc}",
                "exp": int((now + _SIGNATURE_LIFETIME).timestamp()),
                "sub": self.contact,
            },
            self.key,
            algorithm="ES256",
        )
        return f"vapid t={token}, k={self.public_key}"


def signer(private_key: str, contact: str) -> Signer:
    """From the setting: 32 bytes, base64url. Raises ValueError."""
    raw = decode(private_key)
    if len(raw) != 32:
        raise ValueError("the push key is 32 bytes, base64url")
    return Signer(ec.derive_private_key(int.from_bytes(raw), ec.SECP256R1()), contact)


def send(
    client: httpx2.Client,
    to: Subscription,
    message: bytes,
    signed_by: Signer,
    deadline: Deadline,
    now: datetime,
    *,
    keep_for: timedelta,
    urgent: bool,
    topic: str,
) -> Answer:
    """One try. Raises the client's transport errors; the caller decides on more.

    `keep_for`: how long the service holds it for a phone that is off.
    `topic`: at most 32 base64url characters; a newer message with the same
    one replaces an undelivered older one (RFC 8030 section 5.4). The service
    reads it, so it must say nothing.
    """
    # Checked again: a row written any other way is never called either.
    endpoint = safe_endpoint(to.endpoint)
    response = exchange(
        client,
        "POST",
        endpoint,
        deadline,
        content=encrypt(message, to),
        headers={
            "Authorization": signed_by.authorization(endpoint, now),
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(int(keep_for.total_seconds())),
            "Urgency": "high" if urgent else "normal",
            "Topic": topic,
        },
        follow_redirects=False,
    )
    return read_answer(response.status_code, response.headers.get("Retry-After"))


def read_answer(status: int, retry_after: str | None = None) -> Answer:
    # Seconds only: the date form (RFC 9110) is rare, and our own wait serves.
    asked = retry_after or ""
    wait = int(asked) if asked.isdecimal() else None
    if 200 <= status < 300:
        return Answer(Outcome.ACCEPTED, status)
    if status in (404, 410):
        return Answer(Outcome.GONE, status)
    if status in (408, 429) or status >= 500:
        return Answer(Outcome.TRY_LATER, status, wait)
    return Answer(Outcome.REFUSED, status)
