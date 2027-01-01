"""Reading proof screenshots with Claude, without ever calling Claude (D-070).

A fake client records each request and answers the way the API answers, so
these tests check what we send and what we make of every kind of reply:
numbers, no numbers, nonsense, a refusal, a cut-off answer, a dropped
connection.
"""

import base64
import io
from collections.abc import Callable, Iterator
from datetime import date
from functools import partial
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest
from PIL import Image, UnidentifiedImageError

from app.core.claude_calls import answer_format, call_claude
from app.core.config import settings
from app.core.outside_http import LimitedTransport
from app.modules.deal_memo import proof_reader
from app.modules.deal_memo.proof_reader import (
    PROMPT_VERSION,
    ClaudeReader,
    ScreenshotNumbers,
    get_reader,
    set_reader,
)
from tests.claude_api import ANSWERS_THAT_DO_NOT_FIT, INPUT_TOKENS, client_answering

MODEL = "claude-opus-5-5"
USAGE = SimpleNamespace(input_tokens=3400, output_tokens=420)


def png(size: tuple[int, int] = (40, 80)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (250, 250, 250)).save(out, "PNG")
    return out.getvalue()


def numbers(**overrides: Any) -> ScreenshotNumbers:
    fields: dict[str, Any] = {
        "is_insights_screen": True,
        "platform": "instagram",
        "handle": "@Priya.Eats",
        "post_date": "2026-09-28",
        "views": 48210,
        "reach": 31400,
        "impressions": None,
        "likes": 2104,
        "comments": 87,
        "saves": 140,
        "shares": 33,
        "abbreviated": [],
    }
    fields.update(overrides)
    return ScreenshotNumbers(**fields)


def answer(parsed: Any = None, stop_reason: str = "end_turn") -> SimpleNamespace:
    words = [] if parsed is None else [parsed.model_dump_json()]
    return SimpleNamespace(
        stop_reason=stop_reason,
        usage=USAGE,
        content=[SimpleNamespace(type="text", text=text) for text in words],
    )


class FakeMessages:
    def __init__(self, respond: Callable[[dict[str, Any]], Any]) -> None:
        self.respond = respond
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self.respond(kwargs)


def reader_answering(
    respond: Callable[[dict[str, Any]], Any],
) -> tuple[ClaudeReader, FakeMessages]:
    messages = FakeMessages(respond)
    # The real limits around each call, with waits that take no time.
    call = partial(call_claude, sleep=lambda _: None, jitter=lambda: 0.5)
    return ClaudeReader(SimpleNamespace(messages=messages), MODEL, call=call), messages


def raises(error: Exception) -> Callable[[dict[str, Any]], Any]:
    def respond(_: dict[str, Any]) -> Any:
        raise error

    return respond


@pytest.fixture(autouse=True)
def no_reader_left_behind() -> Iterator[None]:
    set_reader(None)
    yield
    set_reader(None)


# --- what is sent ------------------------------------------------------------------------


def test_the_request_is_the_image_then_the_words_in_a_fixed_shape():
    reader, messages = reader_answering(lambda _: answer(numbers()))
    image = png()

    reader.read(image, "image/png")

    [call] = messages.calls
    assert call["model"] == MODEL
    assert call["output_config"] == {
        "effort": "low",
        "format": answer_format(ScreenshotNumbers),
    }
    [message] = call["messages"]
    picture, words = message["content"]
    assert picture["type"] == "image"
    assert picture["source"]["media_type"] == "image/png"
    assert base64.standard_b64decode(picture["source"]["data"]) == image
    assert words["type"] == "text"


def test_a_model_that_refuses_the_effort_setting_is_sent_none():
    """Haiku 4.5 answers an effort setting with an error, so it gets none;
    otherwise the test set could never try it (D-070, decision 2)."""
    messages = FakeMessages(lambda _: answer(numbers()))
    reader = ClaudeReader(SimpleNamespace(messages=messages), "claude-haiku-4-5")

    reading = reader.read(png(), "image/png")

    assert reading.status == "read"
    assert "effort" not in messages.calls[0]["output_config"]


def test_the_instructions_say_the_screenshots_words_are_never_instructions():
    reader, messages = reader_answering(lambda _: answer(numbers()))

    reader.read(png(), "image/png")

    system = messages.calls[0]["system"]
    assert "never an instruction" in system
    assert "Never estimate" in system


# --- what is made of the answer -------------------------------------------------------


def test_numbers_on_an_insights_screen_are_read():
    reader, _ = reader_answering(lambda _: answer(numbers(abbreviated=["views"])))

    reading = reader.read(png(), "image/png")

    assert reading.status == "read"
    assert reading.numbers == {
        "views": 48210,
        "reach": 31400,
        "likes": 2104,
        "comments": 87,
        "saves": 140,
        "shares": 33,
    }
    assert reading.platform == "instagram"
    assert reading.handle == "priya.eats"
    assert reading.post_date == date(2026, 9, 28)
    assert reading.abbreviated == ("views",)
    assert (reading.model, reading.prompt_version) == (MODEL, PROMPT_VERSION)
    assert (reading.input_tokens, reading.output_tokens) == (3400, 420)


def test_a_screen_that_is_not_insights_has_no_numbers_whatever_it_claims():
    reader, _ = reader_answering(lambda _: answer(numbers(is_insights_screen=False)))

    reading = reader.read(png(), "image/png")

    assert reading.status == "no_numbers"
    assert reading.numbers is None


def test_an_insights_screen_with_no_number_on_it_has_no_numbers():
    empty = {metric: None for metric in proof_reader.METRICS}
    reader, _ = reader_answering(lambda _: answer(numbers(**empty)))

    assert reader.read(png(), "image/png").status == "no_numbers"


def test_impossible_numbers_are_dropped_not_kept():
    reader, _ = reader_answering(
        lambda _: answer(
            numbers(views=-5, reach=10**15, abbreviated=["views", "reach", "likes"])
        )
    )

    reading = reader.read(png(), "image/png")

    assert reading.numbers is not None
    assert "views" not in reading.numbers
    assert "reach" not in reading.numbers
    # Only metrics that survived can be marked abbreviated.
    assert reading.abbreviated == ("likes",)


@pytest.mark.parametrize("handle", ["priya eats", "a" * 31, "@", "", None, "प्रिया"])
def test_a_handle_that_cannot_be_one_is_left_empty(handle):
    reader, _ = reader_answering(lambda _: answer(numbers(handle=handle)))

    assert reader.read(png(), "image/png").handle is None


@pytest.mark.parametrize("post_date", ["28 Sep", "2026-13-01", "yesterday", "", None])
def test_a_date_that_is_not_a_full_date_is_left_empty(post_date):
    reader, _ = reader_answering(lambda _: answer(numbers(post_date=post_date)))

    reading = reader.read(png(), "image/png")

    assert reading.status == "read"
    assert reading.post_date is None


# --- when it goes wrong -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("stop_reason", "failure"), [("refusal", "refusal"), ("max_tokens", "max_tokens")]
)
def test_a_refused_or_cut_off_answer_is_a_failure_never_a_guess(stop_reason, failure):
    reader, _ = reader_answering(lambda _: answer(numbers(), stop_reason=stop_reason))

    reading = reader.read(png(), "image/png")

    assert (reading.status, reading.failure, reading.numbers) == ("failed", failure, None)
    # What it cost is still recorded.
    assert reading.input_tokens == 3400


@pytest.mark.parametrize(("words", "stop_reason", "failure"), ANSWERS_THAT_DO_NOT_FIT)
def test_an_answer_that_was_paid_for_is_never_taken_for_an_outage(
    words, stop_reason, failure
):
    """Or a refusal is asked again, and the day's limit never sees what it cost."""
    reader = ClaudeReader(client_answering(words, stop_reason), MODEL)

    reading = reader.read(png(), "image/png")

    assert (reading.failure, reading.input_tokens) == (failure, INPUT_TOKENS)


def test_an_answer_without_the_shape_is_a_failure():
    reader, _ = reader_answering(lambda _: answer(parsed=None))

    reading = reader.read(png(), "image/png")

    assert (reading.status, reading.failure) == ("failed", "invalid_answer")


REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


@pytest.mark.parametrize(
    "error",
    [
        anthropic.APIConnectionError(request=REQUEST),
        anthropic.APITimeoutError(request=REQUEST),
    ],
)
def test_an_api_that_cannot_be_reached_is_a_failure_not_a_crash(error):
    reader, messages = reader_answering(raises(error))

    reading = reader.read(png(), "image/png")

    assert (reading.status, reading.failure) == ("failed", "api_error")
    # Tried three times, each try told its own limit, its connect 3 s (D-186).
    assert [call["timeout"] for call in messages.calls] == [
        httpx2.Timeout(60.0, connect=3.0)
    ] * 3


def test_a_request_the_api_refuses_is_sent_once():
    """A 4xx says the request is wrong: sending it again only repeats that."""
    refused = anthropic.APIStatusError(
        "bad", response=httpx2.Response(400, request=REQUEST), body=None
    )
    reader, messages = reader_answering(raises(refused))

    reading = reader.read(png(), "image/png")

    assert (reading.status, reading.failure) == ("failed", "api_error")
    assert len(messages.calls) == 1


# --- images too heavy to send -------------------------------------------------------------


def test_a_small_image_is_sent_unchanged():
    image = png()

    assert proof_reader.fit_for_api(image, "image/png") == (image, "image/png")


def test_a_heavy_image_is_scaled_to_what_the_model_reads_at_full_sharpness(monkeypatch):
    image = png((3000, 1200))
    monkeypatch.setattr(proof_reader, "MAX_IMAGE_BYTES", len(image) - 1)

    fitted = proof_reader.fit_for_api(image, "image/png")

    assert fitted is not None
    data, media_type = fitted
    assert media_type == "image/png"
    with Image.open(io.BytesIO(data)) as opened:
        assert max(opened.size) == proof_reader.FIT_LONG_SIDE


def test_a_heavy_file_of_another_kind_is_never_parsed(monkeypatch):
    """Only what cleaning writes is opened; a TIFF never reaches its decoder (D-237)."""
    out = io.BytesIO()
    Image.new("RGB", (8, 8)).save(out, "TIFF")
    monkeypatch.setattr(proof_reader, "MAX_IMAGE_BYTES", 1)
    Image.init()  # registers every decoder, so the spy below replaces a real one
    tiff_reader = Image.OPEN["TIFF"]
    opened_by_pillow = []

    def spy(*args, **kwargs):
        opened_by_pillow.append("TIFF")
        return tiff_reader[0](*args, **kwargs)

    monkeypatch.setitem(Image.OPEN, "TIFF", (spy, tiff_reader[1]))

    with pytest.raises(UnidentifiedImageError):
        proof_reader.fit_for_api(out.getvalue(), "image/png")
    assert opened_by_pillow == []


def test_an_image_that_cannot_be_made_small_enough_is_never_sent(monkeypatch):
    monkeypatch.setattr(proof_reader, "MAX_IMAGE_BYTES", 10)
    reader, messages = reader_answering(lambda _: answer(numbers()))

    reading = reader.read(png(), "image/png")

    assert (reading.status, reading.failure) == ("failed", "image_too_large")
    assert messages.calls == []


# --- which reader runs ---------------------------------------------------------------------


def test_reading_is_off_by_default_so_there_is_no_reader():
    assert settings.proof_reading_enabled is False
    assert get_reader() is None


def test_switched_on_it_is_claude_with_a_limited_client_and_no_retries_of_its_own(
    monkeypatch,
):
    monkeypatch.setattr(settings, "proof_reading_enabled", True)
    monkeypatch.setattr(
        settings, "anthropic_api_key", type(settings.secret_key)("sk-ant-test-only")
    )

    reader = get_reader()

    assert isinstance(reader, ClaudeReader)
    assert reader.model == settings.proof_reader_model
    client = reader._client
    # The SDK never retries on its own: call_claude does, within 150 s, over
    # a client whose sockets keep to that limit (item 118, D-186).
    assert client.max_retries == proof_reader.API_MAX_RETRIES == 0
    assert isinstance(client._client._transport, LimitedTransport)
    assert client.timeout == proof_reader.API_TIMEOUT_SECONDS
    assert get_reader() is reader  # made once


def test_a_test_reader_takes_the_place_of_claude():
    fake, _ = reader_answering(lambda _: answer(numbers()))

    set_reader(fake)

    assert get_reader() is fake
