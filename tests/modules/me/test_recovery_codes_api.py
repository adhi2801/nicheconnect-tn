"""Recovery codes over HTTP: made once, used once, on a limited sign-in (AU1)."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.modules.auth import recovery_codes
from app.modules.auth.models.account_return import AccountReturn
from app.modules.auth.models.passkey import PasskeyReset
from app.modules.auth.models.recovery_code import RecoveryCode
from app.modules.me.recovery_code_router import CONFIRM_PATH, PATH
from app.modules.notifications.models import Notification
from tests.deal_flow import User
from tests.factories import create_account
from tests.modules.me import test_vouch_api as vouching
from tests.modules.me.test_vouch_api import ME, SEALED, Login, sign_in
from tests.step_up import STEP_UP_URL, download_export, with_code

account, old_phone, back, new_phone = (
    vouching.account,
    vouching.old_phone,
    vouching.back,
    vouching.new_phone,
)
MAKE = "make_recovery_codes"


def assert_problem(response, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    assert response.json()["code"] == code


@pytest.fixture
def owner(account, clock) -> User:
    """The account, on a login old enough to change what matters."""
    return User(account.id, "creator", clock)


@pytest.fixture
def codes(client, db, clock, account, owner) -> list[str]:
    """A set made a day before anything was in question."""
    clock.advance(timedelta(days=-1))
    made = make(client, owner)
    clock.advance(timedelta(days=1))
    assert made.status_code == 201, made.text
    return list(made.json()["codes"])


def make(client, owner: User):
    return client.post(PATH, headers=with_code(client, owner.headers, MAKE))


def use(client, by: Login, code: str):
    return client.post(CONFIRM_PATH, json={"code": code}, headers=by.headers)


def left(client, who: User | Login) -> int:
    return int(client.get(PATH, headers=who.headers).json()["left"])


def told(db, account) -> list[str]:
    return sorted(
        db.scalars(
            select(Notification.notification_type).where(
                Notification.account_id == account.id
            )
        )
    )


# --- making a set -------------------------------------------------------------------


def test_nobody_has_any_until_they_make_them(client, owner):
    answer = client.get(PATH, headers=owner.headers)

    assert answer.json() == {"left": 0, "made_at": None}


def test_a_set_is_eight_codes_shown_once_and_the_owner_is_told(
    client, db, clock, account, owner
):
    made = make(client, owner)

    assert made.status_code == 201, made.text
    codes = made.json()["codes"]
    assert len(set(codes)) == recovery_codes.CODES_IN_A_SET == 8
    for code in codes:
        assert [len(group) for group in code.split("-")] == [4, 4, 4, 4]
        assert set(code) <= {*recovery_codes.ALPHABET, "-"}
    assert made.headers["cache-control"] == "no-store"
    later = client.get(PATH, headers=owner.headers)
    assert later.json()["left"] == 8
    assert not any(code in later.text for code in codes)
    assert told(db, account) == ["recovery_codes_made"]


def test_only_a_hash_is_kept_and_it_is_tied_to_the_account(db, account, codes):
    stored = set(db.scalars(select(RecoveryCode.code_hash)))

    assert stored == {recovery_codes.hash_code(account.id, code) for code in codes}
    assert recovery_codes.hash_code(uuid.uuid4(), codes[0]) not in stored


def test_making_a_set_needs_a_fresh_second_check(client, db, owner):
    assert_problem(client.post(PATH, headers=owner.headers), 401, "step_up_required")

    headers = with_code(client, owner.headers, MAKE)
    assert client.post(PATH, headers=headers).status_code == 201
    first = set(db.scalars(select(RecoveryCode.code_hash)))
    assert client.post(PATH, headers=headers).status_code == 400
    assert set(db.scalars(select(RecoveryCode.code_hash))) == first


def test_a_new_login_can_neither_ask_nor_make(client, db, clock, account, owner):
    """Whoever took over the number has only a new login (D-109)."""
    # The login the account was made with, so the new one is not its first.
    sign_in(db, account, clock.now - timedelta(days=60))
    allowed = with_code(client, owner.headers, MAKE)
    owner.logged_in_at = clock.now - timedelta(days=1)
    newer = owner.headers

    asked = client.post(STEP_UP_URL, json={"action": MAKE}, headers=newer)
    made = client.post(PATH, headers={**allowed, **newer})

    assert_problem(asked, 403, "login_too_recent")
    assert_problem(made, 403, "login_too_recent")


def test_an_admin_has_none(client, db, clock):
    admin = User(create_account(db, "admin").id, "admin", clock)

    assert_problem(client.post(PATH, headers=admin.headers), 403, "role_not_allowed")


def test_a_limited_sign_in_neither_makes_nor_counts_them(client, new_phone):
    """Or a stranger would make the proof that lets them in."""
    for answer in (
        client.post(PATH, headers=new_phone.headers),
        client.get(PATH, headers=new_phone.headers),
        client.post(STEP_UP_URL, json={"action": MAKE}, headers=new_phone.headers),
    ):
        assert_problem(answer, 403, "continuity_required")


def test_a_new_set_ends_the_old_one(client, clock, owner, codes, old_phone):
    clock.advance(timedelta(hours=-1))
    newer = make(client, owner).json()["codes"]
    clock.advance(timedelta(hours=1))

    assert not set(newer) & set(codes)
    assert left(client, owner) == 8


@pytest.mark.parametrize("path", [PATH, CONFIRM_PATH])
def test_it_needs_a_login(client, path):
    answer = client.post(path, json={"code": "7K3M-9QXA-0VTR-H2BD"})

    assert_problem(answer, 401, "invalid_token")


# --- using one ----------------------------------------------------------------------


def test_one_code_makes_the_limited_sign_in_an_ordinary_one(
    client, db, clock, account, codes, old_phone, back, new_phone
):
    another = sign_in(db, account, clock.now, back.id)
    assert client.get(SEALED, headers=new_phone.headers).status_code == 403

    answer = use(client, new_phone, codes[3])

    assert answer.status_code == 200, answer.text
    assert answer.json()["left"] == 7
    assert client.get(ME, headers=new_phone.headers).json()["limited"] is None
    assert client.get(SEALED, headers=new_phone.headers).status_code == 200
    # The other sign-in the return let in may be a stranger's: it ends.
    assert client.get(ME, headers=another.headers).status_code == 401
    assert client.get(ME, headers=old_phone.headers).status_code == 200
    db.expire_all()
    settled = db.get_one(AccountReturn, back.id)
    assert (settled.closed_by, settled.closed_at) == ("code", clock.now)
    assert told(db, account) == ["recovery_code_used", "recovery_codes_made"]


@pytest.mark.parametrize(
    "typed",
    [
        lambda code: code.lower(),
        lambda code: code.replace("-", ""),
        lambda code: code.replace("-", " "),
        lambda code: code.replace("0", "O").replace("1", "l"),
    ],
    ids=["small letters", "no dashes", "spaces", "O for 0 and l for 1"],
)
def test_it_is_read_however_a_person_types_it(client, db, clock, back, new_phone, typed):
    code = "01K3-M9QX-A0VT-R1H2"
    db.add(
        RecoveryCode(
            account_id=back.account_id,
            code_hash=recovery_codes.hash_code(back.account_id, code),
            created_at=clock.now - timedelta(days=1),
        )
    )
    db.commit()

    assert use(client, new_phone, typed(code)).status_code == 200


def test_a_used_code_opens_nothing_again(
    client, db, clock, account, codes, back, new_phone
):
    assert use(client, new_phone, codes[0]).status_code == 200
    clock.advance(timedelta(days=60))
    second = AccountReturn(
        account_id=account.id,
        trigger="code_gap",
        band="stranger_possible",
        opened_at=clock.now,
        last_code_login_before=clock.now - timedelta(days=60),
    )
    db.add(second)
    db.commit()
    stranger = sign_in(db, account, clock.now, second.id)

    assert_problem(use(client, stranger, codes[0]), 400, "recovery_code_invalid")
    # The rest of the set still works.
    assert use(client, stranger, codes[1]).json()["left"] == 6


def test_a_code_made_after_the_sign_in_was_limited_proves_nothing(
    client, db, clock, account, owner, back, new_phone
):
    clock.advance(timedelta(minutes=1))
    code = make(client, owner).json()["codes"][0]

    assert_problem(use(client, new_phone, code), 400, "recovery_code_invalid")
    db.refresh(back)
    assert back.closed_at is None
    assert left(client, owner) == 8


def test_a_replaced_or_another_accounts_code_is_the_same_refusal(
    client, db, clock, owner, codes, back, new_phone
):
    clock.advance(timedelta(hours=-1))
    assert make(client, owner).status_code == 201
    other = create_account(db, "creator")
    [theirs, *_] = recovery_codes.make_set(db, other.id, clock.now)
    db.commit()
    clock.advance(timedelta(hours=1))

    answers = [
        use(client, new_phone, code) for code in (codes[0], theirs, "0000-0000-0000-0000")
    ]

    for answer in answers:
        assert_problem(answer, 400, "recovery_code_invalid")
    assert len({answer.json()["title"] for answer in answers}) == 1


def test_an_ordinary_sign_in_spends_no_code(client, codes, owner, old_phone):
    assert_problem(use(client, old_phone, codes[0]), 409, "recovery_code_not_needed")
    assert left(client, owner) == 8


@pytest.mark.parametrize("bad", ["", "7K3M", "7" * 41])
def test_what_is_not_the_shape_of_a_code_is_refused(client, new_phone, bad):
    assert use(client, new_phone, bad).status_code == 422


def test_five_tries_an_hour_for_each_sign_in(
    client, db, clock, account, codes, back, new_phone
):
    """A stranger's wrong tries never use up the owner's."""
    wrong = [use(client, new_phone, "0" * 16).status_code for _ in range(6)]
    owners = sign_in(db, account, clock.now, back.id)

    assert wrong == [400] * 5 + [429]
    assert use(client, owners, codes[0]).status_code == 200


def test_a_passkey_reset_the_owner_asked_for_goes_on(
    client, db, clock, account, codes, new_phone
):
    """Who needs a code has probably lost the passkeys too."""
    db.add(
        PasskeyReset(
            account_id=account.id,
            requested_at=clock.now,
            takes_effect_at=clock.now + timedelta(days=7),
        )
    )
    db.commit()

    assert use(client, new_phone, codes[0]).status_code == 200

    waiting = select(func.count()).where(PasskeyReset.account_id == account.id)
    assert db.scalar(waiting) == 1


# --- off, and what we hold ----------------------------------------------------------


def test_switched_off_none_is_made_or_used_and_the_set_is_kept(
    client, monkeypatch, owner, codes, new_phone
):
    allowed = with_code(client, owner.headers, MAKE)
    monkeypatch.setattr(settings, "recovery_codes_open", False)

    asked = client.post(STEP_UP_URL, json={"action": MAKE}, headers=owner.headers)
    for answer in (
        asked,
        client.post(PATH, headers=allowed),
        use(client, new_phone, codes[0]),
    ):
        assert_problem(answer, 409, "recovery_codes_not_open")
    assert left(client, owner) == 8


def test_the_export_says_when_and_never_the_code_or_its_hash(
    client, db, clock, account, owner, codes
):
    asked = download_export(client, owner.headers)

    assert asked.status_code == 200, asked.text
    rows = asked.json()["data"]["recovery_codes"]
    assert len(rows) == 8
    assert set(rows[0]) == {"id", "used_at", "created_at", "updated_at"}
    for code in codes:
        assert code not in asked.text
        assert recovery_codes.hash_code(account.id, code) not in asked.text


def test_the_database_itself_refuses_a_code_used_before_it_was_made(db, account, codes):
    row = db.scalars(
        select(RecoveryCode).where(RecoveryCode.account_id == account.id)
    ).first()
    row.used_at = row.created_at - timedelta(seconds=1)

    with pytest.raises(IntegrityError, match="used_after_created"):
        db.flush()
    db.rollback()
