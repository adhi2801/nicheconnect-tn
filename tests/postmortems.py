"""What a postmortem must hold (item 148, D-185, D-262).

`faults(text)` reads one postmortem and says, in plain words, everything it
misses. The headings, the header's lines and the words that must not be left
behind are read from `docs/POSTMORTEM_TEMPLATE.md` itself, so the template
and the check cannot drift apart. `tests/test_postmortems.py` runs it over
every postmortem in `docs/reports/`, and over samples broken on purpose.

What no test can judge, the review does: whether a cause is the real one,
whether a person is blamed in kinder words, and whether a user is named.
"""

import re
from collections import Counter
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from pathlib import Path

from app.core.text_flags import flags_in

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "docs" / "reports"
TEMPLATE = ROOT / "docs" / "POSTMORTEM_TEMPLATE.md"
ITEM_LISTS = (
    ROOT / "docs" / "BACKEND_COMPLETE.md",
    ROOT / "docs" / "FRONTEND_COMPLETE.md",
)

# How long after its review each kind of action may take (D-185 point 5).
WEEKS = {"Cause fix": 4, "Other": 8}
ACTION_COLUMNS = ("Action", "Kind", "Item", "Due", "Owner")
FOUNDERS = ("Adhi", "Erode Harish")
STATUSES = ("Draft", "Reviewed")
UNSAID = {"tbd", "tbc", "todo"}
TIMELINE = "Timeline (Tamil Nadu time)"
# A report with this many of the template's headings is a postmortem,
# whatever it calls itself.
TELLING_HEADINGS = 4

TITLE = re.compile(r"^# Postmortem: *\S", re.MULTILINE)
CALLED_ONE = re.compile(r"#\s*post[\s_-]?mortem\b", re.IGNORECASE)
NAMED_ONE = re.compile(
    r"(?:\d{4}-\d{2}-\d{2}[-_ ])?post[-_ ]?mortem[-_ .]", re.IGNORECASE
)
TEXT_ENDINGS = (".md", ".markdown", ".txt")
FIRST_HEADING = re.compile(r"^#+\s.*$", re.MULTILINE)
HEADING = re.compile(r"^## (\S.*)$", re.MULTILINE)
ACTIONS_ELSEWHERE = re.compile(
    r"^#{3,6} +(?:(?:more|other|further|follow-?up) +)?actions?:? *$"
    r"|^#{3,6} +follow-?ups?:? *$|^\*\*Actions?:\*\*.*$|^\| *Action *\|.*$",
    re.MULTILINE | re.IGNORECASE,
)
FIELD = re.compile(r"^\*\*([^*:]+):\*\*(.*)$", re.MULTILINE)
SIGNED = re.compile(r"\s*(.+?), (\d{4}-\d{2}-\d{2})\b", re.ASCII)
SPAN = re.compile(
    r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}) to (\d{4}-\d{2}-\d{2} \d{2}:\d{2})", re.ASCII
)
DAY = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)
PLACEHOLDER = re.compile(r"<[^>\n]+>")
FENCE = re.compile(
    r"^ {0,3}(`{3,}|~{3,})[^`\n]*\n.*?(?:^ {0,3}\1[`~]*[ \t]*$|\Z)",
    re.MULTILINE | re.DOTALL,
)
COMMENT = re.compile(r"(?<!`)<!--.*?(?:-->|\Z)", re.DOTALL)
CELL_EDGE = re.compile(r"(?<!\\)\|")
DIVIDER = re.compile(r"\|(?:\s*:?-+:?\s*\|)+")

# What the product's own patterns leave to be read here: a mobile number
# split by a line or an underscore, and another country's.
SPLIT_MOBILE = re.compile(r"(?<!\d)[6-9]\d{4}[\s_]{1,3}\d{5}(?!\d)")
FOREIGN_NUMBER = re.compile(r"(?<![\w+])\+\d(?:[ ().-]{0,2}\d){8,14}(?!\d)")
ACCOUNT_ID = re.compile(
    r"(?<![0-9a-f])" + r"[^0-9a-z]?".join(rf"[0-9a-f]{{{n}}}" for n in (8, 4, 4, 4, 12))
    + r"(?![0-9a-f])",
    re.IGNORECASE,
)  # fmt: skip
# Not personal: where CERT-In and we take reports, an image's digest and the
# version of a workflow's action.
IMPERSONAL = re.compile(
    r"(?<![\w.-])[\w.-]++@cert-in\.org\.in\b|\bsecurity@[\w-]+\.[\w.-]+"
    r"|@sha256:[0-9a-f]{64}\b|(?<![\w./-])[\w.-]++/[\w./-]++@v?\d{1,3}(?!\d)[\w.]*"
)
REVIEW_CHANGED = re.compile(r"What the review changed:[\s*\"'`-]*\w")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def template() -> str:
    """The part of the template that is copied: everything below its line."""
    return read(TEMPLATE).split("\n---\n", 1)[1]


def items() -> set[str]:
    """Every item number in the two lists: "148" is the backend's, "F12" the
    frontend's."""
    return {
        number
        for path in ITEM_LISTS
        for number in re.findall(r"^\| (F?\d+) \|", read(path), re.MULTILINE)
    }


def postmortems(folder: Path = REPORTS) -> list[Path]:
    """Every text file that is a postmortem by its name, its title or its
    headings, so one written wrongly is still found and held. A report that
    only mentions one, in its name or its text, is not one."""
    return sorted(
        path
        for path in folder.rglob("*")
        if path.suffix.lower() in TEXT_ENDINGS
        and (NAMED_ONE.match(path.name) or _reads_as_one(read(path)))
    )


def _reads_as_one(text: str) -> bool:
    first = FIRST_HEADING.search(text)
    shared = set(_headings(text)) & set(_headings(template()))
    return bool(first and CALLED_ONE.match(first[0])) or len(shared) >= TELLING_HEADINGS


def _headings(text: str) -> list[str]:
    return [heading.strip() for heading in HEADING.findall(text)]


def misnamed(path: Path) -> str | None:
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}-postmortem-[a-z0-9-]+\.md", path.name) and (
        _day(path.name[:10])
    ):
        return None
    return "its file name is not <date>-postmortem-<a few words>.md"


def _day(text: str) -> date | None:
    try:
        return date.fromisoformat(text) if DAY.fullmatch(text) else None
    except ValueError:
        return None


def _shown(text: str) -> str:
    """The text as a reader sees it: no comments, and a block of code as one
    word, so that nothing inside either counts as a heading or a field."""
    return COMMENT.sub("", FENCE.sub("code", text))


def _sections(text: str) -> dict[str, str]:
    parts = HEADING.split(text)
    headings = (heading.strip() for heading in parts[1::2])
    return dict(zip(headings, parts[2::2], strict=True))


def _fields(text: str) -> dict[str, str]:
    """The header's lines, read above the first heading, and the review's,
    read in its own section: the same words elsewhere change nothing."""
    header, review = HEADING.split(text)[0], _sections(text).get("Review", "")
    return {
        name: value.strip()
        for part, names in ((header, _names(before=True)), (review, _names(before=False)))
        for name, value in FIELD.findall(part)
        if name in names
    }


def _names(*, before: bool) -> list[str]:
    """The template's lines above its first heading, or the ones below it."""
    header = [name for name, _ in FIELD.findall(HEADING.split(template())[0])]
    every = [name for name, _ in FIELD.findall(template())]
    return header if before else every[len(header) :]


def _cells(line: str) -> list[str]:
    cells = [cell.strip() for cell in CELL_EDGE.split(line.strip())]
    return cells[1:-1] if len(cells) > 2 and not cells[0] and not cells[-1] else cells


def _signature(value: str | None) -> tuple[str, date] | None:
    """The founder and the day, from "Adhi, 2027-01-05"."""
    match = SIGNED.match(value or "")
    day = _day(match[2]) if match else None
    return (match[1], day) if match and day and match[1] in FOUNDERS else None


def _span(value: str) -> tuple[datetime | None, datetime | None]:
    """When the incident began and ended."""
    match = SPAN.match(value)
    try:
        return (
            (datetime.fromisoformat(match[1]), datetime.fromisoformat(match[2]))
            if match
            else (None, None)
        )
    except ValueError:
        return None, None


def _reviewed_on(fields: dict[str, str]) -> date | None:
    signature = _signature(fields.get("Reviewed by"))
    return signature[1] if signature and fields.get("Status") == "Reviewed" else None


def faults(text: str, known_items: set[str]) -> list[str]:
    """Everything this postmortem misses; empty when it holds."""
    shown = _shown(text)
    return [
        *_shape(shown),
        *_left_behind(shown),
        *_signing(shown),
        *_actions(shown, known_items),
        *_personal_data(text),
    ]


def _shape(text: str) -> Iterator[str]:
    if TITLE.search(text) is None:
        yield 'no "# Postmortem: ..." title'
    wanted = _headings(template())
    found = _headings(text)
    for heading in wanted:
        if heading not in found:
            yield f'the heading "{heading}" is missing'
    if set(wanted) <= set(found) and found != wanted:
        yield "its headings are not the template's, once each and in its order"
    for heading, body in _sections(text).items():
        words = re.findall(r"\w+", body.lower())
        if not words or set(words) <= UNSAID:
            yield f'"{heading}" is empty: write "None." if there is nothing to say'
    fields = _fields(text)
    given = Counter(name for name, _ in FIELD.findall(text))
    for name in (*_names(before=True), *_names(before=False)):
        if not fields.get(name):
            yield f'"{name}" is not filled in'
        if given[name] > 1:
            yield f'"{name}" is given more than once'


def _left_behind(text: str) -> Iterator[str]:
    """The template's guidance, still there instead of an answer."""
    for left in PLACEHOLDER.findall(template()):
        if left in text:
            yield f"{left} is still the template's own words"
    lines = {line.strip() for line in text.splitlines()}
    for heading, body in _sections(template()).items():
        for line in body.splitlines():
            guidance = line.strip() and not line.startswith(("|", "**", "Minutes "))
            if guidance and line in lines:
                yield f'"{heading}" still holds the template\'s own words'
    yield from _timeline(_sections(text).get(TIMELINE))


def _timeline(timeline: str | None) -> Iterator[str]:
    if timeline is None:
        return  # A missing heading is already a fault (`_shape`).
    lines = [line.strip() for line in timeline.splitlines()]
    rows = [
        _cells(line)
        for line, following in zip(lines, [*lines[1:], ""], strict=True)
        # Not a table's divider, nor the header above one: there may be a
        # table for each day.
        if line.startswith("|")
        and not DIVIDER.fullmatch(line)
        and not DIVIDER.fullmatch(following)
    ]
    if not rows:
        yield "the timeline has no rows"
    for cells in rows:
        if not re.search(r"\d", cells[0]):
            yield f'"{cells[-1]}" has no time in the timeline'
    said = " ".join(timeline.split()).lower()
    for asked in re.findall(r"(\w[^:.\n]*): \.", _sections(template())[TIMELINE]):
        if not re.search(re.escape(asked.lower()) + r": *[^\s.?]", said):
            yield f'"{asked}" is not filled in'


def _signing(text: str) -> Iterator[str]:
    fields = _fields(text)
    status = fields.get("Status")
    if status not in STATUSES:
        yield "its status is neither Draft nor Reviewed"
    began, ended = _span(fields.get("Incident", ""))
    if began is None or ended is None:
        yield '"Incident" is not "YYYY-MM-DD HH:MM to YYYY-MM-DD HH:MM"'
    elif ended < began:
        yield "the incident ended before it began"
    writer = _signature(fields.get("Written by"))
    if writer is None:
        yield '"Written by" is not a founder and a date (YYYY-MM-DD)'
    elif ended and writer[1] < ended.date():
        yield "it was written before the incident ended"
    if status != "Reviewed":
        return
    reviewer = _signature(fields.get("Reviewed by"))
    if reviewer is None:
        yield '"Reviewed by" is not a founder and a date (YYYY-MM-DD)'
    elif writer and reviewer[0] == writer[0]:
        yield "it was reviewed by the founder who wrote it"
    elif writer and reviewer[1] < writer[1]:
        yield "it was reviewed before it was written"
    if not REVIEW_CHANGED.search(_sections(text).get("Review", "")):
        yield '"What the review changed" is not filled in'


def _actions(text: str, known_items: set[str]) -> Iterator[str]:
    sections = _sections(text)
    for heading, body in sections.items():
        if heading != "Actions" and (other := ACTIONS_ELSEWHERE.search(body)):
            yield f'"{other[0]}" is outside the table of actions'
    lines = [line for line in sections.get("Actions", "").splitlines() if line.strip()]
    if not lines or [line.strip().rstrip(".").lower() for line in lines] == ["none"]:
        return  # An empty section is already a fault (`_shape`).
    if tuple(_cells(lines[0])) != ACTION_COLUMNS or not DIVIDER.fullmatch(
        "".join(lines[1:2]).strip()
    ):
        yield "Actions is not the template's table"
        return
    if not lines[2:]:
        yield 'Actions has a table and no action: write "None." instead'
    fields = _fields(text)
    began, _ = _span(fields.get("Incident", ""))
    for line in lines[2:]:
        if not line.lstrip().startswith("|"):
            yield f'"{line.strip()}" is outside the table of actions'
            continue
        yield from _action(
            _cells(line), known_items, began and began.date(), _reviewed_on(fields)
        )


def _action(
    cells: list[str],
    known_items: set[str],
    began_on: date | None,
    reviewed_on: date | None,
) -> Iterator[str]:
    if len(cells) != len(ACTION_COLUMNS):
        yield f'the action "{cells[0]}" does not have the table\'s five columns'
        return
    action, kind, item, due, owner = cells
    if not action:
        yield "an action says nothing"
    named = f'the action "{action}"'
    if item not in known_items:
        yield f"{named} has no item number from the two lists"
    if owner not in FOUNDERS:
        yield f"{named} has no founder as its owner"
    if kind not in WEEKS:
        yield f"{named} is neither a cause fix nor other"
    due_on = _day(due)
    if due_on is None:
        yield f"{named} has no due date (YYYY-MM-DD)"
    elif began_on and due_on < began_on:
        yield f"{named} was due before the incident began"
    elif (
        reviewed_on
        and kind in WEEKS
        and due_on - reviewed_on > timedelta(weeks=WEEKS[kind])
    ):
        yield f"{named} is due more than {WEEKS[kind]} weeks after the review"


def _personal_data(text: str) -> Iterator[str]:
    """Contact and payment details of any kind, by the product's own patterns
    (`app/core/text_flags.py`) and the few they leave, and account ids. Read
    from the file as written, comments and code included. The fault never
    repeats what it found."""
    text = IMPERSONAL.sub("", text)
    for number, line in enumerate(text.split("\n"), 1):
        for flag in flags_in(line, money=False, contact=True):
            yield f"line {number} holds personal data ({flag})"
        if ACCOUNT_ID.search(line):
            yield f"line {number} holds personal data (an account id)"
    for pattern in (SPLIT_MOBILE, FOREIGN_NUMBER):
        for match in pattern.finditer(text):
            number = text[: match.start()].count("\n") + 1
            if not flags_in(match[0], money=False, contact=True) or "\n" in match[0]:
                yield f"line {number} holds personal data (phone_number)"
