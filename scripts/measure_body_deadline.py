"""The body-deadline layer's own cost per request (D-229).

Times the layer alone, around an app that does nothing, against the same app
without it: 20,000 requests each with a 2 KB body, one piece, as almost
every request we take arrives. Prints p50 and p95 in microseconds. Run from
the project root; it needs no database:

    uv run python scripts/measure_body_deadline.py
"""

import asyncio
import pathlib
import sys
import time
from typing import Any

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.core.body_deadline import BodyDeadlineMiddleware

REQUESTS = 20_000
BODY = b"x" * 2048


async def does_nothing(scope: Any, receive: Any, send: Any) -> None:
    await receive()
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b""})


async def ignore(message: Any) -> None:
    return None


async def receive() -> dict[str, Any]:
    return {"type": "http.request", "body": BODY, "more_body": False}


async def one(layer: Any) -> float:
    scope = {
        "type": "http",
        "path": "/x",
        "method": "POST",
        "headers": [(b"content-length", str(len(BODY)).encode())],
        "state": {},
    }
    started = time.perf_counter()
    await layer(scope, receive, ignore)
    return time.perf_counter() - started


async def main() -> None:
    wrapped = BodyDeadlineMiddleware(does_nothing, read_seconds=10, gap_seconds=5)
    for name, layer in (("without the layer", does_nothing), ("with the layer", wrapped)):
        times = sorted([await one(layer) for _ in range(REQUESTS)])
        p50 = times[len(times) // 2] * 1e6
        p95 = times[int(len(times) * 0.95)] * 1e6
        print(f"{name}: p50 {p50:.1f} us, p95 {p95:.1f} us")


if __name__ == "__main__":
    asyncio.run(main())
