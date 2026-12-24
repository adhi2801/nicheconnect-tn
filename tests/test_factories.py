"""The test builders' own promises, which other tests lean on."""

import re

from tests.factories import unused_quarter


def test_no_quarter_is_given_twice():
    """2,000 picked at random from 36,000 would repeat one, all but surely."""
    given = [unused_quarter() for _ in range(2000)]

    assert len(set(given)) == len(given)
    assert all(re.fullmatch(r"[1-9][0-9]{3}-Q[1-4]", quarter) for quarter in given)
