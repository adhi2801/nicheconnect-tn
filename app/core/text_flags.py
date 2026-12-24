"""Warnings on free text one person sends another (item 60).

docs/standards/trust-and-safety.md section 4. Two scams start in text:

- **A request for money from a creator.** "Pay ₹2,000 registration to
  confirm your slot" is how fake brands work. A creator never pays to get a
  deal on this platform, so such text gets a warning beside it.
- **Contact details before a deal is agreed.** A phone number, an email, a
  UPI ID, a WhatsApp or Telegram link, or bank details pulls the
  conversation off the record, which is where scams happen. Flagged, not
  hidden (D-086).

- **Payment details in a creator's words on a deal** (D-246). Whoever takes
  over a creator's login cannot change the UPI ID brands are shown, so the
  way left is to write "pay me at x@upi" by hand. The brand is warned to
  check first. A PAN is not one: a creator gives it for tax, and no money
  can be sent to it.

Flags are **warnings, never blocks or rewrites**: the text is shown as sent,
with the flag next to it, and the person who wrote it sees the same flag
before anyone else does. The one rewrite here, `without_contact_details`,
is for text going into the matching index, which nobody reads (D-221). They
are worked out on every read, never stored, so a better rule applies to old
text too (backend.md section 2).

The line that matters is between a scam and ordinary business. "We pay
₹5,000 per reel" is a brand paying a creator, the whole point, and must not
be flagged; the money patterns look for **someone asking to be paid** a fee,
deposit or charge. Every pattern has tests with real wording, including the
ones that must not match.

**Every pattern reads a folded copy of the text** (D-228): Unicode NFKC, so
a full-width digit or `@` (U+FF10 to U+FF19, U+FF20) reads as ASCII, and
Tamil and Devanagari digits mapped to ASCII, since NFKC leaves those alone.
The patterns are
written once, in ASCII, and the warning and the cut read the same copy, so
nobody can step round both by changing how a digit is drawn.
"""

import re
import unicodedata
from collections.abc import Callable, Iterator, Sequence
from itertools import groupby
from typing import Literal

from pydantic import BaseModel, Field

TextFlag = Literal[
    "asks_for_money", "phone_number", "email", "upi_id", "messaging_link", "bank_details"
]
TEXT_FLAGS: tuple[str, ...] = (
    "asks_for_money",
    "phone_number",
    "email",
    "upi_id",
    "messaging_link",
    "bank_details",
)
CONTACT_FLAGS: tuple[str, ...] = (
    "phone_number",
    "email",
    "upi_id",
    "messaging_link",
    "bank_details",
)


def _fold(char: str) -> str:
    """One character as the patterns read it: NFKC, then every decimal digit
    of any script (Tamil, Malayalam, Telugu, Kannada, Devanagari, Bengali,
    Gujarati, Arabic-Indic and the rest, Unicode category Nd) as the ASCII
    digit it means, and an invisible format character (category Cf: a
    zero-width space or joiner, a word joiner, a byte-order mark, a soft
    hyphen) dropped, so none of them can split a number or an address."""
    if unicodedata.category(char) == "Cf":
        return ""
    folded = unicodedata.normalize("NFKC", char)
    return "".join(
        str(unicodedata.decimal(c)) if unicodedata.category(c) == "Nd" else c
        for c in folded
    )


def _normalised(text: str) -> tuple[str, Sequence[int]]:
    """The folded copy every pattern reads, and where each of its characters
    came from in `text`.

    Each character is folded on its own (`_fold`), so every character of the
    copy maps back to the one character it came from, and a cut can be made
    in the text as written (`_cut`); a dropped character maps to nothing,
    and a cut around it takes it too. Applied to the whole string, NFKC would
    also join a letter to a separate accent; that never makes an ASCII
    digit, `@` or dot, which is all a pattern here looks for. ASCII is
    already folded, so it is returned as it is.
    """
    if text.isascii():
        return text, range(len(text))
    pieces: list[str] = []
    origin: list[int] = []
    for index, char in enumerate(text):
        folded = _fold(char)
        pieces.append(folded)
        origin.extend([index] * len(folded))
    return "".join(pieces), origin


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

# --- phone numbers ---------------------------------------------------------
#
# Inside a group of digits, one space, dash or dot in any gap, as since
# D-090 ("987 654 3210", "98-76-54-32-10"). Between the two halves of five,
# and after a +91, anything that only pads: spaces, brackets, and one dash
# of any width (an en or em dash too), a dot or a comma (D-228: "98765 -
# 43210", "+91 (98765) 43210", "98765, 43210"). Only there: between groups
# of three, "Rates 700 - 800 - 1200" would read as a number. Possessive, so a
# long run of spaces cannot make the pattern try every way of splitting it.
_TIGHT = r"[\s.-]?"
_PADDING = r"[\s()]*+"
_DASHES = "\u2010-\u2015\u2212"  # hyphens, en and em dashes, minus
_WIDE = _PADDING + "[-.," + _DASHES + "]?" + _PADDING
_WIDE_NO_COMMA = _PADDING + "[-." + _DASHES + "]?" + _PADDING


# Five digits, with a tight gap allowed between any two: one half of a
# mobile. A constant, not a function of the length, since nothing else needs
# another length and a pattern built at import is out of the nightly
# mutation run's reach.
_FIVE_DIGITS = f"[0-9](?:{_TIGHT}[0-9]){{4}}"


# An Indian mobile: +91, 0091, 91 or a 0 in front, or nothing, then ten
# digits starting 6 to 9. Never inside a longer run of digits, so order and
# tracking numbers pass.
_MOBILE = (
    r"(?<![0-9])(?:\(?(?:\+|00)?91\)?"
    + _WIDE
    + r"|0)?(?=[6-9])"
    + _FIVE_DIGITS
    + _WIDE
    + _FIVE_DIGITS
    + r"(?![0-9])"
)
# An Indian landline ("044 2345 6789", "0452-2345678", "+91 44 2345 6789"):
# a 0 or +91, a trunk (STD) code of two to four digits that starts 1 to 8,
# and a subscriber number starting 2 to 9. A comma may follow a +91, as in a
# mobile, but never joins a code to its number: "rooms 0452, 2345678" is a list.
# The national numbering plan
# makes code and number ten digits together, so a 0 and nine digits, which
# many order numbers are, is not one. Flagged as `phone_number`, not a flag
# of its own (D-228): to the person reading, a landline is a phone number,
# and a new value would be one more that every client must learn.
_LANDLINE = (
    r"(?<![0-9])(?:\(?0|\(?(?:\+|00)91\)?" + _WIDE + r")(?:"
    + "|".join(
        f"[1-8][0-9]{{{code - 1}}}\\)?{_WIDE_NO_COMMA}[2-9](?:{_TIGHT}[0-9]){{{9 - code}}}"
        for code in (2, 3, 4)
    )
    + r")(?![0-9])"
)  # fmt: skip
_PHONE = re.compile(_MOBILE + "|" + _LANDLINE)

# A mobile number spelled out, in English or Tamil words ("nine eight seven
# six five four three two one zero", "ஒன்பது எட்டு ..."), with "double" and
# "triple" as people say them. Flagged only when the whole run of digit
# words reads as a mobile number, ten digits from 6 to 9 with an optional 91
# or 0: ordinary prose never holds a run like that, so it does not flag
# "one reel, two stories and three posts".
_SPOKEN_DIGITS = (
    "zero oh poojiyam பூஜ்ஜியம் பூஜ்யம் சுழியம் ஜீரோ",
    "one onnu ஒன்று ஒண்ணு ஒன்னு",
    "two rendu இரண்டு ரெண்டு",
    "three moonu மூன்று மூணு",
    "four naalu நான்கு நாலு",
    "five anju ஐந்து அஞ்சு",
    "six aaru ஆறு",
    "seven ezhu ஏழு",
    "eight ettu எட்டு",
    "nine onbadhu ombadhu ஒன்பது ஒம்பது",
)
_DIGIT_WORDS = tuple("|".join(words.split()) for words in _SPOKEN_DIGITS)
_SPOKEN = r"(?:(?:double|triple)\s+)?(?:" + "|".join(_DIGIT_WORDS) + ")"
_SPOKEN_RUN = re.compile(
    rf"(?<!\w){_SPOKEN}(?:[\s,.-]+{_SPOKEN}){{4,}}(?!\w)", re.IGNORECASE
)
# One word of a run, with the digit it stands for named by its group (`d0`
# to `d9`), so the run is read back by the regex that found it, in any case
# it was written in.
_SPOKEN_WORD = re.compile(
    r"(?:(?P<double>double)|(?P<triple>triple))?\s*(?:"
    + "|".join(f"(?P<d{digit}>{words})" for digit, words in enumerate(_DIGIT_WORDS))
    + r")(?!\w)",
    re.IGNORECASE,
)
_SPOKEN_MOBILE = re.compile(r"(?:91|0)?[6-9][0-9]{9}")

# --- emails and UPI IDs ----------------------------------------------------
#
# An address ends where its ASCII ends, never at `\b`: a Tamil letter is a
# word character, so "priya@okaxisக்கு" had no word boundary after the
# handle and went unseen (D-228). An @ or a dot may be written out:
# "priya [at] gmail [dot] com", "priya(at)gmail(dot)com". Written as plain
# words, "priya at gmail dot com" counts only with a mail provider's name
# after the "at" ("at the rate", as many say @ aloud, too), so "meet at the
# shop" and "shop at amazon dot in" stay prose.
_AT_HIDDEN = r"[\[({<]\s*(?:at|@)\s*[\])}>]"
_DOT_HIDDEN = r"[\[({<]\s*(?:dot|\.)\s*[\])}>]"
_AT = rf"(?:@|\s*{_AT_HIDDEN}\s*)"
_DOT = rf"(?:\.|\s*{_DOT_HIDDEN}\s*|\s+dot\s+)"
_MAIL_PROVIDERS = (
    r"(?:gmail|googlemail|yahoo|ymail|rediffmail|hotmail|outlook|live|icloud|"
    r"protonmail|proton|zoho|zohomail|aol)"
)
_EMAIL = re.compile(
    # Each address is read from the start of its run only, never from
    # inside it (the lookbehind, and `++`, which never gives back): from
    # every dot of "a.a.a..." the search would otherwise rescan to the end,
    # quadratic on a crafted description (review of 12 December 2026).
    rf"(?<![\w.+-])[\w.+-]++{_AT}[a-z0-9-]+(?:{_DOT}[a-z0-9-]+)+(?![a-z0-9_-])"
    rf"|(?<![\w.+-])[\w.+-]++\s+at(?:\s+the\s+rate(?:\s+of)?)?\s+{_MAIL_PROVIDERS}"
    rf"(?:{_DOT}(?:com|co|in|net|org))+(?![a-z0-9_-])",
    re.IGNORECASE,
)
# A UPI ID: name@handle (okaxis, ybl). An email looks the same up to its dot,
# so emails are taken out of the text before this is searched.
_UPI = re.compile(
    r"(?<![\w.-])[\w.-]{2,}+@[a-z][a-z0-9]{1,63}(?![a-z0-9_])", re.IGNORECASE
)
_MESSAGING = re.compile(
    r"\b(?:wa\.me|api\.whatsapp\.com|chat\.whatsapp\.com|t\.me|telegram\.me|"
    r"whats\s?app\s+(?:me|us|number|no)|telegram\s+(?:me|us|id))\b",
    re.IGNORECASE,
)

# --- bank details (constraint 2 names them; D-228) --------------------------
#
# A bank account number is nine to eighteen digits, which is also what an
# order or tracking number looks like, so it counts only after a word that
# says it is one ("A/c no: 1234 5678 9012", "SBI account 12345678901").
# Only the number is taken, never the word.
_BANK_ACCOUNT = re.compile(
    r"\b(?:a\s?/\s?c|acc(?:ount|t)?|bank)(?![a-z])[^0-9\n]{0,25}?"
    r"(?P<number>[0-9](?:[\s-]?[0-9]){8,17})(?![0-9])",
    re.IGNORECASE,
)
# An IFSC code: four letters, a 0, six letters or digits (SBIN0001234), in
# capitals as banks print it, or in any case when the last six are digits;
# "amma0sweets" is a name. A PAN: five capitals, four digits, a capital
# (ABCDE1234F). Neither inside a longer word, so a GSTIN, which is a state
# code, a PAN and three more (33ABCDE1234F1Z5), is not read as a PAN: it is
# a business's public tax number, printed on every invoice, and a brand
# showing it helps a creator check the brand is real.
_IFSC = re.compile(
    r"(?<![A-Za-z0-9])(?:[A-Z]{4}0[A-Z0-9]{6}|[A-Za-z]{4}0[0-9]{6})(?![A-Za-z0-9])"
)
_PAN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{5}[0-9]{4}[A-Z](?![A-Za-z0-9])")

Spans = Callable[[str], Iterator[tuple[int, int]]]


def _spans_of(pattern: re.Pattern[str], group: int | str = 0) -> Spans:
    """Where `pattern` (or one named part of it) is found, as spans."""

    def spans(text: str) -> Iterator[tuple[int, int]]:
        return (match.span(group) for match in pattern.finditer(text))

    return spans


def _spoken_digits(run: str) -> str:
    """The digits a run of digit words stands for: "double nine one" is "991".

    The last group a word matched is its digit's (`d9` for "nine"), never
    `double` or `triple`, which come before it.
    """
    return "".join(
        str(word.lastgroup)[1] * (2 if word["double"] else 3 if word["triple"] else 1)
        for word in _SPOKEN_WORD.finditer(run)
    )


def _spoken_mobiles(text: str) -> Iterator[tuple[int, int]]:
    """Each run of digit words that reads as a mobile number."""
    for match in _SPOKEN_RUN.finditer(text):
        if _SPOKEN_MOBILE.fullmatch(_spoken_digits(match.group())):
            yield match.span()


def _phones(text: str) -> Iterator[tuple[int, int]]:
    yield from _spans_of(_PHONE)(text)
    yield from _spoken_mobiles(text)


def _bank_details(text: str) -> Iterator[tuple[int, int]]:
    yield from _spans_of(_BANK_ACCOUNT, "number")(text)
    yield from _spans_of(_IFSC)(text)
    yield from _spans_of(_PAN)(text)


def _upi_ids_outside_emails(text: str) -> Iterator[tuple[int, int]]:
    """UPI IDs in `text` with its emails blanked out, each to as many spaces
    as it is long, so a span found here is a span of `text` too."""
    return _spans_of(_UPI)(_EMAIL.sub(lambda email: " " * len(email[0]), text))


_CONTACT_CHECKS: tuple[tuple[TextFlag, Spans], ...] = (
    ("phone_number", _phones),
    ("email", _spans_of(_EMAIL)),
    ("upi_id", _upi_ids_outside_emails),
    ("messaging_link", _spans_of(_MESSAGING)),
    ("bank_details", _bank_details),
)


def _payable_accounts(text: str) -> Iterator[tuple[int, int]]:
    yield from _spans_of(_BANK_ACCOUNT, "number")(text)
    yield from _spans_of(_IFSC)(text)


_PAYMENT_CHECKS: tuple[tuple[TextFlag, Spans], ...] = (
    ("upi_id", _upi_ids_outside_emails),
    ("bank_details", _payable_accounts),
)


def flags_in(
    text: str | None, *, money: bool, contact: bool, payment: bool = False
) -> list[TextFlag]:
    """The flags this text raises, in a fixed order.

    `money`: the reader is a creator, who must never be asked to pay.
    `contact`: no deal is agreed yet, so contact details would take the
    talk off the record. Bank details count among them: once a deal is
    agreed, the brand needs them to pay the creator.
    `payment`: the reader is a brand that owes the writer, so where to send
    money, written by hand, is worth checking first (D-246).
    """
    if not text:
        return []
    folded = _normalised(text)[0]
    found: list[TextFlag] = []
    if money and _ASKS_FOR_MONEY.search(folded):
        found.append("asks_for_money")
    # Contact's checks hold every payment one, so never both.
    checks = _CONTACT_CHECKS if contact else _PAYMENT_CHECKS if payment else ()
    found.extend(flag for flag, spans in checks if next(spans(folded), None) is not None)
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
    r"(?:\s*[:=-]\s*\S+|\s*@\S+)?"
    # A Telegram handle is a way to message someone off the record, as a
    # link is ("telegram @priyaeats", "TG: @priyaeats"; review of 12
    # December 2026).
    r"|\b(?:telegram|tg)\s*+[:=-]?\s*+@[\w.]+",
    re.IGNORECASE,
)
# An Instagram or YouTube handle or link ("insta @priya_eats",
# "instagram.com/priya_eats", "youtube.com/@priya", "yt: @priya"). Cut from
# the index only, and never flagged (D-228): pointing a brand to your work
# is what a creator is here for, but a handle names the person, which is
# why `handle` itself is kept out of the index. A phrase needs the @, so
# "Instagram: 12k followers" keeps its number.
_SOCIAL_WHOLE = re.compile(
    r"(?:https?://)?(?:www\.|m\.)?"
    r"\b(?:instagram\.com|instagr\.am|youtube\.com|youtu\.be)/\S*"
    r"|\b(?:insta(?:gram)?|ig|yt|you\s?tube)\s*+(?:handle|id|channel|page)?"
    # A count written after an @ ("insta @10k followers") is not a handle,
    # and is kept for matching.
    r"\s*+[:=-]?\s*+@(?![0-9][0-9.]*[km]?\b)[\w.]+",
    re.IGNORECASE,
)


def _every_contact_detail(text: str) -> Iterator[tuple[int, int]]:
    """Every place a contact detail or social handle is, all found on the
    same folded copy before anything is cut, so one cut of their union takes
    each whole. Cut one pattern after another, an email or UPI cut took the
    half of a number touching its @ and left the rest, no longer a number,
    in the index ("pay 98765 43210@ybl"; review of 12 December 2026)."""
    yield from _spans_of(_EMAIL)(text)
    yield from _upi_ids_outside_emails(text)
    yield from _phones(text)
    yield from _spans_of(_MESSAGING_WHOLE)(text)
    yield from _bank_details(text)
    yield from _spans_of(_SOCIAL_WHOLE)(text)


def _cut(spans: Spans, text: str) -> str:
    """`text` with each place `spans` finds in its folded copy made one space.

    The spans are found in the folded copy and cut from the text as
    written, through the map `_normalised` keeps, so everything left is
    exactly as typed: clean text comes back byte for byte, and its stored
    hash still matches. Places that touch or overlap become one space.
    """
    folded, origin = _normalised(text)
    removed = [False] * len(text)
    for start, end in spans(folded):
        first, last = origin[start], origin[end - 1]
        removed[first : last + 1] = [True] * (last + 1 - first)
    pieces = []
    for gone, run in groupby(range(len(text)), key=removed.__getitem__):
        indices = list(run)
        pieces.append(" " if gone else text[indices[0] : indices[-1] + 1])
    return "".join(pieces)


def without_contact_details(text: str) -> str:
    """The text with every contact detail `flags_in` would flag cut out, and
    every Instagram or YouTube handle.

    For text that goes into a shared index, never for text a person reads:
    there the rule is a warning, never a rewrite (D-086). An embedding can
    be turned back into roughly its text, so a phone number in a bio would
    otherwise sit in the matching index (CLAUDE.md constraint 2; D-221).
    The flags' own patterns on the same folded copy, so whatever is flagged
    is also what is cut; a messaging link is cut whole, handle and all
    (`_MESSAGING_WHOLE`); a social handle is cut though never flagged
    (`_SOCIAL_WHOLE`, D-228).

    Each cut leaves a space, so the words on either side stay apart. One
    pass is not enough: cutting a phone number out of "priya@oksbi98765
    43210_" joins "priya@oksbi" to the text after it into a new UPI ID. So
    the passes repeat until nothing changes. A pass that changes the text
    turns a run of characters into one space and adds nothing else, so it
    either removes a character that is not a space or shortens the text;
    neither can happen for ever, and the loop always ends.
    """
    while True:
        cut = _cut(_every_contact_detail, text)
        if cut == text:
            return cut
        text = cut


class FieldFlag(BaseModel):
    """One warning on one field, for the app to show beside that text."""

    field: str
    flag: TextFlag = Field(
        description=(
            "asks_for_money: someone is asked to pay a fee or deposit, which never "
            "happens here; phone_number, email, upi_id, messaging_link, bank_details "
            "(a bank account number, an IFSC code or a PAN): contact details before a "
            "deal is agreed. In a creator's words on an agreed deal, upi_id and "
            "bank_details (an account number or an IFSC code) mean payment details "
            "written by hand: confirm them with the creator before paying, and not "
            "only by phone, since whoever took over their number would answer. Clients "
            "must tolerate new values"
        )
    )


def field_flags(
    fields: dict[str, str | None], *, money: bool, contact: bool, payment: bool = False
) -> list[FieldFlag]:
    """Every flag on every field given, field by field in the order given."""
    return [
        FieldFlag(field=name, flag=flag)
        for name, text in fields.items()
        for flag in flags_in(text, money=money, contact=contact, payment=payment)
    ]
