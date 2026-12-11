"""A pass that lets a phone that signed in before skip the shared code caps (D-227).

The budget on codes (`code_budget.py`) can be spent by an attacker, and a
spent budget refuses codes to everyone. So a person who signed in on this
phone before is given a pass with the answer to that sign-in, and a code
request that carries it (the `Known-Device` header) skips the budget's
shared caps. The number's own caps (3 in 10 minutes, 10 a day) still hold.

- **Bound to one number.** The pass is an HMAC-SHA256 of the number and the
  moment it ends, keyed by `OTP_HASH_KEY` under its own label, so it helps
  only the number it was made for. A pumping script needs a pass for every
  number it walks, which means having signed in on every one.
- **Nothing stored.** The number is not in the pass, only the end and the
  HMAC; the server keeps no row of passes. It lasts 90 days (Adhi, 10
  December 2026), renewed at every sign-in.
- **Never logged or reported**: error reports drop the header
  (`app/core/error_tracking.py`).

What it does not stop: someone holding a copied pass for a number may ask
for codes to that number past a spent budget, at most the number's own 10 a
day, which reach only that number's holder.
"""

import hashlib
import hmac
from datetime import datetime, timedelta

from app.core.config import settings

DEVICE_PASS_TTL = timedelta(days=90)

# The longest a pass is read: up to 20 digits of seconds, a dot, 64 hex
# digits. Anything longer is no pass, refused before any work is done.
_MAX_LENGTH = 20 + 1 + 64

_LABEL = b"known-device\x00"

_MAC_LENGTH = 64
_HEX = frozenset("0123456789abcdef")


def _mac(phone: str, ends: int) -> str:
    key = settings.otp_hash_key.get_secret_value().encode()
    message = _LABEL + phone.encode() + b"\x00" + str(ends).encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def pass_for(phone: str, now: datetime) -> str:
    """A new pass for `phone`, good for `DEVICE_PASS_TTL` from `now`."""
    ends = int((now + DEVICE_PASS_TTL).timestamp())
    return f"{ends}.{_mac(phone, ends)}"


def holds(phone: str, device_pass: str | None, now: datetime) -> bool:
    """Whether `device_pass` was made for `phone` and has not ended."""
    if not device_pass or len(device_pass) > _MAX_LENGTH:
        return False
    ends_text, _, mac = device_pass.partition(".")
    if not ends_text.isascii() or not ends_text.isdigit():
        return False
    # compare_digest raises on a str holding non-ASCII (a header is decoded
    # as latin-1), so anything but 64 lowercase hex digits is refused first.
    if len(mac) != _MAC_LENGTH or not set(mac) <= _HEX:
        return False
    ends = int(ends_text)
    if ends <= now.timestamp():
        return False
    return hmac.compare_digest(_mac(phone, ends), mac)
