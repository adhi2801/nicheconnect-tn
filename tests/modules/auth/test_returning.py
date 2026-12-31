"""When a sign-in starts untrusted, and the pass that says it is no stranger (AU1)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.modules.auth import account_pass, known_device
from app.modules.auth.returning import (
    CODE_GAP_LIMIT,
    REISSUE_AFTER,
    ReturnBand,
    ReturnTrigger,
    SignIn,
    Untrusted,
    judge,
)

NOW = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
SECOND = timedelta(seconds=1)
gaps = st.timedeltas(min_value=timedelta(0), max_value=timedelta(days=3650))


def sign_in(gap: timedelta, **facts: bool) -> SignIn:
    known = {"by_passkey": False, "has_account_pass": False} | facts
    return SignIn(now=NOW, last_code_login_at=NOW - gap, **known)


@pytest.mark.parametrize(
    ("gap", "expected"),
    [
        (timedelta(0), None),
        (CODE_GAP_LIMIT, None),
        (CODE_GAP_LIMIT + SECOND, ReturnBand.STRANGER_UNLAWFUL),
        (REISSUE_AFTER - SECOND, ReturnBand.STRANGER_UNLAWFUL),
        (REISSUE_AFTER, ReturnBand.STRANGER_POSSIBLE),
    ],
)
def test_the_gap_decides_at_its_exact_edges(gap, expected):
    found = judge(sign_in(gap))
    assert found == (expected and Untrusted(ReturnTrigger.CODE_GAP, expected))


@given(gaps, st.booleans(), st.booleans(), st.booleans())
def test_a_passkey_is_always_trusted(gap, has_pass, reset, second_side):
    assert (
        judge(
            sign_in(
                gap,
                by_passkey=True,
                has_account_pass=has_pass,
                passkey_reset_open=reset,
                second_side_made=second_side,
            )
        )
        is None
    )


@given(gaps.filter(lambda gap: gap > CODE_GAP_LIMIT), st.booleans(), st.booleans())
def test_no_code_login_past_the_limit_is_trusted_without_a_pass(gap, reset, second_side):
    found = judge(sign_in(gap, passkey_reset_open=reset, second_side_made=second_side))
    # The gap is named even when a reset waits: cancelling the reset frees
    # only what the reset limited.
    assert found is not None
    assert found.trigger is ReturnTrigger.CODE_GAP


@given(gaps)
def test_the_pass_answers_for_the_gap_and_nothing_else(gap):
    assert judge(sign_in(gap, has_account_pass=True)) is None
    for fact, trigger in (
        ("passkey_reset_open", ReturnTrigger.PASSKEY_RESET),
        ("second_side_made", ReturnTrigger.SECOND_SIDE),
    ):
        found = judge(sign_in(gap, has_account_pass=True, **{fact: True}))
        assert found is not None
        assert found.trigger is trigger


@given(gaps, st.sampled_from(["passkey_reset_open", "second_side_made"]))
def test_the_band_comes_from_the_gap_whatever_the_trigger(gap, fact):
    found = judge(sign_in(gap, **{fact: True}))
    assert found is not None
    assert (found.band is ReturnBand.STRANGER_POSSIBLE) == (gap >= REISSUE_AFTER)


def test_a_pass_holds_for_its_account_until_it_ends():
    account_id = uuid.uuid4()
    made = account_pass.pass_for(account_id, NOW)
    end = NOW + account_pass.ACCOUNT_PASS_TTL
    assert account_pass.holds(account_id, made, NOW)
    assert account_pass.holds(account_id, made, end - SECOND)
    assert not account_pass.holds(account_id, made, end)
    assert not account_pass.holds(uuid.uuid4(), made, NOW)
    # Nothing in it says whose it is.
    assert str(account_id) not in made
    assert account_id.hex not in made


def test_neither_pass_is_ever_the_other():
    phone, account_id = "+919000000001", uuid.uuid4()
    number_pass = known_device.pass_for(phone, NOW)
    assert not account_pass.holds(account_id, number_pass, NOW)
    assert not known_device.holds(phone, account_pass.pass_for(account_id, NOW), NOW)


@given(st.one_of(st.none(), st.text(max_size=200)))
def test_what_is_not_a_pass_is_refused_and_never_an_error(text):
    assert not account_pass.holds(uuid.UUID(int=1), text, NOW)


@given(st.integers(min_value=1, max_value=10**19))
def test_a_later_end_cannot_be_written_onto_a_pass(more):
    account_id = uuid.UUID(int=1)
    ends, _, mac = account_pass.pass_for(account_id, NOW).partition(".")
    assert not account_pass.holds(account_id, f"{int(ends) + more}.{mac}", NOW)
