"""Request and response shapes for alerts in a browser (E1, D-254)."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.literals import ensure_same_values
from app.core.web_push import MAX_ENDPOINT_LENGTH
from app.modules.auth.models.push_subscription import PUSH_BROWSERS

PushBrowser = Literal["chrome", "safari", "firefox", "edge", "other"]
ensure_same_values("PushBrowser", PushBrowser, PUSH_BROWSERS)

_KEY = r"^[A-Za-z0-9_-]+={0,2}$"


class PushKeys(BaseModel):
    """`subscription.toJSON().keys`, as the browser gives it."""

    model_config = ConfigDict(extra="forbid")

    p256dh: Annotated[str, Field(min_length=80, max_length=100, pattern=_KEY)]
    auth: Annotated[str, Field(min_length=16, max_length=32, pattern=_KEY)]


class BrowserTurnOn(BaseModel):
    """Alert this browser, or refresh it. Send on every visit once it is on."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    endpoint: Annotated[
        str,
        Field(
            min_length=12,
            max_length=MAX_ENDPOINT_LENGTH,
            description=(
                "`subscription.endpoint`. Sent in the body, never a URL, so it "
                "reaches no log. Only the push services of Chrome, Safari, "
                "Firefox and Edge are accepted"
            ),
            examples=["https://fcm.googleapis.com/fcm/send/example"],
        ),
    ]
    keys: PushKeys
    browser: PushBrowser = Field(description="Which browser this is, to show it by name")


class BrowserRead(BaseModel):
    """A browser alerts are on in. Its address and keys are never returned."""

    id: uuid.UUID = Field(description="Keep it to turn this browser off later")
    browser: PushBrowser
    last_seen_at: datetime
    created_at: datetime


class BrowserAlertsRead(BaseModel):
    """What a browser needs to turn alerts on, and where they are on now."""

    public_key: str | None = Field(
        description=(
            "Our public key, for `applicationServerKey`. Null while browser "
            "alerts are switched off: do not ask for permission"
        )
    )
    browsers: list[BrowserRead] = Field(
        description="At most 10, the most recently seen first"
    )
