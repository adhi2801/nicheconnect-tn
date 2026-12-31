"""A pass that says this account signed in on this phone or browser before (AU1).

A sign-in after a long gap is treated as possibly a new holder of the number
(`returning.py`), unless the app shows this pass: then the same app, holding
the same account's pass, is signing in again.

- **Bound to one account.** An HMAC-SHA256 of the account's id and the moment
  the pass ends, keyed by `OTP_HASH_KEY` under a label of its own. The number
  pass (`known_device.py`) is bound to a number, which changes hands, so it
  never counts here, and neither pass can be read as the other.
- **Issued only to a trusted session**, by the caller: at a trusted sign-in,
  and when a return is confirmed. An untrusted session that got one could
  carry its way past the next check.
- **Nothing stored**, and good for 90 days from its last issue.
- **Never logged or reported**: it is as good as a remembered device.
"""

import hashlib
import hmac
import uuid
from datetime import UTC, datetime, timedelta

from app.core.config import settings

ACCOUNT_PASS_TTL = timedelta(days=90)

_LABEL = b"account-device\x00"
_MAC_LENGTH = 64
_HEX = frozenset("0123456789abcdef")
# Up to 20 digits of seconds, a dot, 64 hex digits. Anything longer is no
# pass, refused before any work is done.
_MAX_LENGTH = 20 + 1 + _MAC_LENGTH


def _mac(account_id: uuid.UUID, ends: int) -> str:
    key = settings.otp_hash_key.get_secret_value().encode()
    message = _LABEL + account_id.bytes + b"\x00" + str(ends).encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def pass_for(account_id: uuid.UUID, now: datetime) -> str:
    """A new pass for the account, good for `ACCOUNT_PASS_TTL` from `now`."""
    ends = int((now + ACCOUNT_PASS_TTL).timestamp())
    return f"{ends}.{_mac(account_id, ends)}"


def holds(account_id: uuid.UUID, account_pass: str | None, now: datetime) -> bool:
    """Whether `account_pass` was made for this account and has not ended."""
    return issued_at(account_id, account_pass, now) is not None


def issued_at(
    account_id: uuid.UUID, account_pass: str | None, now: datetime
) -> datetime | None:
    """When a pass that holds was issued, to the second; None if it does not."""
    if not account_pass or len(account_pass) > _MAX_LENGTH:
        return None
    ends_text, _, mac = account_pass.partition(".")
    if not ends_text.isascii() or not ends_text.isdigit():
        return None
    # compare_digest raises on non-ASCII text, so anything but 64 lowercase
    # hex digits is refused first.
    if len(mac) != _MAC_LENGTH or not set(mac) <= _HEX:
        return None
    ends = int(ends_text)
    if ends <= now.timestamp():
        return None
    if not hmac.compare_digest(_mac(account_id, ends), mac):
        return None
    return datetime.fromtimestamp(ends, UTC) - ACCOUNT_PASS_TTL
