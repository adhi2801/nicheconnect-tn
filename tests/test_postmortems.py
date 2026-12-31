"""Every postmortem is held to the template (item 148, D-185).

Nothing is deployed yet, so there may be none to read. What keeps this honest
until then is the sample below: whole and right as it stands, then broken once
for each rule, and each break must be the one fault found.
"""

import re
import time
from datetime import date, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests import postmortems

ITEMS = {"148", "165", "F12"}

SAMPLE = """\
# Postmortem: login codes arrived late

**Status:** Reviewed
**Incident:** 2027-01-04 09:10 to 2027-01-04 09:52
**Trigger:** user-visible downtime past the threshold
**Written by:** Adhi, 2027-01-05
**The incident log:** none opened

## Summary

Login codes arrived up to ten minutes late for 42 minutes. It ended when the queue was cleared.

## Impact

42 minutes; 318 codes late; 9 brands and 121 creators; 3% of the month's error budget for login.

## Timeline (Tamil Nadu time)

| Time | What happened, or was done, and by whom |
|---|---|
| 09:10 | The fault begins |
| 09:14 | The first alert |

Minutes from fault to alert: 4. From alert to acknowledgement: 3. From fault to recovery: 42.

## Contributing causes

The queue had no limit on how long one send may take.

## What went well

The alert fired in four minutes.

## Where we were lucky

None.

## Actions

| Action | Kind | Item | Due | Owner |
|---|---|---|---|---|
| A time limit on each send | Cause fix | 148 | 2027-02-03 | Adhi |
| The queue's length on the dashboard | Other | F12 | 2027-03-03 | Erode Harish |

## Review

**Reviewed by:** Erode Harish, 2027-01-06. What the review changed: the second action.
"""

SOME = postmortems.HEADING.findall(postmortems.template())
LAST = "| The queue's length on the dashboard | Other | F12 | 2027-03-03 | Erode Harish |"


def broken(old: str, new: str) -> list[str]:
    assert SAMPLE.count(old) == 1, old
    return postmortems.faults(SAMPLE.replace(old, new), ITEMS)


def test_every_postmortem_holds():
    known = postmortems.items()
    wrong = {
        path.name: found
        for path in postmortems.postmortems()
        if (
            found := [
                *filter(None, [postmortems.misnamed(path)]),
                *postmortems.faults(postmortems.read(path), known),
            ]
        )
    }
    assert wrong == {}


def test_the_sample_holds():
    """Due exactly 4 and 8 weeks after its review, the last days allowed."""
    assert postmortems.faults(SAMPLE, ITEMS) == []


def test_the_sample_has_the_templates_headings_and_columns():
    template = postmortems.template()
    headings = postmortems.HEADING.findall(template)

    assert len(headings) == 8
    assert postmortems.HEADING.findall(SAMPLE) == headings
    assert f"| {' | '.join(postmortems.ACTION_COLUMNS)} |" in template
    for kind, weeks in postmortems.WEEKS.items():
        assert f"{kind} ({weeks} weeks)" in template


@pytest.mark.parametrize("heading", postmortems.HEADING.findall(postmortems.template()))
def test_a_missing_heading_is_found(heading):
    found = broken(f"## {heading}\n", "")

    assert f'the heading "{heading}" is missing' in found


@pytest.mark.parametrize(
    ("old", "new", "fault"),
    [
        ("# Postmortem: login codes arrived late", "# Postmortem:", "title"),
        ("\n## What went well\n", "\n## Summary\n\nAgain.\n\n## What went well\n", "in its order"),
        ("## Where we were lucky\n\nNone.\n", "## Where we were lucky\n", '"Where we were lucky" is empty'),
        ("**Trigger:** user-visible downtime past the threshold", "**Trigger:**", '"Trigger" is not filled in'),
        ("**The incident log:** none opened\n", "", '"The incident log" is not filled in'),
        ("login codes arrived late", "<a short title, saying what people saw>", "the template's own words"),
        ("**Status:** Reviewed", "**Status:** Draft | Reviewed", "neither Draft nor Reviewed"),
        ("Adhi, 2027-01-05", "Someone, 2027-01-05", '"Written by" is not'),
        ("Adhi, 2027-01-05", "Adhi, 2027-02-30", '"Written by" is not'),
        ("Erode Harish, 2027-01-06", "Erode Harish", '"Reviewed by" is not'),
        ("Erode Harish, 2027-01-06", "Adhi, 2027-01-06", "the founder who wrote it"),
        ("Adhi, 2027-01-05", "Adhi, 2027-01-07", "before it was written"),
        ("| Cause fix | 148 |", "| Cause fix |  |", "no item number"),
        ("| Cause fix | 148 |", "| Cause fix | 999 |", "no item number"),
        ("| 2027-02-03 |", "|  |", "no due date"),
        ("| 2027-02-03 |", "| soon |", "no due date"),
        ("| 2027-02-03 |", "| 20270203 |", "no due date"),
        ("| 2027-02-03 |", "| 2027-02-04 |", "more than 4 weeks"),
        ("| 2027-03-03 |", "| 2027-03-04 |", "more than 8 weeks"),
        ("| Cause fix |", "| Fix |", "neither a cause fix nor other"),
        ("| 2027-02-03 | Adhi |", "| 2027-02-03 | |", "no founder as its owner"),
        ("| A time limit on each send |", "| |", "an action says nothing"),
        ("| 2027-02-03 | Adhi |", "| 2027-02-03 |", "five columns"),
        ("| Kind | Item |", "| Item | Kind |", "not the template's table"),
        (LAST, LAST + "\n\nAlso: rewrite the queue.", "outside the table"),
        (LAST, LAST[:-1] + "| more |", "five columns"),
        ("|---|---|---|---|---|\n", "", "not the template's table"),
        ("What the review changed: the second action.", "What the review changed: one.\n\n**Status:** Draft", '"Status" is given more than once'),
        ("## Review\n\n", "## Review\n\n### More actions\n\n", "outside the table"),
        ("**Incident:** 2027-01-04 09:10 to 2027-01-04 09:52", "**Incident:** soon", '"Incident" is not'),
        ("2027-01-04 09:10 to 2027-01-04 09:52", "2027-01-04 09:10 to 2027-01-04 09:02", "ended before it began"),
        ("2027-01-04 09:10 to 2027-01-04 09:52", "2027-01-04 09:10 to 2027-01-06 09:52", "before the incident ended"),
        ("| 2027-02-03 |", "| 2027-01-03 |", "due before the incident began"),
        ("| 2027-02-03 |", "| 2027-W05-3 |", "no due date"),
        ("What the review changed: the second action.", "", '"What the review changed" is not'),
        ("## Review\n\n", "## Review\n\n### Follow-ups\n\n", "outside the table"),
        ("## Review\n\n", "## Review\n\n**Action:** rewrite the queue.\n\n", "outside the table"),
        ("## Review\n\n", "## Review\n\n| Action | Due |\n|---|---|\n| Rewrite | soon |\n\n", "outside the table"),
        ("2027-01-04 09:10 to 2027-01-04 09:52", "2027-02-30 09:10 to 2027-03-01 09:52", '"Incident" is not'),
        ("From fault to recovery: 42.", "From fault to recovery: ?", '"From fault to recovery" is not'),
        ("| 09:10 | The fault begins |\n| 09:14 | The first alert |\n", "", "no rows"),
        ("| 09:14 | The first alert |", "| | The first alert |", '"The first alert" has no time'),
        ("From alert to acknowledgement: 3.", "From alert to acknowledgement: .", '"From alert to acknowledgement" is not'),
        ("The queue had no limit on how long one send may take.", "TBD", '"Contributing causes" is empty'),
        ("The queue had no limit on how long one send may take.", "\u200b -", '"Contributing causes" is empty'),
        ("The queue had no limit on how long one send may take.", "<!-- later\non -->", '"Contributing causes" is empty'),
        (LAST, LAST + "\n- Rewrite the queue.", "outside the table"),
    ],
)  # fmt: skip
def test_each_rule_broken_is_the_one_fault_found(old, new, fault):
    [found] = broken(old, new)

    assert fault in found


def test_the_templates_own_guidance_is_not_an_answer():
    """The likeliest bad one: the header filled in, the rest left as it came."""
    body = postmortems.template()
    for heading in postmortems.HEADING.findall(body):
        start = body.index(f"## {heading}\n") + len(f"## {heading}\n")
        end = body.find("\n## ", start)
        guidance = body[start : end if end > 0 else None].strip()
        if heading in ("Actions", "Review") or not guidance:
            continue
        old = SAMPLE[SAMPLE.index(f"## {heading}\n") + len(f"## {heading}\n") :]
        old = old[: old.index("\n## ")]

        assert broken(old, f"\n{guidance}  \n"), heading


@pytest.mark.parametrize("name", ["Status", "Reviewed by"])
def test_a_second_line_never_switches_the_review_off(name):
    """One reviewed by its own writer, with a fix due a year late."""
    bad = SAMPLE.replace("**Reviewed by:** Erode Harish", "**Reviewed by:** Adhi")
    bad = bad.replace("| 2027-02-03 |", "| 2028-02-03 |")
    second = {"Status": "Draft", "Reviewed by": "Erode Harish, 2028-01-20"}[name]

    found = postmortems.faults(f"{bad}\n**{name}:** {second}\n", ITEMS)

    assert f'"{name}" is given more than once' in found
    in_header = bad.replace("**Trigger:**", f"**{name}:** {second}\n**Trigger:**")
    assert postmortems.faults(in_header, ITEMS)


def test_a_header_line_counts_only_in_the_header():
    trigger = "**Trigger:** user-visible downtime past the threshold\n"
    moved = SAMPLE.replace(trigger, "").replace(
        "## Summary\n", f"## Summary\n\n{trigger}"
    )

    assert postmortems.faults(moved, ITEMS) == ['"Trigger" is not filled in']


def test_a_drafts_actions_are_not_late_yet():
    draft = SAMPLE.replace("**Status:** Reviewed", "**Status:** Draft")

    assert postmortems.faults(draft.replace("2027-02-03", "2027-06-03"), ITEMS) == []


def test_headings_in_another_order_are_found():
    swapped = SAMPLE.replace("## What went well", "## X").replace(
        "## Where we were lucky", "## What went well"
    )
    [found] = postmortems.faults(swapped.replace("## X", "## Where we were lucky"), ITEMS)

    assert "in its order" in found


@pytest.mark.parametrize("wrap", ["```\n{}\n```", "~~~\n{}", "<!--\n{}\n-->"])
def test_one_hidden_from_its_reader_holds_nothing(wrap):
    found = postmortems.faults(wrap.format(SAMPLE), ITEMS)

    assert 'the heading "Summary" is missing' in found


@pytest.mark.parametrize(
    "said",
    [
        "The advisory: <https://github.com/o/r/security/advisories/GHSA-aaaa-bbbb-cccc>.",
        "Answers went from < 300 ms to > 900 ms.",
        "`GET /campaigns/<id>` failed.<br>Then it did not.",
        "CERT-In was told at 10:05 by email to incident@cert-in.org.in.",
        "The image was python@sha256:" + "0a" * 32 + ".",
        "12,340 of 1,234,567 requests failed, 1.0% of them, at epoch 1798876800.",
        "Fixed in e2775596b1c04f6d8f0a3d5e7c9b1a2f4d6e8c0b.",
        "| Journey | Budget spent |\n|---|---|\n| Login | 3% |",
        "61234/98765 requests failed.",
        "`actions/checkout@v4` was pinned; the report came to security@example.in.",
        "### Action taken during the incident\n\nThe queue was cleared.",
        "It ran ```uv run x``` and\n```uv run y``` twice.",
        "The page held `<!--` and no end to it.",
        "````\n```\n```\n## not a heading\n````",
        "```\n``` not its end\n## not a heading\n```",
        "The log said:\n\n```\n## not a heading\n**Status:** 500\n```",
    ],
)
def test_what_a_real_one_says_is_no_fault(said):
    assert broken("The alert fired in four minutes.", said) == []


def test_a_timeline_may_have_a_table_for_each_day_and_wrap():
    said = SAMPLE.replace(
        "| 09:14 | The first alert |\n",
        "| 09:14 | The first alert |\n\nThe next day:\n\n| Time | What |\n|---|---|\n"
        "| 10:00 | Checked again |\n",
    ).replace("From alert to acknowledgement", "from alert to\nacknowledgement")

    assert postmortems.faults(said, ITEMS) == []


@pytest.mark.parametrize(
    "said", ["\n\n- the second action", " **the second action**", ' "one line"', " `a`"]
)
def test_what_the_review_changed_may_be_said_in_any_form(said):
    assert broken(" the second action.", said) == []


@pytest.mark.parametrize("odd", ["a.", "a/", "security@a"])
def test_a_long_run_without_a_space_is_read_at_once(odd):
    began = time.perf_counter()
    broken("The alert fired in four minutes.", odd * 20_000)

    assert time.perf_counter() - began < 10


def test_an_action_done_during_the_incident_holds():
    assert broken("| 2027-02-03 |", "| 2027-01-04 |") == []


def test_a_digest_that_is_not_whole_is_not_let_through():
    assert broken("The alert fired in four minutes.", "Ask priya@sha256:0a0a.")


def test_a_long_line_of_spaces_is_read_at_once():
    odd = SAMPLE.replace("## Review\n", f"## Review{' ' * 20_000}x\n")
    began = time.perf_counter()

    assert postmortems.faults(odd, ITEMS)
    assert time.perf_counter() - began < 2


def test_an_action_may_hold_an_escaped_pipe():
    assert broken("| A time limit on each send |", r"| Run `a \| b` nightly |") == []


def test_a_review_on_the_day_it_was_written_holds():
    assert broken("Adhi, 2027-01-05", "Adhi, 2027-01-06") == []


def test_a_date_at_the_end_of_time_is_no_crash():
    assert broken("Erode Harish, 2027-01-06", "Erode Harish, 9999-12-31") == []


def test_a_draft_may_wait_for_its_review():
    """Nothing is late yet, but its actions already have items and dates."""
    draft = SAMPLE.replace("**Status:** Reviewed", "**Status:** Draft").replace(
        "Erode Harish, 2027-01-06. What the review changed: the second action.",
        "not yet",
    )

    assert postmortems.faults(draft, ITEMS) == []
    [found] = postmortems.faults(draft.replace("| 2027-02-03 |", "| |"), ITEMS)
    assert "no due date" in found


def test_no_actions_is_said_in_a_word():
    start, end = SAMPLE.index("| Action |"), SAMPLE.index("## Review")
    none = SAMPLE[:start] + "None.\n\n" + SAMPLE[end:]
    table = "\n".join(SAMPLE[start:end].splitlines()[:2]) + "\n\n"
    bare = SAMPLE[:start] + table + SAMPLE[end:]

    assert postmortems.faults(none, ITEMS) == []
    [found] = postmortems.faults(bare, ITEMS)
    assert "no action" in found


@pytest.mark.parametrize(
    ("held", "kind"),
    [
        ("+91 98400 12345", "phone_number"),
        ("987-654-3210", "phone_number"),
        ("௯௮௪௦௦ ௧௨௩௪௫", "phone_number"),
        ("priya@example.com", "email"),
        ("priya.s@okaxis", "upi_id"),
        ("0b9f4c1e-7a53-4d0a-9c55-2f6f5f1f0a11", "an account id"),
        ("0b9f4c1e7a534d0a9c552f6f5f1f0a11", "an account id"),
        ("0B9F4C1E-7A53-4D0A-9C55-2F6F5F1F0A11", "an account id"),
        ("user_0b9f4c1e-7a53-4d0a-9c55-2f6f5f1f0a11", "an account id"),
        ("0b9f4c1e\u20117a53\u20114d0a\u20119c55\u20112f6f5f1f0a11", "an account id"),
        ("98765_43210", "phone_number"),
        ("security@okaxis", "upi_id"),
        ("foo/bar@9876543210", "phone_number"),
        ("98765\n43210", "phone_number"),
        ("+1 415 555 2671", "phone_number"),
        ("<!-- 98400 12345 -->", "phone_number"),
    ],
)
def test_personal_data_is_found_and_not_repeated(held, kind):
    found = broken("The alert fired in four minutes.", f"We called {held} first.")

    assert any(f"({kind})" in fault for fault in found)
    assert not any(held in fault for fault in found)


@given(st.from_regex(r"[6-9][0-9]{9}", fullmatch=True), st.sampled_from(["", " ", "-"]))
def test_any_mobile_number_is_found(number, gap):
    written = f"{number[:5]}{gap}{number[5:]}"

    assert broken("The alert fired in four minutes.", f"We called {written} first.")


@given(st.integers(0, 400), st.sampled_from(["Cause fix", "Other"]))
def test_the_limit_is_the_reviews_day_and_its_weeks(days, kind):
    due = date(2027, 1, 6) + timedelta(days=days)
    found = broken(
        "| Cause fix | 148 | 2027-02-03 |", f"| {kind} | 148 | {due.isoformat()} |"
    )

    assert bool(found) == (days > {"Cause fix": 28, "Other": 56}[kind])


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("2027-01-04-postmortem-login-codes-late.md", "nothing yet"),
        ("2027-01-04-post-mortem-login.md", "nothing yet"),
        ("2027-01-04-Postmortem-login.MARKDOWN", "nothing yet"),
        ("postmortem.txt", "nothing yet"),
        ("older/2027-01-04-login.md", SAMPLE),
        ("2027-01-04-login.md", "\ufeff" + SAMPLE),
        ("2027-01-04-login.md", "\n".join(f"## {h}" for h in SOME[:4])),
        ("2027-01-04-login.md", "\ufeff# Postmortem: login codes late"),
        ("2027-01-04-login.md", "#  Post-mortem \u2013 login codes late"),
        ("2027-01-04-login.md", SAMPLE.replace("# Postmortem: l", "# L")),
    ],
)
def test_one_is_found_by_its_name_its_title_or_its_headings(tmp_path, name, text):
    path = tmp_path / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    (tmp_path / "2027-01-04-daily-report.md").write_text(
        "# Report\n\n## Summary\n\nThe postmortem is owed.", encoding="utf-8"
    )

    assert postmortems.postmortems(tmp_path) == [path]


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("2026-12-31-test-postmortems-held.md", "# Report\n\nThe check was built."),
        ("2026-12-31-check-postmortem-files.md", "# Report\n\nThe same."),
        ("2026-12-31-daily.md", "# Report\n\n## Postmortem written\n\nOne."),
        ("2026-12-31-daily.md", "## Postmortem written\n\nOne."),
        ("2027-01-04-postmortem-login-graph.png", "not text"),
        ("2026-12-31-daily.md", "\n".join(f"## {h}" for h in SOME[:3])),
    ],
)
def test_a_report_that_only_mentions_one_is_not_one(tmp_path, name, text):
    (tmp_path / name).write_text(text, encoding="utf-8")

    assert postmortems.postmortems(tmp_path) == []


@pytest.mark.parametrize(
    ("name", "right"),
    [
        ("2027-01-04-postmortem-login-codes-late.md", True),
        ("2027-13-04-postmortem-login.md", False),
        ("2027-01-04-login.md", False),
        ("2027-01-04-postmortem-login.txt", False),
    ],
)
def test_a_wrong_file_name_is_said(tmp_path, name, right):
    assert (postmortems.misnamed(tmp_path / name) is None) == right


def test_the_two_lists_are_read():
    known = postmortems.items()

    assert {"148", "F1"} <= known
    assert all(re.fullmatch(r"F?\d+", number) for number in known)
