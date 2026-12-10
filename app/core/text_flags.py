"""Warnings on free text one person sends another (item 60).

docs/standards/trust-and-safety.md section 4. Two scams start in text:

- **A request for money from a creator.** "Pay ₹2,000 registration to
  confirm your slot" is how fake brands work. A creator never pays to get a
  deal on this platform, so such text gets a warning beside it.
- **Contact details before a deal is agreed.** A phone number, an email, a
  UPI ID or a WhatsApp or Telegram link pulls the conversation off the
  record, which is where scams happen. Flagged, not hidden (D-086).

Flags are **warnings, never blocks or rewrites**: the text is shown as sent,
with the flag next to it, and the person who wrote it sees the same flag
before anyone else does. The one rewrite here, `without_contact_details`,
is for text going into the matching index, which nobody reads (D-221). They are worked out on every read, never stored, so
a better rule applies to old text too (backend.md section 2).

The line that matters is between a scam and ordinary business. "We pay
₹5,000 per reel" is a brand paying a creator, the whole point, and must not
be flagged; the money patterns look for **someone asking to be paid** a fee,
deposit or charge. Every pattern has tests with real wording, including the
ones that must not match.
"""

import re
from typing import Literal

from pydantic import BaseModel, Field

TextFlag = Literal["asks_for_money", "phone_number", "email", "upi_id", "messaging_link"]
TEXT_FLAGS: tuple[str, ...] = (
    "asks_for_money",
    "phone_number",
    "email",
    "upi_id",
    "messaging_link",
)
CONTACT_FLAGS: tuple[str, ...] = ("phone_number", "email", "upi_id", "messaging_link")

_MONEY = r"(?:₹|rs\.?|inr|rupees?)\s*\d"
_ASKS_FOR_MONEY = re.compile(
    "|".join(
        (
            r"\bregistration\s+(?:fee|charge|charges|amount|cost)",
            r"\b(?:security|refundable|caution|booking)\s+(?:deposit|amount)",
            r"\b(?:processing|joining|onboarding|verification|listing|membership|"
            r"enrol?ment|activation|application)\s+(?:fee|fees|charge|charges)",
            r"\bpay\s+(?:the\s+)?(?:shipping|courier|delivery|handling)\s+(?:fee|charge|charges|cost)",
            r"\b(?:shipping|courier|delivery|handling)\s+(?:fee|charge|charges)\s+of\s+"
            + _MONEY,
            r"\bpay\s+(?:us\s+)?(?:first|upfront|up\s+front|in\s+advance)\b",
            r"\b(?:send|transfer)\s+" + _MONEY,
            r"\bpay\s+" + _MONEY + r"[\d,]*\s+(?:to|for)\s+(?:register|join|confirm|book|"
            r"secure|activate|verify|unlock|get)",
            r"\brefund(?:ed|able)?\s+(?:after|once|when)\b",
        )
    ),
    re.IGNORECASE,
)
# An Indian mobile: +91, 91 or a 0 in front, or nothing, and one space, dash
# or dot allowed in any gap. Property tests found that only 5+5 and unbroken
# digits were caught; "987 654 3210" and "09876543210" went unflagged (D-090).
# Never inside a longer run of digits, so order and tracking numbers pass.
_PHONE = re.compile(r"(?<!\d)(?:\+?91[\s.-]?|0)?[6-9](?:[\s.-]?\d){9}(?!\d)")
_EMAIL = re.compile(r"\b[\w.+-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+\b", re.IGNORECASE)
# A UPI ID: name@handle (okaxis, ybl). An email looks the same up to its dot,
# so emails are taken out of the text before this is searched.
_UPI = re.compile(r"\b[\w.-]{2,}@[a-z][a-z0-9]{1,63}\b", re.IGNORECASE)
_MESSAGING = re.compile(
    r"\b(?:wa\.me|api\.whatsapp\.com|chat\.whatsapp\.com|t\.me|telegram\.me|"
    r"whats\s?app\s+(?:me|us|number|no)|telegram\s+(?:me|us|id))\b",
    re.IGNORECASE,
)


def flags_in(text: str | None, *, money: bool, contact: bool) -> list[TextFlag]:
    """The flags this text raises, in a fixed order.

    `money`: the reader is a creator, who must never be asked to pay.
    `contact`: no deal is agreed yet, so contact details would take the
    talk off the record.
    """
    if not text:
        return []
    found: list[TextFlag] = []
    if money and _ASKS_FOR_MONEY.search(text):
        found.append("asks_for_money")
    if contact:
        if _PHONE.search(text):
            found.append("phone_number")
        if _EMAIL.search(text):
            found.append("email")
        if _UPI.search(_EMAIL.sub(" ", text)):
            found.append("upi_id")
        if _MESSAGING.search(text):
            found.append("messaging_link")
    return found


# What the messaging flag finds is where a contact detail starts, not all of
# it: "t.me/ammasweets" is flagged on "t.me", but the handle after it is the
# detail. So the cut takes a link whole, to the next space, and a phrase
# ("telegram id: ammasweets", "whatsapp me @ammasweets") with the handle
# after it. Wider than the flag on purpose, and used only for the cut.
_MESSAGING_WHOLE = re.compile(
    r"(?:https?://)?(?:www\.)?"
    r"\b(?:wa\.me|api\.whatsapp\.com|chat\.whatsapp\.com|t\.me|telegram\.me)\b\S*"
    r"|\b(?:whats\s?app\s+(?:me|us|number|no)|telegram\s+(?:me|us|id))\b"
    r"(?:\s*[:=-]\s*\S+|\s*@\S+)?",
    re.IGNORECASE,
)

# The order matters: an email is cut before the UPI pattern runs, for the
# reason `flags_in` takes emails out first.
_CONTACT_PATTERNS = (_EMAIL, _UPI, _PHONE, _MESSAGING_WHOLE)


def without_contact_details(text: str) -> str:
    """The text with every contact detail `flags_in` would flag cut out.

    For text that goes into a shared index, never for text a person reads:
    there the rule is a warning, never a rewrite (D-086). An embedding can
    be turned back into roughly its text, so a phone number in a bio would
    otherwise sit in the matching index (CLAUDE.md constraint 2; D-221).
    The flags' own patterns, so whatever is flagged is also what is cut;
    a messaging link is cut whole, handle and all (`_MESSAGING_WHOLE`).

    Each cut leaves a space, so the words on either side stay apart. One
    pass is not enough: cutting a phone number out of "priya@oksbi98765
    43210_" joins "priya@oksbi" to the text after it into a new UPI ID. So
    the passes repeat until nothing changes. Each change replaces at least
    two characters with one space, so the text shortens every round and the
    loop always ends.
    """
    while True:
        cut = text
        for pattern in _CONTACT_PATTERNS:
            cut = pattern.sub(" ", cut)
        if cut == text:
            return cut
        text = cut


class FieldFlag(BaseModel):
    """One warning on one field, for the app to show beside that text."""

    field: str
    flag: TextFlag = Field(
        description=(
            "asks_for_money: someone is asked to pay a fee or deposit, which never "
            "happens here; phone_number, email, upi_id, messaging_link: contact "
            "details before a deal is agreed. Clients must tolerate new values"
        )
    )


def field_flags(
    fields: dict[str, str | None], *, money: bool, contact: bool
) -> list[FieldFlag]:
    """Every flag on every field given, field by field in the order given."""
    return [
        FieldFlag(field=name, flag=flag)
        for name, text in fields.items()
        for flag in flags_in(text, money=money, contact=contact)
    ]
