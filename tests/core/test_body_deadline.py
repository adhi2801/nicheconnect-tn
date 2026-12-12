"""A slow body never holds one of the places requests work in (outsider
review CO6, D-229).

First the layer driven directly, on a virtual clock, each limit crossed on
purpose and the moment it gives up checked exactly, with no sleeping
(testing.md section 5); then the attack itself, run against a real server
over real sockets and real time: slow senders holding more connections than
there are places, and an ordinary request still answered while they wait;
then the real app's 408 in our one error format, with every header.
"""

import asyncio
import contextlib
import json
import socket
import threading
import time
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
import uvicorn
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from starlette.types import Receive, Scope, Send

from app.core import body_deadline
from app.core.body_deadline import BodyDeadlineMiddleware
from app.core.body_limit import MAX_BODY_BYTES, BodyLimitMiddleware, RequestBodyTooLarge
from app.core.load_shedding import LoadSheddingMiddleware
from app.core.request_id import REQUEST_ID_HEADER
from app.main import app
from tests.core.test_config import load

FOR_EVER = float("inf")


class VirtualTime:
    """The layer's clock and timer, moved only by the client's pauses.

    `timeout` records when the timer would fire; the fake client's `receive`
    (in `drive`) jumps the clock to that moment and raises, as
    `asyncio.timeout` does, when its next pause would pass it."""

    def __init__(self) -> None:
        self.now = 0.0
        self.fires_at = FOR_EVER

    def clock(self) -> float:
        return self.now

    @contextlib.asynccontextmanager
    async def timeout(self, seconds: float) -> AsyncIterator[None]:
        self.fires_at = self.now + seconds
        try:
            yield
        finally:
            self.fires_at = FOR_EVER

    def pause(self, seconds: float) -> None:
        """The client waits `seconds`; the timer fires first if it is due.

        A piece with no pause before it is already waiting, and is returned
        even when the timer's time has passed, as a real `receive()` that
        need not wait is never cut by `asyncio.timeout`."""
        if seconds > 0 and self.now + seconds > self.fires_at:
            self.now = max(self.now, self.fires_at)
            raise TimeoutError
        self.now += seconds


@contextlib.contextmanager
def virtual_time() -> Iterator[VirtualTime]:
    virtual = VirtualTime()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(body_deadline, "_clock", virtual.clock)
        patch.setattr(body_deadline, "_timeout", virtual.timeout)
        yield virtual


class Echo:
    """An ASGI app that answers with the body it was handed, keeping each
    message as it came."""

    def __init__(self) -> None:
        self.calls = 0
        self.pieces: list[dict[str, Any]] = []

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        self.calls += 1
        body = b""
        while True:
            message = await receive()
            self.pieces.append(message)
            body += message.get("body", b"")
            if not message.get("more_body", False):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": body})


def scope_for(headers: list[tuple[bytes, bytes]] | None = None) -> dict[str, Any]:
    return {
        "type": "http",
        "path": "/api/v1/campaigns",
        "method": "POST",
        "headers": headers or [],
        "state": {},
    }


def piece(body: bytes, more: bool) -> dict[str, Any]:
    return {"type": "http.request", "body": body, "more_body": more}


def drive(
    layer: Any, pieces: list[Any], scope: dict[str, Any] | None = None
) -> dict[str, Any]:
    """One request through `layer`, on a virtual clock. Each piece is a
    message, or a number of seconds the client waits before the next; after
    the last, the client sends nothing more, ever."""
    queue = list(pieces)
    sent: list[dict[str, Any]] = []
    asked = 0

    with virtual_time() as virtual:

        async def receive() -> dict[str, Any]:
            nonlocal asked
            asked += 1
            while queue and isinstance(queue[0], int | float):
                virtual.pause(queue.pop(0))
            if not queue:
                virtual.pause(FOR_EVER)
            return queue.pop(0)

        async def send(message: dict[str, Any]) -> None:
            sent.append(message)

        # A real limit too, so a fault in the virtual clock fails, never hangs.
        asyncio.run(
            asyncio.wait_for(layer(scope or scope_for(), receive, send), timeout=5)
        )

    start = next((m for m in sent if m["type"] == "http.response.start"), None)
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    headers = (
        {k.decode().lower(): v.decode() for k, v in start["headers"]} if start else {}
    )
    return {
        "status": start["status"] if start else None,
        "headers": headers,
        "body": body,
        "asked": asked,
        "gave_up_at": virtual.now,
    }


# --- the layer, driven directly ---------------------------------------------


def test_a_request_with_no_body_goes_straight_on():
    echo = Echo()
    layer = BodyDeadlineMiddleware(echo, read_seconds=1, gap_seconds=0.5)

    answer = drive(layer, [piece(b"", False)])

    assert answer["status"] == 200
    assert answer["asked"] == 1
    assert answer["gave_up_at"] == 0
    assert echo.pieces == [piece(b"", False)]


def test_a_body_that_arrives_in_time_reaches_the_app_as_one_message():
    """Joined as it arrives, so a body sent a byte at a time costs one
    buffer, never one object per piece (the review of 12 December 2026)."""
    echo = Echo()
    layer = BodyDeadlineMiddleware(echo, read_seconds=1, gap_seconds=0.5)
    sent = [piece(b"ab", True), 0.05, piece(b"", True), 0.45, piece(b"cd", False)]

    answer = drive(layer, sent)

    assert answer["status"] == 200
    assert answer["body"] == b"abcd"
    assert echo.pieces == [piece(b"abcd", False)]
    assert answer["gave_up_at"] == pytest.approx(0.5)


@given(
    st.lists(
        st.tuples(st.floats(0, 0.49), st.binary(max_size=64)), min_size=1, max_size=8
    )
)
def test_any_body_sent_within_the_limits_passes_through_exactly(sent):
    """Up to 8 pieces, each after a pause under the gap, all inside the whole
    limit: the app gets exactly the bytes sent, in one message."""
    echo = Echo()
    layer = BodyDeadlineMiddleware(echo, read_seconds=5, gap_seconds=0.5)
    pieces: list[Any] = []
    for i, (pause, chunk) in enumerate(sent):
        pieces += [pause, piece(chunk, i < len(sent) - 1)]

    answer = drive(layer, pieces)

    body = b"".join(chunk for _, chunk in sent)
    assert answer["status"] == 200
    assert answer["body"] == body
    assert echo.pieces == [piece(body, False)]


def test_a_pause_longer_than_the_gap_is_a_408_and_the_app_never_runs():
    echo = Echo()
    layer = BodyDeadlineMiddleware(echo, read_seconds=2, gap_seconds=0.1)

    answer = drive(layer, [piece(b"a", True), 1.0, piece(b"b", False)])

    assert answer["status"] == 408
    assert answer["gave_up_at"] == pytest.approx(0.1)
    assert echo.calls == 0


def test_the_first_piece_is_held_to_the_gap_too():
    """Headers came, then silence: the gap runs from the start."""
    layer = BodyDeadlineMiddleware(Echo(), read_seconds=2, gap_seconds=0.1)

    answer = drive(layer, [0.2, piece(b"a", False)])

    assert answer["status"] == 408
    assert answer["gave_up_at"] == pytest.approx(0.1)


def test_the_whole_limit_cuts_inside_a_pause_not_at_its_end():
    """A pause that started before the whole limit runs out is cut when the
    limit does, not a whole gap later."""
    echo = Echo()
    layer = BodyDeadlineMiddleware(echo, read_seconds=0.5, gap_seconds=0.45)

    answer = drive(layer, [0.4, piece(b"a", True), 0.4, piece(b"b", True), 0.4])

    assert answer["status"] == 408
    assert answer["gave_up_at"] == pytest.approx(0.5)
    assert echo.calls == 0


def test_a_piece_already_waiting_when_the_whole_limit_runs_out_is_not_read():
    """The check before each read is what cuts here: a timer whose time has
    passed would not stop a read that need not wait."""
    echo = Echo()
    layer = BodyDeadlineMiddleware(echo, read_seconds=0.3, gap_seconds=0.3)

    answer = drive(layer, [0.3, piece(b"a", True), piece(b"b", True), piece(b"c", False)])

    assert answer["status"] == 408
    assert answer["asked"] == 1
    assert echo.calls == 0


def test_a_trickle_inside_every_gap_is_still_cut_at_the_whole_limit():
    """nginx's limit is a gap only: a byte inside every gap holds it for
    ever. Here the whole read has its own limit."""
    echo = Echo()
    layer = BodyDeadlineMiddleware(echo, read_seconds=0.3, gap_seconds=0.1)
    trickle: list[Any] = []
    for _ in range(40):
        trickle += [0.05, piece(b"x", True)]

    answer = drive(layer, trickle)

    assert answer["status"] == 408
    assert answer["gave_up_at"] == pytest.approx(0.3)
    assert echo.calls == 0


def test_the_408_is_problem_details_and_closes_the_connection():
    layer = BodyDeadlineMiddleware(Echo(), read_seconds=1, gap_seconds=0.05)

    answer = drive(layer, [piece(b"a", True)])

    assert answer["headers"]["connection"] == "close"
    assert answer["headers"]["content-type"] == "application/problem+json"
    problem = json.loads(answer["body"])
    assert problem["status"] == 408
    assert problem["code"] == "body_too_slow"
    assert problem["detail"] == (
        "A request must arrive whole within 1 s, with no pause longer than 0.05 s."
    )


def test_the_408_is_logged_without_the_body(caplog):
    layer = BodyDeadlineMiddleware(Echo(), read_seconds=1, gap_seconds=0.05)
    caplog.set_level("WARNING", logger="app.core.body_deadline")

    drive(layer, [piece(b"secret-9876543210", True)])

    assert "request.body_too_slow" in caplog.text
    assert "9876543210" not in caplog.text


def test_a_client_that_leaves_mid_body_gets_no_answer_and_the_app_never_runs():
    echo = Echo()
    layer = BodyDeadlineMiddleware(echo, read_seconds=1, gap_seconds=0.5)

    answer = drive(layer, [piece(b"a", True), {"type": "http.disconnect"}])

    assert answer["status"] is None
    assert echo.calls == 0


def test_a_body_declared_too_large_is_left_unread_for_the_body_limit():
    layer = BodyDeadlineMiddleware(
        BodyLimitMiddleware(Echo(), max_bytes=10),
        read_seconds=1,
        gap_seconds=0.5,
        max_bytes=10,
    )
    headers = [(b"content-length", b"11")]

    answer = drive(layer, [piece(b"x" * 11, False)], scope_for(headers))

    assert answer["status"] == 413
    assert answer["asked"] == 0


def test_a_body_declared_at_the_limit_is_read_here():
    layer = BodyDeadlineMiddleware(Echo(), read_seconds=1, gap_seconds=0.5, max_bytes=10)
    headers = [(b"content-length", b"10")]

    answer = drive(layer, [piece(b"x" * 10, True), 0.6], scope_for(headers))

    assert answer["status"] == 408


class AnswersWithoutReading:
    """An ASGI app that answers at once, never reading the body."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})


def test_a_body_larger_than_declared_is_read_only_just_past_the_limit():
    """It costs this layer no more memory than the limit: the layer stops at
    the piece that passes it, and the rest is the app's to read or refuse."""
    layer = BodyDeadlineMiddleware(
        AnswersWithoutReading(), read_seconds=1, gap_seconds=0.5, max_bytes=10
    )
    pieces = [piece(b"x" * 5, True), piece(b"x" * 5, True), piece(b"x", True)]

    answer = drive(layer, [*pieces, *[piece(b"x", True)] * 50, piece(b"", False)])

    assert answer["status"] == 200
    assert answer["asked"] == 3


def test_a_body_over_the_limit_still_reaches_the_body_limit_whole():
    """What was read here goes on, then the rest from the client, and the
    body limit inside refuses it."""
    echo = Echo()
    layer = BodyDeadlineMiddleware(
        BodyLimitMiddleware(echo, max_bytes=10),
        read_seconds=1,
        gap_seconds=0.5,
        max_bytes=10,
    )
    pieces = [piece(b"x" * 6, True), piece(b"x" * 6, True), piece(b"x", False)]

    with pytest.raises(RequestBodyTooLarge):
        drive(layer, pieces)
    assert echo.pieces == []


def test_after_the_body_the_app_hears_the_client_leave():
    """Once the body is handed over, the app reads the client's own channel,
    so a disconnect still reaches it."""
    heard: list[dict[str, Any]] = []

    async def listens(scope: Scope, receive: Receive, send: Send) -> None:
        heard.append(await receive())
        heard.append(await receive())

    layer = BodyDeadlineMiddleware(listens, read_seconds=1, gap_seconds=0.5)
    # Marked, so a disconnect the layer made up itself would not match.
    leaving = {"type": "http.disconnect", "sent_by": "the client"}

    answer = drive(layer, [piece(b"{}", False), leaving])

    assert heard == [piece(b"{}", False), leaving]
    assert answer["asked"] == 2


def test_the_layer_uses_the_body_limit_s_size():
    layer = BodyDeadlineMiddleware(Echo(), read_seconds=1, gap_seconds=0.5)

    assert layer.max_bytes == MAX_BODY_BYTES


def test_websockets_and_lifespan_pass_untouched():
    seen: list[str] = []

    async def inner(scope: Scope, receive: Receive, send: Send) -> None:
        seen.append(scope["type"])

    layer = BodyDeadlineMiddleware(inner, read_seconds=1, gap_seconds=0.5)

    async def never() -> dict[str, Any]:
        raise AssertionError("the layer must not read")

    async def ignore(message: dict[str, Any]) -> None:
        return None

    for kind in ("websocket", "lifespan"):
        asyncio.run(layer({"type": kind}, never, ignore))

    assert seen == ["websocket", "lifespan"]


def test_a_slow_body_holds_no_place_so_others_are_still_served():
    """The attack in miniature: one place, a sender holding its body back,
    and another request that must not be turned away busy."""

    async def scenario() -> tuple[int, int]:
        echo = Echo()
        places = LoadSheddingMiddleware(echo, max_in_flight=1, queue_ms=0)
        layer = BodyDeadlineMiddleware(places, read_seconds=2, gap_seconds=1)
        rest_sent = asyncio.Event()
        statuses: dict[str, int] = {}

        def client(name: str, pieces: list[Any]) -> tuple[Receive, Send]:
            async def receive() -> dict[str, Any]:
                if pieces[0] == "wait":
                    pieces.pop(0)
                    await rest_sent.wait()
                return pieces.pop(0)

            async def send(message: dict[str, Any]) -> None:
                if message["type"] == "http.response.start":
                    statuses[name] = message["status"]

            return receive, send

        slow = asyncio.create_task(
            layer(
                scope_for(),
                *client("slow", [piece(b"a", True), "wait", piece(b"b", False)]),
            )
        )
        for _ in range(10):  # the slow sender is now waiting on its body
            await asyncio.sleep(0)
        await layer(scope_for(), *client("quick", [piece(b"hi", False)]))
        rest_sent.set()
        await slow
        return statuses["quick"], statuses["slow"]

    with virtual_time():
        quick, slow = asyncio.run(asyncio.wait_for(scenario(), timeout=5))

    assert quick == 200
    assert slow == 200


# --- the settings ------------------------------------------------------------


def test_the_limits_default_to_ten_seconds_with_five_between_pieces():
    settings = load()

    assert settings.body_read_seconds == 10
    assert settings.body_gap_seconds == 5


def test_a_pause_longer_than_the_whole_read_is_refused():
    with pytest.raises(ValidationError, match="BODY_GAP_SECONDS"):
        load(BODY_READ_SECONDS="5", BODY_GAP_SECONDS="6")


def test_a_pause_equal_to_the_whole_read_is_allowed():
    settings = load(BODY_READ_SECONDS="5", BODY_GAP_SECONDS="5")

    assert settings.body_gap_seconds == settings.body_read_seconds


# --- the attack, against a real server -----------------------------------------


@contextlib.contextmanager
def served(asgi: Any) -> Iterator[int]:
    """`asgi` served by uvicorn on a free port, as production serves it."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(asgi, host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    started = time.monotonic()
    while not server.started:
        assert time.monotonic() - started < 5, "the server did not start"
        time.sleep(0.01)
    try:
        yield port
    finally:
        server.should_exit = True
        thread.join(5)


def open_slow_sender(port: int) -> socket.socket:
    """A connection that declares a body and sends one byte of it."""
    slow = socket.create_connection(("127.0.0.1", port), timeout=5)
    slow.sendall(
        b"POST /anything HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
        b"Content-Length: 1000\r\n\r\n{"
    )
    return slow


def trickle(connection: socket.socket, every: float, stop: threading.Event) -> None:
    """A byte every `every` seconds, inside every pause the layer allows,
    until the server cuts the connection or the test ends."""
    while not stop.wait(every):
        try:
            connection.sendall(b" ")
        except OSError:
            return


def ordinary_request(port: int) -> tuple[int, float]:
    started = time.monotonic()
    with socket.create_connection(("127.0.0.1", port), timeout=5) as quick:
        quick.sendall(
            b"POST /anything HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}"
        )
        status = int(quick.recv(64).split(b" ")[1])
    return status, time.monotonic() - started


def until_cut(connection: socket.socket) -> bytes:
    """Everything the server sends until it closes the connection, or what
    came before a reset. A socket timeout (5 s) fails the test instead."""
    received = b""
    try:
        while chunk := connection.recv(4096):
            received += chunk
    except ConnectionResetError, ConnectionAbortedError:
        pass
    return received


# These two run real uvicorn and the real `asyncio.timeout` over real
# sockets, which a virtual clock cannot stand in for, so they read the
# machine's clock; every margin is wide (a cut at a 1.5 s limit is accepted
# up to 3.5 s), so a loaded machine slows them without failing them.


def test_senders_trickling_past_every_place_leave_the_server_answering():
    """Three senders against two places, each sending a byte inside every
    pause: before D-229 every ordinary request got 503 "busy" for as long as
    they kept going. Now the ordinary request is answered while they
    trickle, and each is cut at the whole limit. A client cut while still
    sending usually gets a reset rather than the 408 (D-229 point 4), so
    either is accepted, but never an answer from the app."""
    places = LoadSheddingMiddleware(Echo(), max_in_flight=2, queue_ms=0)
    layer = BodyDeadlineMiddleware(places, read_seconds=1.5, gap_seconds=0.5)
    stop = threading.Event()
    with served(layer) as port:
        started = time.monotonic()
        senders = [open_slow_sender(port) for _ in range(3)]
        trickles = [
            threading.Thread(target=trickle, args=(s, 0.2, stop), daemon=True)
            for s in senders
        ]
        for thread in trickles:
            thread.start()
        try:
            time.sleep(0.3)  # the trickles are under way
            status, took = ordinary_request(port)

            cut_after = []
            for sender in senders:
                received = until_cut(sender)
                cut_after.append(time.monotonic() - started)
                assert received == b"" or received.startswith(b"HTTP/1.1 408"), received[
                    :40
                ]
        finally:
            stop.set()
            for sender in senders:
                sender.close()

    assert status == 200
    assert took < 1.0
    assert all(1.4 < after < 3.5 for after in cut_after), cut_after


def test_a_sender_gone_quiet_reads_the_408_and_the_connection_closes():
    layer = BodyDeadlineMiddleware(Echo(), read_seconds=1.5, gap_seconds=0.5)
    with served(layer) as port:
        sender = open_slow_sender(port)
        try:
            received = until_cut(sender)
        finally:
            sender.close()

    assert received.startswith(b"HTTP/1.1 408"), received[:40]
    assert b"body_too_slow" in received


# --- the real app --------------------------------------------------------------


class AlwaysLate:
    """A clock that has passed every limit by its next reading, so the real
    app's 408 shows without waiting ten seconds."""

    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        self.now += 100
        return self.now


def test_every_operation_documents_the_slow_body_answer():
    operations = [
        (f"{method.upper()} {path}", operation)
        for path, item in app.openapi()["paths"].items()
        for method, operation in item.items()
    ]
    missing = [
        name for name, operation in operations if "408" not in operation["responses"]
    ]

    assert operations
    assert missing == []


def test_the_real_app_answers_408_with_every_header(monkeypatch):
    monkeypatch.setattr(body_deadline, "_clock", AlwaysLate().monotonic)
    client = TestClient(app)

    response = client.post("/api/v1/campaigns", json={})

    assert response.status_code == 408
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "body_too_slow"
    assert response.json()["request_id"] == response.headers[REQUEST_ID_HEADER]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["connection"] == "close"
