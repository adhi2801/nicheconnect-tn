"""What holds for every input to the restore test's pure rules (item 90, D-206; testing.md section 6).

The examples beside them (`tests/test_restore_check.py`, `tests/test_restore_copy.py`)
pin the edges; these state what must hold for every count, version, window
and table name, and Hypothesis shrinks any break to its smallest case.
"""

import random
from datetime import UTC, date, datetime, timedelta

from hypothesis import given
from hypothesis import strategies as st

from app.db.copy_checks import (
    KEPT,
    NEVER_DELETED,
    PRIVILEGES,
    SEALED,
    count_problem,
    expected_rights,
    migration_problems,
    version_at_least,
)
from app.db.restore_check import restore_moment

counts = st.integers(min_value=0, max_value=10**9)
parts = st.lists(st.integers(min_value=0, max_value=10**6), min_size=1, max_size=5)
# Hypothesis takes its bounds without a zone and adds the zone it is given.
moments = st.datetimes(
    min_value=datetime(2026, 1, 1),  # noqa: DTZ001 - a bound, zoned by `timezones`
    max_value=datetime(2040, 1, 1),  # noqa: DTZ001 - a bound, zoned by `timezones`
    timezones=st.just(UTC),
)
days = st.dates(min_value=date(2026, 1, 1), max_value=date(2040, 12, 31))
tables = st.sampled_from(sorted(SEALED | KEPT | {"alembic_version"})) | st.text(
    alphabet="abcdefghijklmnopqrstuvwxyz_", min_size=1, max_size=30
)


@given(production=counts, copy=counts, deletes=st.booleans())
def test_fewer_rows_than_production_always_fail_and_name_both_counts(
    production, copy, deletes
):
    problem = count_problem("t", production, copy, deletes=deletes)
    if copy < production:
        assert problem == f"rows: t has {copy} in the copy, {production} in production"
    elif deletes:
        assert problem is None


@given(production=counts, copy=counts)
def test_where_nothing_is_deleted_the_copy_passes_exactly_up_to_one_percent_more(
    production, copy
):
    problem = count_problem("t", production, copy, deletes=False)
    # In whole numbers: copy <= 1.01 * production, exactly when 100 * copy <= 101 * production.
    assert (problem is None) is (production <= copy and 100 * copy <= 101 * production)


@given(production=counts, extra=counts)
def test_where_rows_are_deleted_any_number_more_passes(production, extra):
    assert count_problem("t", production, production + extra, deletes=True) is None


@given(found=parts, floor=parts)
def test_a_version_is_at_least_the_floor_as_its_numbers_compare(found, floor):
    written = ".".join(str(part) for part in found)

    assert version_at_least(written, tuple(floor)) is (tuple(found) >= tuple(floor))


@given(
    found=st.text(max_size=12).filter(
        lambda t: not all(p.isdigit() for p in t.split("."))
    )
)
def test_a_version_that_is_not_dotted_numbers_is_never_enough(found):
    """Anything but dotted whole numbers is unreadable, so never passes (an empty floor aside)."""
    try:
        tuple(int(part) for part in found.split("."))
    except ValueError:
        assert version_at_least(found, (0,)) is False


@given(
    day=days,
    earliest=moments,
    span=st.integers(min_value=0, max_value=14 * 86400),
    seed=st.integers(),
)
def test_the_moment_is_the_latest_or_a_whole_second_inside_the_window(
    day, earliest, span, seed
):
    latest = earliest + timedelta(seconds=span)

    chosen = restore_moment(day, earliest, latest, random.Random(seed))

    if day.month % 3:
        assert chosen is None
    else:
        assert chosen is not None
        assert earliest <= chosen <= latest
        assert (chosen - earliest) % timedelta(seconds=1) == timedelta(0)


@given(day=days, earliest=moments, seed=st.integers())
def test_a_window_with_no_width_restores_its_one_moment(day, earliest, seed):
    chosen = restore_moment(day, earliest, earliest, random.Random(seed))

    assert chosen in (None, earliest)


@given(table=tables)
def test_every_table_may_be_read_and_never_truncated_referenced_or_triggered(table):
    rights = dict(zip(PRIVILEGES, expected_rights(table), strict=True))

    assert rights["SELECT"] is True
    assert (rights["TRUNCATE"], rights["REFERENCES"], rights["TRIGGER"]) == (
        False,
        False,
        False,
    )


@given(table=tables)
def test_only_a_table_rows_are_deleted_from_grants_delete_and_only_the_version_refuses_insert(
    table,
):
    rights = dict(zip(PRIVILEGES, expected_rights(table), strict=True))

    assert rights["DELETE"] is (table not in NEVER_DELETED)
    assert rights["INSERT"] is (table != "alembic_version")
    assert rights["UPDATE"] is (table not in SEALED and table != "alembic_version")


revision_ids = st.text(alphabet="0123456789abcdef", min_size=12, max_size=12)


@given(
    found=st.sets(revision_ids, max_size=2),
    heads=st.sets(revision_ids, min_size=1, max_size=2),
    others=st.sets(revision_ids, max_size=4),
)
def test_a_latest_moment_copy_passes_exactly_at_the_head_a_random_one_anywhere_on_the_chain(
    found, heads, others
):
    revisions = heads | others

    latest = migration_problems(found, heads=heads, revisions=revisions, latest=True)
    random_moment = migration_problems(
        found, heads=heads, revisions=revisions, latest=False
    )

    assert (latest == []) is (found == heads)
    assert (random_moment == []) is (bool(found) and found <= revisions)
