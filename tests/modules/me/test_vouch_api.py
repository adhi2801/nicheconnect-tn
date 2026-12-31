"""An earlier sign-in vouching for a limited one (AU1), through the API."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.modules.auth import account_pass, return_vouch, service
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import AccountReturn
from app.modules.auth.models.auth_session import AuthSession
from tests.factories import create_account, unique_test_phone

ME = "/api/v1/auth/me"
SESSIONS = "/api/v1/me/sessions"
SEALED = "/api/v1/me/passkeys"
LONG_BEFORE = timedelta(days=40)


@dataclass
class Login:
    id: uuid.UUID
    refresh_token: str
    headers: dict[str, str]


def sign_in(db, account, now: datetime, return_id=None, **how) -> Login:
    family = uuid.uuid4()
    made = service.issue_session(
        db, account, family, now, untrusted_return_id=return_id, **how
    )
    db.commit()
    return Login(
        family, made.refresh_token, {"Authorization": f"Bearer {made.access_token}"}
    )


@pytest.fixture
def account(db, clock) -> Account:
    made = create_account(db, "creator", phone=unique_test_phone())
    made.last_code_login_at = clock.now - LONG_BEFORE
    db.commit()
    return made


@pytest.fixture
def old_phone(db, clock, account) -> Login:
    return sign_in(db, account, clock.now - timedelta(minutes=5))


@pytest.fixture
def back(db, clock, account) -> AccountReturn:
    found = AccountReturn(
        account_id=account.id,
        trigger="code_gap",
        band="stranger_possible",
        opened_at=clock.now,
        last_code_login_before=clock.now - LONG_BEFORE,
    )
    db.add(found)
    db.commit()
    return found


@pytest.fixture
def new_phone(db, clock, account, old_phone, back) -> Login:
    return sign_in(db, account, clock.now, back.id)


def say(client, by: Login, about: Login | uuid.UUID, number: str):
    session_id = about.id if isinstance(about, Login) else about
    return client.post(
        f"/api/v1/me/returns/vouch/{session_id}",
        json={"number": number},
        headers=by.headers,
    )


def shown_on(client, login: Login) -> str:
    return client.get(ME, headers=login.headers).json()["limited"]["vouch_number"]


def another(number: str) -> str:
    return f"{(int(number) + 1) % 100:02d}"


def rows(db, login: Login) -> list[AuthSession]:
    db.expire_all()
    return list(db.scalars(select(AuthSession).where(AuthSession.family_id == login.id)))


def test_the_number_typed_on_the_old_phone_trusts_the_new_one(
    client, db, clock, account, old_phone, new_phone, back
):
    assert client.get(SEALED, headers=new_phone.headers).status_code == 403

    answer = say(client, old_phone, new_phone, shown_on(client, new_phone))

    assert answer.status_code == 204, answer.text
    # The token it already holds, at once; and what is renewed from it.
    assert client.get(ME, headers=new_phone.headers).json()["limited"] is None
    assert client.get(SEALED, headers=new_phone.headers).status_code == 200
    renewed = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": new_phone.refresh_token}
    )
    assert renewed.json()["limited"] is False
    assert client.get(ME, headers=old_phone.headers).status_code == 200
    db.expire_all()
    settled = db.get_one(AccountReturn, back.id)
    assert (settled.closed_by, settled.closed_at) == ("vouch", clock.now)
    # It was the owner's sign-in, so it leaves the attention list, and the
    # next long gap is counted from it.
    assert all(row.sign_in_acknowledged_at == clock.now for row in rows(db, new_phone))
    assert db.get_one(Account, account.id).last_code_login_at == clock.now


def test_a_sign_in_that_was_already_renewed_is_trusted_whole(
    client, db, clock, old_phone, new_phone
):
    number = shown_on(client, new_phone)
    clock.advance(timedelta(minutes=1))
    renewed = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": new_phone.refresh_token}
    ).json()
    now_held = {"Authorization": f"Bearer {renewed['access_token']}"}
    assert client.get(ME, headers=now_held).json()["limited"]["vouch_number"] == number

    assert say(client, old_phone, new_phone, number).status_code == 204

    assert client.get(SEALED, headers=now_held).status_code == 200
    assert client.get(SEALED, headers=new_phone.headers).status_code == 200


def test_one_vouched_for_is_given_its_pass_at_its_next_renewal_and_once(
    client, clock, old_phone, new_phone
):
    """None at the sign-in, which nobody had proven; without one it would be
    limited all over again after the next long gap."""
    assert (
        say(client, old_phone, new_phone, shown_on(client, new_phone)).status_code < 300
    )
    clock.advance(timedelta(minutes=1))

    def renew(token: str) -> dict:
        answer = client.post("/api/v1/auth/refresh", json={"refresh_token": token})
        assert answer.status_code == 200, answer.text
        return answer.json()

    first = renew(new_phone.refresh_token)
    again = renew(first["refresh_token"])

    account_id = uuid.UUID(first["account"]["id"])
    assert account_pass.holds(account_id, first["account_pass"], clock.now)
    assert again["account_pass"] is None


def test_a_pass_lost_with_its_reply_is_given_again_at_the_retry(
    client, clock, old_phone, new_phone
):
    assert (
        say(client, old_phone, new_phone, shown_on(client, new_phone)).status_code < 300
    )
    clock.advance(timedelta(minutes=1))

    def renew(token: str) -> dict:
        answer = client.post("/api/v1/auth/refresh", json={"refresh_token": token})
        assert answer.status_code == 200, answer.text
        return answer.json()

    first = renew(new_phone.refresh_token)
    again = renew(new_phone.refresh_token)  # the same request, sent again

    account_id = uuid.UUID(first["account"]["id"])
    assert account_pass.holds(account_id, first["account_pass"], clock.now)
    assert account_pass.holds(account_id, again["account_pass"], clock.now)
    assert renew(again["refresh_token"])["account_pass"] is None


def test_the_number_is_shown_only_on_the_new_phone(client, old_phone, new_phone):
    """Nor said by a wrong try; the old phone sees which one is limited."""
    number = shown_on(client, new_phone)

    listed = client.get(SESSIONS, headers=old_phone.headers)
    wrong = say(client, old_phone, new_phone, another(number))

    by_id = {row["id"]: row for row in listed.json()["items"]}
    assert by_id[str(new_phone.id)]["limited"] is True
    assert by_id[str(old_phone.id)]["limited"] is False
    assert "vouch_number" not in listed.text
    assert client.get(ME, headers=old_phone.headers).json()["limited"] is None
    assert number not in wrong.json()["detail"] and 'vouch_number"' not in wrong.text


def test_the_third_wrong_number_ends_the_new_sign_in(
    client, db, old_phone, new_phone, back
):
    number = shown_on(client, new_phone)
    wrong = another(number)

    first, second, third = (say(client, old_phone, new_phone, wrong) for _ in range(3))

    assert (first.status_code, first.json()["code"]) == (400, "vouch_number_wrong")
    assert first.json()["detail"].startswith("2 more tries")
    assert second.json()["detail"].startswith("1 more try.")
    assert (third.status_code, third.json()["code"]) == (409, "vouch_refused")
    assert client.get(ME, headers=new_phone.headers).status_code == 401
    # Not even the right number brings it back, and the old phone is untouched.
    assert say(client, old_phone, new_phone, number).status_code == 404
    assert client.get(ME, headers=old_phone.headers).status_code == 200
    db.expire_all()
    assert db.get_one(AccountReturn, back.id).closed_at is None


def test_two_wrong_and_then_right_is_still_right(client, old_phone, new_phone):
    number = shown_on(client, new_phone)
    for _ in range(2):
        assert say(client, old_phone, new_phone, another(number)).status_code == 400

    assert say(client, old_phone, new_phone, number).status_code == 204


def test_renewing_gives_no_new_tries(client, clock, old_phone, new_phone):
    wrong = another(shown_on(client, new_phone))
    for _ in range(2):
        say(client, old_phone, new_phone, wrong)
    clock.advance(timedelta(minutes=1))
    assert (
        client.post(
            "/api/v1/auth/refresh", json={"refresh_token": new_phone.refresh_token}
        ).status_code
        == 200
    )

    assert say(client, old_phone, new_phone, wrong).json()["code"] == "vouch_refused"


def test_a_yes_sent_again_after_a_lost_answer_is_still_a_yes(
    client, old_phone, new_phone
):
    body = {"number": shown_on(client, new_phone)}
    headers = old_phone.headers | {"Idempotency-Key": uuid.uuid4().hex}
    url = f"/api/v1/me/returns/vouch/{new_phone.id}"

    answers = [client.post(url, json=body, headers=headers) for _ in range(2)]

    assert [answer.status_code for answer in answers] == [204, 204]


def test_a_limited_sign_in_vouches_for_nobody(
    client, db, clock, account, old_phone, new_phone, back
):
    second = sign_in(db, account, clock.now, back.id)

    for about in (new_phone, second):
        answer = say(client, second, about, shown_on(client, about))
        assert (answer.status_code, answer.json()["code"]) == (403, "continuity_required")


@pytest.mark.parametrize("since", [timedelta(0), timedelta(minutes=5)])
def test_a_trusted_sign_in_not_from_before_cannot_vouch(
    client, db, clock, account, new_phone, back, since
):
    """Trusted, but made as the return opened or after it."""
    later = sign_in(db, account, clock.now + since)
    clock.advance(since)

    answer = say(client, later, new_phone, shown_on(client, new_phone))

    assert answer.status_code == 409
    assert answer.json()["code"] == "acknowledge_from_an_earlier_session"
    assert rows(db, new_phone)[0].untrusted_return_id == back.id


def test_one_vouched_for_cannot_vouch_for_the_next(
    client, db, clock, account, old_phone, new_phone, back
):
    second = sign_in(db, account, clock.now, back.id)
    say(client, old_phone, new_phone, shown_on(client, new_phone))

    answer = say(client, new_phone, second, shown_on(client, second))

    assert answer.json()["code"] == "acknowledge_from_an_earlier_session"


def test_the_return_stays_open_while_it_limits_another(
    client, db, clock, account, old_phone, new_phone, back
):
    """So the owner's passkey still ends the other one."""
    other = sign_in(db, account, clock.now, back.id)

    say(client, old_phone, new_phone, shown_on(client, new_phone))

    db.expire_all()
    assert db.get_one(AccountReturn, back.id).closed_at is None
    assert client.get(SEALED, headers=other.headers).status_code == 403
    say(client, old_phone, other, shown_on(client, other))
    db.expire_all()
    assert db.get_one(AccountReturn, back.id).closed_by == "vouch"


def test_a_lock_from_an_alert_outlives_a_vouch(
    client, db, clock, old_phone, new_phone, back
):
    back.locked_at = clock.now
    db.commit()

    assert (
        say(client, old_phone, new_phone, shown_on(client, new_phone)).status_code == 204
    )

    db.expire_all()
    found = db.get_one(AccountReturn, back.id)
    assert (found.closed_at, found.locked_at) == (None, clock.now)


def test_the_last_code_login_is_never_moved_back_nor_moved_by_a_passkey(
    client, db, clock, account, old_phone, back
):
    by_passkey = sign_in(db, account, clock.now, back.id, passkey_at=clock.now)
    say(client, old_phone, by_passkey, shown_on(client, by_passkey))
    db.expire_all()
    assert db.get_one(Account, account.id).last_code_login_at == clock.now - LONG_BEFORE

    later = clock.now + timedelta(hours=1)
    db.get_one(Account, account.id).last_code_login_at = later
    by_code = sign_in(db, account, clock.now, back.id)
    say(client, old_phone, by_code, shown_on(client, by_code))
    db.expire_all()
    assert db.get_one(Account, account.id).last_code_login_at == later


def test_an_account_with_no_code_login_recorded_counts_from_this_one(
    client, db, clock, account, old_phone, new_phone
):
    account.last_code_login_at = None
    account.created_at = clock.now - timedelta(days=200)
    db.commit()

    say(client, old_phone, new_phone, shown_on(client, new_phone))

    db.expire_all()
    assert db.get_one(Account, account.id).last_code_login_at == clock.now


def test_only_a_live_limited_sign_in_of_ones_own(
    client, db, clock, account, old_phone, new_phone, back
):
    stranger = create_account(db, "creator", phone=unique_test_phone())
    elsewhere = sign_in(db, stranger, clock.now - timedelta(minutes=5))
    number = shown_on(client, new_phone)

    assert say(client, elsewhere, new_phone, number).status_code == 404
    assert say(client, old_phone, uuid.uuid4(), "00").status_code == 404
    already = say(client, old_phone, old_phone, "00")
    assert (already.status_code, already.json()["code"]) == (409, "vouch_not_needed")
    assert rows(db, new_phone)[0].vouch_failures == 0


@pytest.mark.parametrize("number", ["", "7", "123", "ab", "٤٧", " 47", "47\n"])
def test_a_number_that_is_not_two_digits_is_no_try(
    client, db, old_phone, new_phone, number
):
    assert say(client, old_phone, new_phone, number).status_code == 422
    assert rows(db, new_phone)[0].vouch_failures == 0


def test_it_needs_a_login_and_is_rate_limited(client, old_phone, new_phone):
    url = f"/api/v1/me/returns/vouch/{new_phone.id}"
    assert client.post(url, json={"number": "00"}).status_code == 401

    answers = [say(client, old_phone, uuid.uuid4(), "00") for _ in range(11)]

    assert answers[-1].status_code == 429


def test_numbers_are_two_digits_and_well_spread():
    numbers = {return_vouch.number_for(uuid.UUID(int=n)) for n in range(2000)}

    assert numbers == {f"{n:02d}" for n in range(100)}
