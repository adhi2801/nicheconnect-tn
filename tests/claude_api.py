"""The real Anthropic SDK over a made-up network, for what a fake client cannot show.

Only the SDK's own answers show what the callers see when one does not fit, or
when a model thought first or handed over to another.
"""

import anthropic
import httpx2

INPUT_TOKENS = 3400


# What a model that thinks sends before its words, and where a second one took over.
THOUGHT = {"type": "thinking", "thinking": "", "signature": "x"}
FALLBACK = {
    "type": "fallback",
    "from": {"model": "claude-opus-5-5"},
    "to": {"model": "claude-opus-5"},
}


def words(text: str) -> dict:
    return {"type": "text", "text": text}


def client_answering(
    text: str | list[dict], stop_reason: str = "end_turn"
) -> anthropic.Anthropic:
    """A client whose every request is answered with these words, or these blocks of
    content. Calls nobody."""
    content = [words(text)] if isinstance(text, str) else text

    def answer(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={
                "id": "msg_test",
                "type": "message",
                "role": "assistant",
                "model": "claude-opus-5-5",
                "content": content,
                "stop_reason": stop_reason,
                "stop_sequence": None,
                "usage": {"input_tokens": INPUT_TOKENS, "output_tokens": 900},
            },
        )

    return anthropic.Anthropic(
        api_key="not-a-key",
        max_retries=0,
        http_client=httpx2.Client(transport=httpx2.MockTransport(answer)),
    )


# Words that never fit a shape, why they stopped, and the failure they are.
ANSWERS_THAT_DO_NOT_FIT = [
    ('{"title": "Pongal mil', "max_tokens", "max_tokens"),
    ("I can't help with that.", "refusal", "refusal"),
    ('{"something": "else"}', "end_turn", "invalid_answer"),
]
