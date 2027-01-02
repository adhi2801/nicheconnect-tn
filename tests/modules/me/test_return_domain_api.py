"""A limited brand proving the account is theirs with its website's domain (AU1)."""

import uuid
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.modules.auth import service
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import AccountReturn
from app.modules.auth.models.auth_session import AuthSession
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.device_token import DeviceToken
from app.modules.auth.models.passkey import PasskeyReset
from app.modules.profiles import brand_domains, return_domain
from app.modules.profiles.brand_domain_models import BrandDomain
from app.modules.profiles.domain_lookup import FakeDomainLookup, ResolverAnswer
from tests.factories import build_brand, create_account, unique_test_phone

ME = "/api/v1/auth/me"
PROOF = "/api/v1/me/returns/confirm/domain"
SEALED = "/api/v1/brands/me"
LONG_BEFORE = timedelta(days=100)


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


def open_return(db, account, now: datetime) -> AccountReturn:
    found = AccountReturn(
        account_id=account.id,
        trigger="code_gap",
        band="stranger_possible",
        opened_at=now,
        last_code_login_before=now - LONG_BEFORE,
    )
    db.add(found)
    db.commit()
    return found


@pytest.fixture
def brand(db, clock) -> Brand:
    account = create_account(db, "brand", phone=unique_test_phone())
    account.last_code_login_at = clock.now - LONG_BEFORE
    made = build_brand(db, account_id=account.id)
    db.add(made)
    db.commit()
    return made


@pytest.fixture
def account(db, brand) -> Account:
    return db.get_one(Account, brand.account_id)


@pytest.fixture
def domain(db, clock, brand) -> BrandDomain:
    """Verified long before the brand went away."""
    then = clock.now - LONG_BEFORE
    made = BrandDomain(
        brand_id=brand.id,
        domain=f"sweets{uuid.uuid4().hex[:8]}.in",
        token=brand_domains.new_token(),
        status="verified",
        claimed_at=then,
        token_expires_at=then + brand_domains.TOKEN_LIFETIME,
        verified_at=then,
        last_checked_at=clock.now,
        last_found_at=clock.now,
        last_result="found",
    )
    db.add(made)
    db.commit()
    return made


@pytest.fixture
def back(db, clock, account) -> AccountReturn:
    return open_return(db, account, clock.now)


@pytest.fixture
def phone(db, clock, account, domain, back) -> Login:
    return sign_in(db, account, clock.now, back.id)


@pytest.fixture
def dns() -> FakeDomainLookup:
    return FakeDomainLookup()


def shown(client, login: Login) -> dict:
    response = client.get(PROOF, headers=login.headers)
    assert response.status_code == 200, response.text
    return response.json()


def ask(client, login: Login) -> dict:
    response = client.post(PROOF, headers=login.headers)
    assert response.status_code == 202, response.text
    return response.json()


def run(db, dns, clock) -> int:
    proven = return_domain.run_checks(lambda: nullcontext(db), dns, clock.now)
    db.expire_all()
    return proven


def limited(client, login: Login) -> bool:
    return client.get(ME, headers=login.headers).json()["limited"] is not None


def test_the_record_found_makes_it_an_ordinary_sign_in(
    client, db, clock, account, phone, back, dns
):
    assert client.get(SEALED, headers=phone.headers).status_code == 403
    record = shown(client, phone)
    dns.publish(record["record_name"], record["record_value"])
    assert record["check_waiting"] is False
    assert ask(client, phone)["check_waiting"] is True

    assert run(db, dns, clock) == 1

    # The token it already holds, at once; and what is renewed from it.
    assert not limited(client, phone)
    assert client.get(SEALED, headers=phone.headers).status_code == 200
    renewed = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": phone.refresh_token}
    )
    assert renewed.json()["limited"] is False
    settled = db.get_one(AccountReturn, back.id)
    assert (settled.closed_by, settled.closed_at) == ("domain", clock.now)
    assert db.get_one(Account, account.id).last_code_login_at == clock.now


def test_every_other_sign_in_the_return_let_in_ends(
    client, db, clock, account, phone, back, dns
):
    stranger = sign_in(db, account, clock.now, back.id)
    db.add(
        DeviceToken(
            account_id=account.id,
            session_id=stranger.id,
            token=uuid.uuid4().hex * 5,
            platform="android",
            last_seen_at=clock.now,
        )
    )
    db.commit()
    dns.publish(shown(client, phone)["record_name"], shown(client, phone)["record_value"])
    ask(client, phone)

    run(db, dns, clock)

    assert client.get(ME, headers=stranger.headers).status_code == 401
    assert not limited(client, phone)
    assert not db.scalars(
        select(DeviceToken).where(DeviceToken.session_id == stranger.id)
    ).all()


def test_an_older_sign_in_still_live_is_untouched(client, db, clock, account, phone, dns):
    before = sign_in(db, account, clock.now - timedelta(minutes=5))
    dns.publish(shown(client, phone)["record_name"], shown(client, phone)["record_value"])
    ask(client, phone)

    run(db, dns, clock)

    assert client.get(ME, headers=before.headers).status_code == 200


def test_the_record_from_when_the_domain_was_verified_proves_nothing(
    client, db, clock, phone, domain, dns
):
    """It has been in public DNS all along, for anyone who signs in to use."""
    dns.publish(
        brand_domains.record_name(domain.domain),
        brand_domains.record_value(domain.token),
        return_domain.VALUE_PREFIX + domain.token,
    )
    ask(client, phone)

    assert run(db, dns, clock) == 0
    assert limited(client, phone)
    assert shown(client, phone)["check_waiting"] is False  # so it may ask again


def test_one_sign_ins_record_does_nothing_for_another(
    client, db, clock, account, phone, back, dns
):
    """The owner's record is public: a stranger signed in too must gain nothing
    by it, nor change it by asking for theirs."""
    stranger = sign_in(db, account, clock.now, back.id)
    owners = shown(client, phone)
    assert shown(client, stranger)["record_value"] != owners["record_value"]
    ask(client, stranger)
    assert shown(client, phone)["record_value"] == owners["record_value"]
    dns.publish(owners["record_name"], owners["record_value"])

    assert run(db, dns, clock) == 0
    assert limited(client, stranger)

    ask(client, phone)
    assert run(db, dns, clock) == 1
    assert not limited(client, phone)


def test_the_record_is_not_the_same_for_a_later_return():
    session, domain = uuid.uuid4(), "ammasweets.in"
    first = return_domain.value_for(session, uuid.uuid4(), domain)

    assert first != return_domain.value_for(session, uuid.uuid4(), domain)
    assert first.startswith("nicheconnect-account-proof=")
    assert len(first.removeprefix(return_domain.VALUE_PREFIX)) == 26


@pytest.mark.parametrize(
    "answers",
    [
        pytest.param("one", id="only one resolver sees it"),
        pytest.param("down", id="one resolver cannot be asked"),
    ],
)
def test_both_resolvers_must_see_it(client, db, clock, phone, dns, answers):
    record = shown(client, phone)
    seen = ResolverAnswer(values=(record["record_value"],))
    other = ResolverAnswer(values=() if answers == "one" else None)
    dns.records[record["record_name"]] = [seen, other]
    ask(client, phone)

    assert run(db, dns, clock) == 0
    assert limited(client, phone)


def test_nobody_is_looked_up_who_did_not_ask(client, db, clock, phone, dns):
    record = shown(client, phone)
    dns.publish(record["record_name"], record["record_value"])

    assert run(db, dns, clock) == 0
    assert dns.asked == []
    assert limited(client, phone)


def test_a_check_still_waits_after_the_sign_in_is_renewed(client, db, clock, phone, dns):
    record = shown(client, phone)
    dns.publish(record["record_name"], record["record_value"])
    ask(client, phone)
    clock.advance(timedelta(seconds=20))
    renewed = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": phone.refresh_token}
    ).json()

    assert run(db, dns, clock) == 1

    headers = {"Authorization": f"Bearer {renewed['access_token']}"}
    assert client.get(ME, headers=headers).json()["limited"] is None


@pytest.mark.parametrize("what", ["since", "lapsed", "withdrawn"])
def test_only_a_domain_verified_before_and_still_verified_counts(
    client, db, clock, domain, phone, back, what
):
    if what == "since":
        domain.verified_at = back.opened_at
    elif what == "lapsed":
        domain.status, domain.lapsed_at = "lapsed", clock.now
        domain.consecutive_absent = 3
    else:
        db.delete(domain)
    db.commit()

    for response in (
        client.get(PROOF, headers=phone.headers),
        client.post(PROOF, headers=phone.headers),
    ):
        assert response.status_code == 404
        assert response.json()["code"] == "domain_proof_unavailable"


def test_another_brands_domain_proves_nothing_here(client, db, clock, domain):
    """`domain` is another brand's, verified long before this one's return."""
    account = create_account(db, "brand", phone=unique_test_phone())
    db.add(build_brand(db, account_id=account.id, email="other@example.com"))
    db.commit()
    login = sign_in(db, account, clock.now, open_return(db, account, clock.now).id)

    for response in (
        client.get(PROOF, headers=login.headers),
        client.post(PROOF, headers=login.headers),
    ):
        assert response.status_code == 404
        assert response.json()["code"] == "domain_proof_unavailable"


def test_a_domain_lost_between_asking_and_the_check_proves_nothing(
    client, db, clock, domain, phone, back, dns
):
    record = shown(client, phone)
    dns.publish(record["record_name"], record["record_value"])
    ask(client, phone)
    domain.verified_at = back.opened_at + timedelta(seconds=1)
    domain.last_found_at = domain.verified_at
    db.commit()

    assert run(db, dns, clock) == 0
    assert limited(client, phone)


def test_a_sign_in_that_ended_before_the_check_stays_ended(client, db, clock, phone, dns):
    record = shown(client, phone)
    dns.publish(record["record_name"], record["record_value"])
    ask(client, phone)
    asked = return_domain._waiting(db, clock.now)
    client.post("/api/v1/auth/logout", json={"refresh_token": phone.refresh_token})

    assert return_domain._apply(db, asked[0], True, clock.now) is False
    assert run(db, dns, clock) == 0
    assert client.get(ME, headers=phone.headers).status_code == 401


def test_a_waiting_passkey_reset_is_cancelled(client, db, clock, account, phone, dns):
    """Whoever asked for it may not be the owner."""
    db.add(
        PasskeyReset(
            account_id=account.id,
            requested_at=clock.now,
            takes_effect_at=clock.now + timedelta(days=7),
        )
    )
    db.commit()
    record = shown(client, phone)
    dns.publish(record["record_name"], record["record_value"])
    ask(client, phone)

    run(db, dns, clock)

    assert not db.scalars(
        select(PasskeyReset).where(PasskeyReset.account_id == account.id)
    ).all()


def test_a_return_its_owner_locked_is_settled_by_it_too(
    client, db, clock, phone, back, dns
):
    back.locked_at = clock.now
    db.commit()
    record = shown(client, phone)
    dns.publish(record["record_name"], record["record_value"])
    ask(client, phone)

    assert run(db, dns, clock) == 1


def test_an_ordinary_sign_in_has_nothing_to_prove(client, db, clock, account, domain):
    login = sign_in(db, account, clock.now)

    for response in (
        client.get(PROOF, headers=login.headers),
        client.post(PROOF, headers=login.headers),
    ):
        assert response.status_code == 409
        assert response.json()["code"] == "domain_proof_not_needed"


def test_a_creator_has_no_domain_to_prove_with(client, db, clock):
    creator = create_account(db, "creator", phone=unique_test_phone())
    login = sign_in(db, creator, clock.now, open_return(db, creator, clock.now).id)

    assert client.get(PROOF, headers=login.headers).status_code == 404


def test_it_needs_a_sign_in(client):
    assert client.get(PROOF).status_code == 401
    assert client.post(PROOF).status_code == 401


def test_a_stranger_cannot_use_up_the_owners_checks(
    client, db, clock, account, phone, back
):
    stranger = sign_in(db, account, clock.now, back.id)
    codes = [client.post(PROOF, headers=stranger.headers).status_code for _ in range(6)]
    assert codes == [202] * 5 + [429]

    ask(client, phone)


def test_a_run_looks_up_twenty_and_leaves_the_rest_waiting(
    client, db, clock, account, phone, back, dns, monkeypatch
):
    monkeypatch.setattr(return_domain, "BATCH_SIZE", 1)
    second = sign_in(db, account, clock.now, back.id)
    ask(client, phone)
    clock.advance(timedelta(seconds=1))
    ask(client, second)

    run(db, dns, clock)

    waiting = db.scalars(
        select(AuthSession.family_id).where(
            AuthSession.account_id == account.id,
            AuthSession.domain_check_requested_at.is_not(None),
        )
    ).all()
    assert waiting == [second.id]


def test_one_look_up_that_breaks_never_stops_the_rest(
    client, db, clock, account, phone, back, dns, monkeypatch
):
    other = sign_in(db, account, clock.now, back.id)
    ask(client, phone)
    clock.advance(timedelta(seconds=1))
    ask(client, other)
    record = shown(client, other)
    dns.publish(record["record_name"], record["record_value"])
    look, calls = dns.txt, []

    def breaks(name: str):
        calls.append(name)
        if len(calls) == 1:
            raise RuntimeError("an error nobody planned for")
        return look(name)

    monkeypatch.setattr(dns, "txt", breaks)

    assert run(db, dns, clock) == 1
    assert not limited(client, other)
