"""The cost of working out the caller's address per request (D-231).

Times `client_ip()` alone, 20,000 calls each, in three cases: no signed
header (the phone apps, every direct call), a signature good under the first
key, and one good only under the second (the slowest valid path: two
HMAC-SHA256 computations). Prints p50 and p95 in microseconds. Run from the
project root; it needs no database:

    uv run python scripts/measure_client_ip.py
"""

import hashlib
import hmac
import pathlib
import statistics
import sys
import time
from typing import Any

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from pydantic import SecretStr
from starlette.requests import Request

from app.core import client_ip as client_ip_module
from app.core.client_ip import client_ip, signing_message
from app.core.config import settings

CALLS = 20_000
FIRST, SECOND = b"a" * 64, b"b" * 64
NOW = 1_765_600_000
PATH = "/api/v1/auth/otp/verify"
PERSON = "203.0.113.9"


def request(headers: dict[str, str]) -> Request:
    scope: dict[str, Any] = {
        "type": "http",
        "method": "POST",
        "path": PATH,
        "headers": [(k.encode(), v.encode()) for k, v in headers.items()],
        "client": ("10.0.1.20", 50000),
        "state": {},
    }
    return Request(scope)


def signed_with(key: bytes) -> dict[str, str]:
    digest = hmac.new(
        key, signing_message(NOW, PERSON, "POST", PATH), hashlib.sha256
    ).hexdigest()
    return {
        "x-colyv-client-ip": PERSON,
        "x-colyv-client-signature": f"t={NOW},s={digest}",
    }


def timed(headers: dict[str, str]) -> tuple[float, float]:
    samples = []
    for _ in range(CALLS):
        req = request(headers)
        start = time.perf_counter_ns()
        client_ip(req)
        samples.append((time.perf_counter_ns() - start) / 1000)
    cuts = statistics.quantiles(samples, n=100)
    return statistics.median(samples), cuts[94]


def main() -> None:
    settings.client_ip_keys = SecretStr(f"{FIRST.decode()},{SECOND.decode()}")
    settings.trusted_proxies = ""
    client_ip_module._parse_networks.cache_clear()
    client_ip_module._now = lambda: NOW
    for name, headers in (
        ("no signed header", {}),
        ("signed, first key", signed_with(FIRST)),
        ("signed, second key (slowest valid)", signed_with(SECOND)),
    ):
        p50, p95 = timed(headers)
        print(f"{name:38} p50 {p50:6.1f} us   p95 {p95:6.1f} us")


if __name__ == "__main__":
    main()
