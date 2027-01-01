"""Request and response shapes for paying a creator by UPI (D-085, D-266)."""

import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_core import PydanticCustomError

from app.core.taxonomy import CURRENCY
from app.modules.payment_status.upi_models import (
    NOTICE_VERSION_MAX_LENGTH,
    PHONE_IN_NAME,
    UPI_ID_MAX_LENGTH,
    UPI_ID_PATTERN,
)

UnavailableReason = Literal["no_upi_id", "above_upi_limit", "check_where_to_pay"]

UPI_ID_FIELD = Field(
    max_length=UPI_ID_MAX_LENGTH,
    description=(
        "name@handle, as your UPI app shows it. Not one with "
        "a phone number in it: most UPI apps let you create one with a "
        "name instead."
    ),
    examples=["meena.cooks@okhdfcbank"],
)


def a_real_upi_id(value: str) -> str:
    """The UPI ID in its one stored spelling, or a validation error saying why not.

    Shared by setting an ID and by asking for the code to set it (item 82),
    so the code is bound to exactly the spelling that will be stored.
    """
    value = value.lower()
    if not re.fullmatch(UPI_ID_PATTERN, value):
        raise PydanticCustomError(
            "upi_id_format", "Enter your UPI ID as it appears in your UPI app"
        )
    if re.search(PHONE_IN_NAME, value.split("@", 1)[0]):
        raise PydanticCustomError(
            "upi_id_reveals_phone",
            "This UPI ID looks like it has a phone number in it, which brands "
            "would see. Most UPI apps let you add one with a name: open the page "
            "that lists your UPI IDs. If yours does not, use an ID from another "
            "UPI app, or ask the brand to pay by bank transfer.",
        )
    return value


class UpiSet(BaseModel):
    """A creator gives their UPI ID, having read the notice."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    upi_id: Annotated[str, UPI_ID_FIELD]
    consent: Literal[True] = Field(
        description="Must be true: you agree to the notice you were shown"
    )
    notice_version: Annotated[
        str,
        Field(
            min_length=1,
            max_length=NOTICE_VERSION_MAX_LENGTH,
            description="The version of the notice you were shown",
        ),
    ]

    @field_validator("upi_id")
    @classmethod
    def upi_id_is_real(cls, value: str) -> str:
        return a_real_upi_id(value)


class UpiWaitingRead(BaseModel):
    """A new UPI ID that brands do not see yet (item 82)."""

    upi_id: str
    consented_at: datetime
    notice_version: str
    usable_at: datetime = Field(
        description=(
            "When brands start to see it, 24 hours after you set it. Until "
            "then they see the ID above, or none. Cancel it before then with "
            "`DELETE /api/v1/creators/me/upi/waiting` if it was not you."
        )
    )


class UpiRead(BaseModel):
    """The creator's own UPI ID, the consent it was given under, and any new one waiting.

    The first four fields are the ID brands are shown now, all null when
    there is none. `waiting` is a new ID not yet shown, or null.
    """

    upi_id: str | None
    consented_at: datetime | None
    notice_version: str | None
    updated_at: datetime | None = Field(
        description="When brands began to be shown this ID"
    )
    waiting: UpiWaitingRead | None


class PayDetailsRead(BaseModel):
    """What the brand needs to pay the creator directly, by UPI.

    Draw `qr_text` as a QR code for the brand to scan with the scanner inside
    its own UPI app, not the phone's camera, which opens it as a link. Offer to
    copy the UPI ID and the amount for a brand paying from the phone it is
    reading on. Never make it a link or a button: UPI apps must refuse a link
    that pays a person. The brand checks the name the app shows (the bank's,
    not ours) and approves with its PIN. NicheConnect TN never receives the money. `qr_text` is
    null when the creator has added no UPI ID, or when the amount is above
    what UPI allows between people in a day, and `unavailable_reason` says
    which: pay by bank transfer instead, once the creator has confirmed the
    bank details in a way that does not rest on their phone number alone.
    Whoever takes over a number can send details from it.
    """

    payee_name: str = Field(description="The creator's display name")
    upi_id: str | None
    amount_paise: int
    currency: Literal["INR"] = CURRENCY
    qr_text: str | None = Field(
        description=(
            "The text of a QR code to scan from the screen. Not a link to open, "
            "nor a picture to save or share: UPI apps cap a shared one at Rs 2,000"
        )
    )
    unavailable_reason: UnavailableReason | None
    upi_id_set_at: datetime | None = Field(
        description="When the creator last set their UPI ID"
    )
    upi_id_changed_recently: bool = Field(
        description=(
            "True when the UPI ID was set in the last 24 hours. Worth confirming "
            "with the creator before paying: a changed ID is how payment fraud "
            "usually starts."
        )
    )
    paying_again: bool = Field(
        description=(
            "True when the brand marked this sent and the creator says it never "
            "came. First check in the bank app that the earlier payment failed or "
            "came back: one still pending can arrive, and both would be paid"
        )
    )
    upi_id_changed_since_first_sent: bool = Field(
        description=(
            "True when paying again and the UPI ID is newer than the first payment, "
            "or there is none. Check with the creator on a contact the brand already had, "
            "never one given in a note. The ID is held back until you ask again with "
            "`details_checked`; `sent-again` asks too"
        )
    )
    counterparty_sign_in_unconfirmed: bool = Field(
        description=(
            "True while the creator's account is signed in somewhere we have not "
            "confirmed is its owner, as on the deal itself. The UPI ID here is "
            "the one already in effect, which such a sign-in cannot change: pay "
            "only to it, never to details sent another way"
        )
    )
