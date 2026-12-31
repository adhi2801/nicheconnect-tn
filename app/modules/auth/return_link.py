"""The link an alert about a sign-in carries, to lock the account (AU1).

Its rules, and why it is never stored: `return_lock`.
"""

import hashlib
import hmac
import uuid

from app.core.config import settings

_LABEL = b"return-lock\x00"
# A UUID's 32 hex digits, a dot, 64 hex digits.
LINK_LENGTH = 32 + 1 + 64
LINK_PATTERN = r"^[0-9a-f]{32}\.[0-9a-f]{64}$"


def link_for(return_id: uuid.UUID) -> str:
    """What an alert about this return carries. Never logged: it is a key."""
    key = settings.otp_hash_key.get_secret_value().encode()
    mac = hmac.new(key, _LABEL + return_id.bytes, hashlib.sha256).hexdigest()
    return f"{return_id.hex}.{mac}"


def hash_of(link: str) -> str:
    return hashlib.sha256(link.encode()).hexdigest()
