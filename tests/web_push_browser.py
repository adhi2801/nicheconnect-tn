"""A browser that alerts can be turned on in, for tests (E1, D-254)."""

import os
import uuid

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.core import web_push

PUSH_KEY = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"  # RFC 8291's own example
CONTACT = "https://example.com/contact"


def a_subscription(**fields) -> dict:
    """What `PushSubscription.toJSON()` gives, with keys no other test has."""
    point = (
        ec.generate_private_key(ec.SECP256R1())
        .public_key()
        .public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    )
    return {
        "endpoint": f"https://fcm.googleapis.com/fcm/send/{uuid.uuid4().hex}",
        "keys": {
            "p256dh": web_push.encode(point),
            "auth": web_push.encode(os.urandom(16)),
        },
        "browser": "chrome",
        **fields,
    }
