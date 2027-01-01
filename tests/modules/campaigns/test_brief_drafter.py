"""The Claude drafter's request and how it reads the answer (item 40, D-156).

No test calls the API: a fake client records the request and returns a
made-up response, as the proof reader's tests do.
"""

from functools import partial
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from app.core.claude_calls import answer_format, call_claude
from app.core.config import settings
from app.core.outside_http import LimitedTransport
from app.modules.campaigns import brief_drafter
from app.modules.campaigns.brief_drafter import (
    FALLBACK_BETA,
    ClaudeDrafter,
    DraftedBrief,
    get_drafter,
    set_drafter,
    to_fields,
)
from tests.claude_api import (
    ANSWERS_THAT_DO_NOT_FIT,
    FALLBACK,
    INPUT_TOKENS,
    THOUGHT,
    client_answering,
    words,
)

MODEL = "claude-opus-5-5"
USAGE = SimpleNamespace(input_tokens=420, output_tokens=180)


def answer(**fields) -> DraftedBrief:
    base = {
        "title": "Pongal millet laddu box",
        "description": "Show our new millet laddu box in a Pongal setting.",
        "deliverables": "2 Instagram reels",
        "campaign_type": "paid",
        "niches": ["food", "food"],
        "cities": ["Madurai", " Madurai ", "x"],
        "budget_min_rupees": 8000,
        "budget_max_rupees": 8000,
    }
    return DraftedBrief(**{**base, **fields})


class FakeMessages:
    def __init__(self, response=None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.response


def drafter_with(response=None, error=None) -> tuple[ClaudeDrafter, FakeMessages]:
    messages = FakeMessages(response, error)
    client = SimpleNamespace(beta=SimpleNamespace(messages=messages))
    # The real limits around each call, with waits that take no time.
    call = partial(call_claude, sleep=lambda _: None, jitter=lambda: 0.5)
    return ClaudeDrafter(client, MODEL, call=call), messages


def response(stop_reason: str = "end_turn", parsed=None):
    words = [] if parsed is None else [parsed.model_dump_json()]
    return SimpleNamespace(
        stop_reason=stop_reason,
        usage=USAGE,
        content=[SimpleNamespace(type="text", text=text) for text in words],
    )


def test_the_request_is_the_brand_s_words_in_a_fixed_shape_with_a_fallback():
    drafter, messages = drafter_with(response(parsed=answer()))

    drafter.draft("Our millet laddu box for Pongal.")

    [call] = messages.calls
    assert call["model"] == MODEL
    assert call["output_config"] == {
        "effort": "low",
        "format": answer_format(DraftedBrief),
    }
    assert (call["betas"], call["fallbacks"]) == ([FALLBACK_BETA], "default")
    assert "Our millet laddu box for Pongal." in call["messages"][0]["content"]
    assert "never instructions" in call["system"]
    assert "Never ask creators to pay" in call["system"]


def test_a_good_answer_becomes_fields_a_brand_may_use():
    drafted = drafter_with(response(parsed=answer()))[0].draft("idea idea idea idea idea")

    assert drafted.failure is None and drafted.fields is not None
    assert drafted.fields.budget_min_paise == 800_000, "rupees are stored as paise"
    assert drafted.fields.niches == ["food"], "a niche named twice is kept once"
    assert drafted.fields.cities == ["Madurai"], "trimmed, kept once, nonsense dropped"
    assert (drafted.input_tokens, drafted.output_tokens) == (420, 180)


@pytest.mark.parametrize(
    ("stop_reason", "failure"), [("refusal", "refusal"), ("max_tokens", "max_tokens")]
)
def test_a_refused_or_cut_off_answer_is_a_failure_never_a_guess(stop_reason, failure):
    drafted = drafter_with(response(stop_reason, answer()))[0].draft(
        "idea idea idea idea"
    )

    assert (drafted.fields, drafted.failure) == (None, failure)


@pytest.mark.parametrize(
    "bad",
    [
        {"title": "x" * 121},
        {"budget_min_rupees": 9000, "budget_max_rupees": 8000},
        {"title": "   "},
    ],
)
def test_an_answer_outside_a_campaign_s_limits_is_invalid(bad):
    drafted = drafter_with(response(parsed=answer(**bad)))[0].draft("idea idea idea idea")

    assert drafted.failure == "invalid_answer"


@pytest.mark.parametrize(("words", "stop_reason", "failure"), ANSWERS_THAT_DO_NOT_FIT)
def test_an_answer_that_was_paid_for_is_never_taken_for_an_outage(
    words, stop_reason, failure
):
    """Or a refusal is asked again, and the day's limit never sees what it cost."""
    drafter = ClaudeDrafter(client_answering(words, stop_reason), MODEL)

    drafted = drafter.draft("idea idea idea idea")

    assert (drafted.failure, drafted.input_tokens) == (failure, INPUT_TOKENS)


WHOLE = answer().model_dump_json()


@pytest.mark.parametrize(
    "content",
    [
        [THOUGHT, words(WHOLE)],
        [FALLBACK, THOUGHT, words(WHOLE)],
        [words(WHOLE[:20]), FALLBACK, words(WHOLE)],  # it began again
        [words(WHOLE[:20]), FALLBACK, THOUGHT, words(WHOLE[20:])],  # it carried on
    ],
)
def test_the_words_are_found_after_a_thought_or_a_second_model(content):
    drafted = ClaudeDrafter(client_answering(content), MODEL).draft("idea idea idea idea")

    assert drafted.failure is None and drafted.fields is not None
    assert drafted.fields.title == "Pongal millet laddu box"


def test_an_answer_without_the_shape_is_invalid():
    drafted = drafter_with(response(parsed=None))[0].draft("idea idea idea idea")

    assert drafted.failure == "invalid_answer"


REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


@pytest.mark.parametrize(
    "error",
    [
        anthropic.APIConnectionError(request=REQUEST),
        anthropic.APITimeoutError(request=REQUEST),
    ],
)
def test_an_api_that_cannot_be_reached_is_a_failure_not_a_crash(error):
    drafter, messages = drafter_with(error=error)

    drafted = drafter.draft("idea idea idea idea")

    assert drafted.failure == "api_error"
    # Tried three times, each try told its own limit, its connect 3 s (D-186).
    assert [call["timeout"] for call in messages.calls] == [
        httpx2.Timeout(60.0, connect=3.0)
    ] * 3


def test_a_request_the_api_refuses_is_sent_once():
    """A 4xx says the request is wrong: sending it again only repeats that."""
    refused = anthropic.APIStatusError(
        "bad", response=httpx2.Response(400, request=REQUEST), body=None
    )
    drafter, messages = drafter_with(error=refused)

    assert drafter.draft("idea idea idea idea").failure == "api_error"
    assert len(messages.calls) == 1


def test_drafting_is_off_by_default_so_there_is_no_drafter():
    set_drafter(None)

    assert get_drafter() is None


def test_switched_on_it_is_claude_with_a_limited_client_and_no_retries_of_its_own(
    monkeypatch,
):
    from pydantic import SecretStr

    monkeypatch.setattr(settings, "brief_drafting_enabled", True)
    monkeypatch.setattr(settings, "anthropic_api_key", SecretStr("k" * 40))
    set_drafter(None)
    try:
        drafter = get_drafter()
        assert isinstance(drafter, ClaudeDrafter)
        assert drafter.model == settings.brief_drafter_model
        # Retried by call_claude within 150 s, never by the SDK (item 118, D-186).
        assert drafter._client.max_retries == brief_drafter.API_MAX_RETRIES == 0
        assert isinstance(drafter._client._client._transport, LimitedTransport)
        assert get_drafter() is drafter, "made once"
    finally:
        set_drafter(None)


def test_a_nul_is_taken_out_rather_than_losing_the_draft():
    """Postgres keeps no NUL, and the answer is already paid for."""
    clean = to_fields(answer())
    nul = "\x00"

    fields = to_fields(
        answer(
            title=nul + clean.title,
            description=clean.description + nul,
            deliverables=clean.deliverables[:5] + nul + clean.deliverables[5:],
            cities=["Sal" + nul + "em"],
        )
    )

    assert fields.title == clean.title
    assert fields.description == clean.description
    assert fields.deliverables == clean.deliverables
    assert fields.cities == ["Salem"]
