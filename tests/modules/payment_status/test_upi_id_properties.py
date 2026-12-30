"""No UPI ID that shows a phone number gets through, however it is written."""

import re

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic_core import PydanticCustomError
from sqlalchemy import text

from app.modules.payment_status.upi_models import PHONE_IN_NAME
from app.modules.payment_status.upi_schemas import a_real_upi_id

separators = st.text("._-", max_size=2)
around = st.text("abcxyz0123456789._-", max_size=8)
numbers = st.from_regex(r"[6-9][0-9]{9}", fullmatch=True)


@given(numbers, st.lists(separators, min_size=9, max_size=9), around, around)
def test_a_number_is_found_whatever_is_around_or_between_it(number, gaps, before, after):
    spread = number[0] + "".join(g + d for g, d in zip(gaps, number[1:], strict=True))

    with pytest.raises(PydanticCustomError, match="phone number"):
        a_real_upi_id(f"{before}{spread}{after}@ybl")


# Mostly digits, so that both halves run often.
@given(
    st.text("67890123._-a", min_size=2, max_size=30)
    | st.text("6789.", min_size=9, max_size=30)
)
def test_only_a_name_that_shows_ten_digits_in_a_row_is_refused(name):
    runs = re.findall(r"[0-9]+", re.sub(r"[._-]", "", name))
    shows = any(re.search(r"[6-9][0-9]{9}", run) for run in runs)

    if shows:
        with pytest.raises(PydanticCustomError, match="phone number"):
            a_real_upi_id(f"{name}@ybl")
    else:
        assert a_real_upi_id(f"{name}@ybl") == f"{name}@ybl"


def test_digits_in_the_banks_own_part_are_not_a_phone_number():
    """What follows the @ is the bank's or app's name, not the person's (D-256)."""
    assert a_real_upi_id("meena@bank9876543210") == "meena@bank9876543210"


NAMES = ["9876543210", "98765-43210-2", "meena.cooks", "a98765.4321", "5876543210"]


@pytest.mark.parametrize("name", NAMES)
def test_the_database_and_the_app_read_the_rule_the_same(db, name):
    """One pattern, read by two engines."""
    found = db.scalar(
        text("SELECT CAST(:n AS text) ~ :p"), {"n": name, "p": PHONE_IN_NAME}
    )

    assert found == bool(re.search(PHONE_IN_NAME, name))
