"""Moving to a new number never carries away an account that may be someone
else's (D-258).

A number can hold a brand and a creator account, and both move as one person's
(D-126). But whoever is given a number later can open the second one, so the
other stays on the old number unless its owner proved it in the last 30 days,
and the person moving is warned first.
"""

from contextlib import nullcontext
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_phone_change import AccountPhoneChange, wait_for
from app.modules.auth.models.account_return import AccountReturn
from app.modules.auth.models.auth_session import AuthSession
from app.modules.auth.sender import FakeOtpSender
from app.modules.me import phone_change_service as service
from app.modules.notifications.models import Notification
from tests.deal_flow import User
from tests.factories import create_account, unique_test_phone
from tests.modules.auth import test_both_sides_api as sides
from tests.modules.me.test_return_over import key_of
from tests.modules.me.test_vouch_api import sign_in
from tests.step_up import STEP_UP_URL

sender, both = sides.sender, sides.both
DAY = timedelta(days=1)
URL = "/api/v1/me/phone-change"


@pytest.fixture(autouse=True)
def limiting(monkeypatch):
    monkeypatch.setattr(settings, "account_returns_enforce", True)


@pytest.fixture
def mover(both) -> User:
    return both[0]


@pytest.fixture
def other(db, clock, both) -> Account:
    """The number's creator account, last signed in to 40 days ago."""
    for user in both:
        db.get_one(Account, user.account_id).created_at = clock.now - 400 * DAY
    account = db.get_one(Account, both[1].account_id)
    account.last_code_login_at = clock.now - 40 * DAY
    db.commit()
    return account


def warned(client, user: User) -> str | None:
    response = client.get(URL, headers=user.headers)
    assert response.status_code == 200, response.text
    return response.json()["stays_behind"]


def ask(client, db, sender: FakeOtpSender, user: User) -> dict:
    new = unique_test_phone()
    step = client.post(
        STEP_UP_URL,
        json={"action": "change_phone", "new_phone": new},
        headers=user.headers,
    )
    assert step.status_code == 202, step.text
    current = sender.last_code_for(sides.phone_of(db, user))
    asked = client.post(
        URL,
        json={"new_phone": new, "new_phone_code": sides.code_for(client, sender, new)},
        headers={**user.headers, "Step-Up-Code": current},
    )
    assert asked.status_code == 202, asked.text
    return asked.json()


def make_the_move(db, clock) -> None:
    clock.advance(timedelta(hours=73))
    run = service.run_changes(lambda: nullcontext(db), clock.now)
    assert run.made == 1
    db.expire_all()


def an_open_return(db, clock, account: Account) -> AccountReturn:
    found = AccountReturn(
        account_id=account.id,
        trigger="code_gap",
        band="stranger_possible",
        opened_at=clock.now,
        last_code_login_before=clock.now - 40 * DAY,
    )
    db.add(found)
    db.commit()
    return found


def told_of_the_move(db, account: Account) -> bool:
    return bool(
        db.scalars(
            select(Notification.id).where(
                Notification.account_id == account.id,
                Notification.notification_type == "phone_changed",
            )
        ).all()
    )


# --- it stays, and the person is warned -------------------------------------------------


def test_the_other_account_stays_whole_and_the_person_was_warned(
    client, db, clock, sender, both, mover, other
):
    old = other.phone
    theirs = sign_in(db, other, clock.now - 35 * DAY)
    assert warned(client, mover) == "creator"

    asked = ask(client, db, sender, mover)

    assert asked["stays_behind"] == "creator"
    assert warned(client, mover) == "creator"
    make_the_move(db, clock)
    assert sides.phone_of(db, mover) == asked["waiting"]["new_phone"]
    assert other.phone == old
    assert not told_of_the_move(db, other)
    kept = db.scalars(select(AuthSession).where(AuthSession.family_id == theirs.id))
    assert all(row.revoked_at is None for row in kept)
    # The number still opens it, as its own.
    signed_in = sides.sign_in(client, sender, old, "creator")
    assert signed_in.status_code == 200, signed_in.text
    # Alone on its new number, the account that moved has nothing to be warned of.
    mover_again = sides.sign_in(client, sender, sides.phone_of(db, mover), "brand")
    headers = {"Authorization": f"Bearer {mover_again.json()['access_token']}"}
    assert client.get(URL, headers=headers).json()["stays_behind"] is None


@pytest.mark.parametrize("enforced", [True, False])
def test_an_open_question_keeps_it_whatever_the_switch_says(
    client, db, clock, sender, mover, other, monkeypatch, enforced
):
    monkeypatch.setattr(settings, "account_returns_enforce", enforced)
    old = other.phone
    other.last_code_login_at = clock.now - DAY
    an_open_return(db, clock, other)

    assert warned(client, mover) == "creator"
    ask(client, db, sender, mover)
    make_the_move(db, clock)

    assert other.phone == old


def test_a_sign_in_still_limited_proves_nothing(client, db, clock, mover, other):
    limited_by = an_open_return(db, clock, other)
    sign_in(db, other, clock.now - DAY, limited_by.id)
    limited_by.closed_at, limited_by.closed_by = clock.now, "ended"
    db.commit()

    assert warned(client, mover) == "creator"


def test_a_renewed_sign_in_counts_from_when_it_was_made(client, db, clock, mover, other):
    made = sign_in(db, other, clock.now - 31 * DAY)
    # A renewal adds a row to the same sign-in, and proves nothing new.
    service.login.issue_session(db, other, made.id, clock.now - DAY)
    db.commit()

    assert warned(client, mover) == "creator"


# --- it moves too -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("days_ago", "expected"), [(0, None), (30, None), (31, "creator")]
)
def test_signed_in_by_code_in_the_last_thirty_days_it_moves_too(
    client, db, clock, mover, other, days_ago, expected
):
    other.last_code_login_at = clock.now - days_ago * DAY
    db.commit()

    assert warned(client, mover) == expected


def test_a_passkey_sign_in_to_it_says_nothing_of_the_number(
    client, db, clock, mover, other
):
    """An owner who lost the number signs in just so (fifth review)."""
    sign_in(db, other, clock.now, passkey_at=clock.now)

    assert warned(client, mover) == "creator"


def test_proved_while_the_move_waits_it_moves_too(
    client, db, clock, sender, mover, other
):
    asked = ask(client, db, sender, mover)
    assert asked["stays_behind"] == "creator"
    clock.advance(DAY)
    other.last_code_login_at = clock.now
    db.commit()
    assert warned(client, mover) is None

    make_the_move(db, clock)

    assert other.phone == asked["waiting"]["new_phone"]
    assert told_of_the_move(db, other)


def test_a_wait_never_turns_a_yes_into_a_no(client, db, clock, sender, mover, other):
    """Proved 29 days before asking: the 72 hours must not push it past 30."""
    other.last_code_login_at = clock.now - 29 * DAY
    db.commit()
    asked = ask(client, db, sender, mover)
    assert asked["stays_behind"] is None

    make_the_move(db, clock)

    assert other.phone == asked["waiting"]["new_phone"]


def test_the_rule_holds_with_the_switch_off(
    client, db, clock, sender, mover, other, monkeypatch
):
    """A move carries off somebody's account whether or not sign-ins are limited."""
    monkeypatch.setattr(settings, "account_returns_enforce", False)
    old = other.phone
    asked = ask(client, db, sender, mover)
    assert asked["stays_behind"] == "creator"

    make_the_move(db, clock)

    assert other.phone == old


def test_a_question_opened_while_the_move_waits_changes_no_answer(
    client, db, clock, sender, mover, other
):
    other.last_code_login_at = clock.now - 29 * DAY
    db.commit()
    asked = ask(client, db, sender, mover)
    assert asked["stays_behind"] is None
    clock.advance(2 * DAY)
    opened = an_open_return(db, clock, other)
    assert warned(client, mover) is None

    opened.locked_at = clock.now  # but its owner saying "not me" does
    db.commit()

    assert warned(client, mover) == "creator"


def test_the_account_asking_is_never_the_one_left(client, db, clock, both, mover, other):
    """Its own sign-in and codes speak for it. Only the other is judged."""
    db.get_one(Account, mover.account_id).last_code_login_at = clock.now - 40 * DAY
    other.last_code_login_at = clock.now
    db.commit()

    assert warned(client, mover) is None
    assert warned(client, both[1]) == "brand"


def test_an_account_opened_long_after_the_other_went_quiet_never_takes_it(
    client, db, clock, mover, other
):
    """Whoever is given a number and opens the second account on it."""
    db.get_one(Account, mover.account_id).created_at = clock.now
    db.commit()

    assert warned(client, mover) == "creator"


# --- a move proved some other way takes nobody ----------------------------------------


def waiting_change(
    db,
    clock,
    account_id,
    *,
    without: bool,
    new: str | None = None,
    proved_by: str | None = None,
):
    change = AccountPhoneChange(
        role=db.get_one(Account, account_id).role,
        proved_by=proved_by or ("login" if without else "code"),
        account_id=account_id,
        new_phone=new or unique_test_phone(),
        requested_at=clock.now,
        takes_effect_at=clock.now + wait_for(without),
        without_current_number=without,
    )
    db.add(change)
    db.commit()
    return change


@pytest.mark.parametrize("without", [False, True])
@pytest.mark.parametrize("enforced", [False, True])
def test_a_move_proved_by_passkey_never_takes_the_new_holders_account(
    client, db, clock, mover, other, monkeypatch, without, enforced
):
    """Somebody new holds the number, uses it daily, and opened an account."""
    monkeypatch.setattr(settings, "account_returns_enforce", enforced)
    key_of(db, db.get_one(Account, mover.account_id), clock.now - 100 * DAY)
    other.last_code_login_at = clock.now
    old, held = other.phone, sign_in(db, other, clock.now)
    assert warned(client, mover) == "creator"
    change = waiting_change(
        db, clock, mover.account_id, without=without, proved_by="passkey"
    )
    assert warned(client, mover) == "creator"
    clock.advance(2 * DAY)
    sign_in(db, other, clock.now)
    clock.advance(5 * DAY)

    assert service.make_change(db, change.id, clock.now) == "made"

    db.expire_all()
    assert other.phone == old
    kept = db.scalars(select(AuthSession).where(AuthSession.family_id == held.id))
    assert [row.revoked_at for row in kept] == [None]


def test_a_lost_number_takes_only_the_account_that_asked(db, clock, mover, other):
    other.last_code_login_at = clock.now
    old = other.phone
    change = waiting_change(db, clock, mover.account_id, without=True)
    clock.advance(7 * DAY)

    assert service.make_change(db, change.id, clock.now) == "made"

    db.expire_all()
    assert other.phone == old


def test_moving_both_writes_no_trust_the_other_did_not_earn(
    client, db, clock, sender, mover, other
):
    before = clock.now - 5 * DAY
    other.last_code_login_at = before
    db.commit()
    asked = ask(client, db, sender, mover)

    make_the_move(db, clock)

    assert other.phone == asked["waiting"]["new_phone"]
    assert other.last_code_login_at == before


# --- and then the other can follow ------------------------------------------------------


def test_the_other_can_be_moved_to_the_same_new_number_by_itself(
    client, db, clock, sender, both, mover, other
):
    new = ask(client, db, sender, mover)["waiting"]["new_phone"]
    make_the_move(db, clock)
    follow = waiting_change(db, clock, other.id, without=True, new=new)
    clock.advance(7 * DAY)

    assert service.make_change(db, follow.id, clock.now) == "made"

    assert [a.role for a in sides.accounts_on(db, new)] == ["brand", "creator"]


@pytest.mark.parametrize("there", ["same side", "suspended", "admin"])
def test_a_number_with_no_room_for_it_is_refused(
    client, db, clock, sender, mover, other, there
):
    new = unique_test_phone()
    role = {"same side": "brand", "suspended": "creator", "admin": "admin"}[there]
    holder = create_account(db, role, phone=new)
    if there == "suspended":
        holder.suspended_at, holder.suspension_reason = clock.now, "spam"
    change = waiting_change(db, clock, mover.account_id, without=True, new=new)
    clock.advance(7 * DAY)

    assert service.make_change(db, change.id, clock.now) == "dropped"


def test_when_only_one_fits_the_one_that_asked_moves(
    client, db, clock, sender, mover, other
):
    """The new number got a creator account of its own while the move waited."""
    other.last_code_login_at = clock.now
    old = other.phone
    change = waiting_change(db, clock, mover.account_id, without=False)
    new = change.new_phone
    create_account(db, "creator", phone=new)
    db.commit()
    clock.advance(7 * DAY)

    assert service.make_change(db, change.id, clock.now) == "made"

    db.expire_all()
    assert (sides.phone_of(db, mover), other.phone) == (new, old)


@pytest.mark.parametrize("how", ["moving", "deleting"])
def test_an_account_itself_leaving_is_not_carried_off(db, clock, mover, other, how):
    """Proved lately, but its owner has plans of its own for it."""
    other.last_code_login_at = clock.now
    old = other.phone
    change = waiting_change(db, clock, mover.account_id, without=False)
    new = change.new_phone
    if how == "moving":
        waiting_change(db, clock, other.id, without=True)
    else:
        other.deletion_requested_at = clock.now
        other.deletion_takes_effect_at = clock.now + 30 * DAY
        db.commit()
    clock.advance(3 * DAY)

    assert service.make_change(db, change.id, clock.now) == "made"

    db.expire_all()
    assert (sides.phone_of(db, mover), other.phone) == (new, old)
