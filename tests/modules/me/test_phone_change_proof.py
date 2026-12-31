"""How a move was proved is written down when it is asked for (D-258).

Through the API: an account's passkey says who its owner is, never that the
number is still theirs, so what they do with the passkey while the move waits
must change nothing about whose account goes along.
"""

from contextlib import nullcontext
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.rate_limit import limiter
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_phone_change import AccountPhoneChange
from app.modules.me import phone_change_service as service
from tests.deal_flow import brand_user
from tests.factories import unique_test_phone
from tests.modules.auth import test_both_sides_api as sides
from tests.modules.me import test_passkey_api as keys
from tests.modules.me import test_phone_change_leaves_behind as moves

sender, both = sides.sender, sides.both
mover, other, passkeys_on = moves.mover, moves.other, keys.passkeys_on
DAY = timedelta(days=1)
URL = sides.PHONE_CHANGE_URL


@pytest.mark.parametrize("enforced", [False, True])
@pytest.mark.parametrize("removed", [False, True])
def test_a_passkey_removed_while_the_move_waits_changes_nobody(
    client, db, clock, sender, monkeypatch, enforced, removed
):
    monkeypatch.setattr(settings, "account_returns_enforce", enforced)
    owner = brand_user(db, clock)
    key = keys.with_a_passkey(client, owner)
    account = db.get_one(Account, owner.account_id)
    account.created_at = clock.now - 400 * DAY
    account.last_code_login_at = clock.now - 200 * DAY
    db.commit()
    number = account.phone
    # The number passed on, and its new holder opened an account of their own.
    holder = sides.sign_in(client, sender, number, "creator").json()["account"]["id"]
    # By the test's clock, or it reads as made after the move was asked for.
    db.get_one(Account, holder).created_at = clock.now
    db.commit()
    clock.advance(5 * DAY)
    limiter.reset()
    signed_in = keys.log_in_with(client, key).json()["access_token"]
    headers = {"Authorization": f"Bearer {signed_in}"}

    asker = SimpleNamespace(headers=headers)
    clock.advance(timedelta(minutes=1))
    new = unique_test_phone()
    grant = keys.approve(client, asker, key, {"action": "change_phone", "new_phone": new})
    asked = client.post(
        URL,
        json={"new_phone": new, "new_phone_code": sides.code_for(client, sender, new)},
        headers={**headers, "Step-Up-Code": grant},
    )
    assert asked.status_code == 202, asked.text
    assert asked.json()["stays_behind"] == "creator"
    if removed:
        limiter.reset()
        (kept,) = client.get(keys.PASSKEYS, headers=headers).json()["items"]
        grant = keys.approve(
            client, asker, key, {"action": "remove_passkey", "passkey_id": kept["id"]}
        )
        gone = client.delete(
            f"{keys.PASSKEYS}/{kept['id']}", headers={**headers, "Step-Up-Code": grant}
        )
        assert gone.status_code == 204, gone.text
        shown = client.get(URL, headers=headers).json()
        assert shown["stays_behind"] == "creator"
    clock.advance(timedelta(hours=73))

    assert service.run_changes(lambda: nullcontext(db), clock.now).made == 1

    db.expire_all()
    assert account.phone == new
    assert db.get_one(Account, holder).phone == number


@pytest.mark.parametrize("lost", [False, True])
def test_the_proof_is_kept_with_the_move(client, db, clock, sender, mover, lost):
    if lost:
        new = unique_test_phone()
        asked = client.post(
            sides.LOST_URL,
            json={
                "new_phone": new,
                "new_phone_code": sides.code_for(client, sender, new),
            },
            headers=mover.headers,
        )
        assert asked.status_code == 202, asked.text
    else:
        moves.ask(client, db, sender, mover)

    row = db.scalars(
        select(AccountPhoneChange).where(
            AccountPhoneChange.account_id == mover.account_id
        )
    ).one()
    assert (row.role, row.proved_by) == ("brand", "login" if lost else "code")


def test_a_suspended_account_stays_where_it_was(client, db, clock, sender, mover, other):
    """Accepted (D-258): a new number lets anyone open a fresh one anyway."""
    other.suspended_at = clock.now - 35 * DAY
    other.suspension_reason = "spam"
    old = other.phone
    db.commit()

    new = moves.ask(client, db, sender, mover)["waiting"]["new_phone"]
    moves.make_the_move(db, clock)

    db.expire_all()
    assert (sides.phone_of(db, mover), other.phone) == (new, old)
    assert other.suspended_at is not None
