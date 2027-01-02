"""What holds for every typed domain and every run of checks (item 74; testing.md section 6)."""

import re
from datetime import timedelta

from hypothesis import given
from hypothesis import strategies as st

from app.modules.profiles import brand_domains as rules
from app.modules.profiles.brand_domain_models import DOMAIN_PATTERN, MAX_ABSENT_CHECKS

LETTERS = "abcdefghijklmnopqrstuvwxyz0123456789-"
labels = st.text(alphabet=LETTERS, min_size=1, max_size=20)
suffixes = st.sampled_from(["in", "co.in", "com", "org", "net.in", "io", "shop"])
typed = st.one_of(
    st.builds(lambda name, suffix: f"{name}.{suffix}", labels, suffixes),
    st.builds(
        lambda sub, name, suffix: f"{sub}.{name}.{suffix}", labels, labels, suffixes
    ),
    st.text(max_size=40),
)
# Each check: what it found, whether the domain was silent, and minutes since the
# one before it, from a tap later to more than a day.
checks = st.lists(
    st.tuples(
        st.sampled_from(["found", "absent", "unknown"]),
        st.booleans(),
        st.integers(min_value=1, max_value=3_000),
    ),
    max_size=40,
)


@given(typed)
def test_an_accepted_domain_is_always_one_the_database_accepts(text):
    try:
        claimed = rules.registrable_domain(text)
    except rules.DomainNotAccepted:
        return
    assert re.fullmatch(DOMAIN_PATTERN, claimed)
    assert "xn--" not in claimed
    assert claimed == claimed.lower()


@given(typed)
def test_an_accepted_domain_is_its_own_registrable_domain_and_never_a_suffix(text):
    """So no claim is ever to co.in, and nykaa.com.evil.ru is never 'nykaa.com'."""
    try:
        claimed = rules.registrable_domain(text)
    except rules.DomainNotAccepted:
        return
    assert rules.registrable_domain(claimed) == claimed
    assert claimed.count(".") >= 1


@given(checks)
def test_a_run_of_checks_always_ends_in_an_allowed_state(sequence):
    status, absent, verified_seen = "pending", 0, False
    since = timedelta(0)
    for result, silent, minutes in sequence:
        since += timedelta(minutes=minutes)
        move = rules.after_check(
            status,
            absent,
            result,
            since_found=since,
            silent_for=since if silent else None,
        )
        # Lapsed only after having been verified, and never revived.
        if status == "lapsed":
            assert move.status == "lapsed"
        if move.status == "lapsed":
            assert verified_seen
        assert 0 <= move.consecutive_absent <= MAX_ABSENT_CHECKS
        status, absent = move.status, move.consecutive_absent
        verified_seen = verified_seen or status == "verified"
        since = timedelta(0) if result == "found" else since


@given(checks)
def test_a_verified_domain_lapses_for_its_two_reasons_and_no_other(sequence):
    absent, run, since, quiet = 0, 0, timedelta(0), timedelta(0)
    for result, silent, minutes in sequence:
        since = timedelta(0) if result == "found" else since + timedelta(minutes=minutes)
        run = {"found": 0, "absent": run + 1, "unknown": run}[result]
        quiet = quiet + timedelta(minutes=minutes) if silent else timedelta(0)
        move = rules.after_check(
            "verified",
            absent,
            result,
            since_found=since,
            silent_for=quiet if silent else None,
        )
        gone = result == "absent" and run >= 3 and since >= timedelta(days=2)
        dead = result == "unknown" and silent and quiet >= timedelta(days=14)
        assert (move.status == "lapsed") == (gone or dead)
        if move.status == "lapsed":
            return
        absent = move.consecutive_absent
