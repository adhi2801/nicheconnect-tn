"""Read each request's body whole, against a clock, before it takes a place
(outsider review CO6, D-229).

The load shedder lets 12 requests work at once (D-093), and a request used to
take its place before its body was read. Nothing limited how long the body
could take: uvicorn has no setting for it (the `--help` of 0.54 and of
0.55, read 12 and 13 December 2026), and the load balancer only drops a connection that is silent for 60 s. So a
client that declared a body and sent one byte every 50 s held a place for as
long as it liked, and never reached the rate limiter, which runs inside the
place. Twelve such connections per process, from one laptop, and every
person got 503 "busy".

This layer sits outside the load shedder and reads the body before the
request goes in. A body still on its way holds a waiting connection and
the bytes read so far (at most the limit and one read), never one of the 12
places. It must arrive whole within `BODY_READ_SECONDS`, with no gap between
two pieces longer than `BODY_GAP_SECONDS`; otherwise the answer is 408 and
the connection is closed (RFC 9110 section 15.5.9), and the app never sees
the request. A client that has gone quiet reads the 408; one still sending
when the connection closes usually gets a reset that discards it unread,
and sees a dropped connection instead (D-229 point 4). Apache's `RequestReadTimeout` and Quart's `BODY_TIMEOUT` answer the
same attack; nginx's `client_body_timeout` limits only the gap, so a byte
every few seconds still holds it for ever, which the whole limit here does
not allow.

What reaches the app is exactly the bytes the client sent, joined into one
message as they arrive, so a body sent a byte at a time costs one buffer
of at most the limit, never one object per piece, and is handed over in
one step (a list of pieces, the first build, cost memory per piece and time
that grew with the square of their number: the review of 12 December 2026).
Two things are left to the layers inside:

- A body declared larger than the size limit is not read here at all: the
  body limit inside refuses it at once, as before.
- A body that turns out larger than the limit is read only until it passes
  it; what was read goes on, and the body limit inside refuses it, still
  inside the rate limiter, so a flood of them is counted (body_limit.py).

Every body we accept is JSON or a small form of a few kilobytes, and uploads go straight to
storage by a signed URL, so holding a body here changes nothing a route
relies on. A route that ever needs to stream a body would be exempted here
by path, with its own limit.
"""

import asyncio
import logging
import time
from http import HTTPStatus

from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.body_limit import MAX_BODY_BYTES, declared_length
from app.core.errors import problem_response

logger = logging.getLogger(__name__)

# The clock and the timer, read here so tests can drive them without
# sleeping (testing.md section 5).
_clock = time.monotonic
_timeout = asyncio.timeout


class BodyDeadlineMiddleware:
    """Pure ASGI middleware. See app/main.py for where it sits."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        read_seconds: float,
        gap_seconds: float,
        max_bytes: int = MAX_BODY_BYTES,
    ) -> None:
        self.app = app
        self.read_seconds = read_seconds
        self.gap_seconds = gap_seconds
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = declared_length(scope)
        if declared is not None and declared > self.max_bytes:
            # The body limit refuses it without reading a byte.
            await self.app(scope, receive, send)
            return

        try:
            read = await self._read_body(receive)
        except TimeoutError:
            await self._too_slow(scope, receive, send)
            return
        if read is None:
            return  # the client went away; there is no one to answer
        body, more_body = read
        handed_over = False

        async def replay() -> Message:
            """The body read, as one message, then the client's own channel:
            the rest of a body over the limit, or a disconnect."""
            nonlocal handed_over, body
            if not handed_over:
                handed_over = True
                message = {"type": "http.request", "body": body, "more_body": more_body}
                body = b""  # the app holds it now; this layer keeps no copy
                return message
            return await receive()

        await self.app(scope, replay, send)

    async def _read_body(self, receive: Receive) -> tuple[bytes, bool] | None:
        """The body's bytes, and whether more is still to come, or None if
        the client left.

        Stops once more than `max_bytes` has come, so a large body costs no
        more memory here than the limit and one read. Raises TimeoutError
        when a pause or the whole read runs out of time."""
        give_up_at = _clock() + self.read_seconds
        body = bytearray()
        while True:
            # Needed, not only tidy: a timer whose time has already passed
            # does not stop a receive() that returns without waiting, as
            # uvicorn's does when the next piece is already buffered.
            left = give_up_at - _clock()
            if left <= 0:
                raise TimeoutError
            async with _timeout(min(self.gap_seconds, left)):
                message = await receive()
            if message["type"] == "http.disconnect":
                return None
            body += message.get("body", b"")
            more_body = bool(message.get("more_body", False))
            if not more_body or len(body) > self.max_bytes:
                return bytes(body), more_body

    async def _too_slow(self, scope: Scope, receive: Receive, send: Send) -> None:
        logger.warning(
            "request.body_too_slow request_id=%s",
            scope.get("state", {}).get("request_id"),
        )
        response = problem_response(
            Request(scope, receive),
            status=HTTPStatus.REQUEST_TIMEOUT,
            code="body_too_slow",
            title="The request took too long to arrive. Please try again",
            detail=(
                f"A request must arrive whole within {self.read_seconds:g} s, "
                f"with no pause longer than {self.gap_seconds:g} s."
            ),
            # The rest of the body may still be coming; the connection
            # cannot be used again (RFC 9110 section 15.5.9). A client still
            # sending when it closes usually gets a reset that discards this
            # answer unread, and sees a dropped connection instead, which it
            # retries the same way; behind the load balancer that may reach
            # it as a 502 (D-229 point 4).
            headers={"Connection": "close"},
        )
        await response(scope, receive, send)
