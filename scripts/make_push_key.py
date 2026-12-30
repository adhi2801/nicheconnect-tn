"""Make our key for browser alerts (D-254): prints one line for the settings.

    uv run python scripts/make_push_key.py

A new key every run, kept nowhere: put it straight into `.env` or the secret
store. Changing it later turns alerts off in every browser until each visits.
"""

import pathlib
import secrets
import sys

from cryptography.hazmat.primitives.asymmetric import ec

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.core import web_push


def new_key() -> str:
    """A private key on P-256, as the setting takes it."""
    while True:
        raw = secrets.token_bytes(32)
        try:
            ec.derive_private_key(int.from_bytes(raw), ec.SECP256R1())
        except ValueError:  # pragma: no cover - about one in 2**32
            continue
        return web_push.encode(raw)


if __name__ == "__main__":
    print(f"WEB_PUSH_PRIVATE_KEY={new_key()}")
