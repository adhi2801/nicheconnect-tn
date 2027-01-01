"""What someone who leaves a team, or hands it over, must not leave behind (C21)."""

from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.modules.auth import brand_access
from app.modules.auth.models.account import Account
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.brand_team import (
    HANDOVER_OFFER_LIFETIME,
    BrandHandoverOffer,
    BrandInvite,
    BrandMember,
)
from app.modules.me import handover_service, team_service
from app.modules.me.exceptions import TeamChangeNotAllowed
from tests.modules.me import test_team_api as team
from tests.modules.me.test_team_piece2_api import accept as take_over
from tests.modules.me.test_team_piece2_api import offer
from tests.step_up import with_code

owner = team.owner


def invited(client, db, clock, sender, role: str):
    """Somebody invited in `role` who has not answered yet, and how they answer."""
    person, phone = team.person(db, clock)
    headers = sender.headers
    if role == "admin":
        headers = with_code(
            client, headers, "change_team", change=f"invite:{phone}:admin"
        )
    made = client.post(
        team.INVITES,
        json={"phone": phone, "role": role, "first_name": "Mani"},
        headers=headers,
    )
    assert made.status_code == 201, made.text
    url = f"{team.MY_INVITES}/{made.json()['id']}/accept"
    return lambda: client.post(url, json={}, headers=person.headers)


def hand_over(client, owner, taker, *, keep: bool):
    """The brand passes to them; the former owner stays as an admin, or goes."""
    assert offer(client, owner, taker.member_id).status_code == 201
    handed = take_over(client, taker, keep=keep)
    assert handed.status_code == 200, handed.text


@pytest.mark.parametrize(
    ("role", "keep", "status"),
    [
        ("admin", False, 404),
        ("campaigns", False, 404),
        # Kept on as an admin they may still fill a seat, never make an admin.
        ("admin", True, 404),
        ("campaigns", True, 201),
    ],
)
def test_a_former_owners_open_invites_stand_only_if_they_could_send_them_now(
    client, db, clock, owner, role, keep, status
):
    taker = team.join(client, db, clock, owner, "admin", "Kavi")
    accept = invited(client, db, clock, owner, role)

    hand_over(client, owner, taker, keep=keep)

    assert accept().status_code == status


def test_a_removed_admins_open_invites_end_with_them(client, db, clock, owner):
    admin = team.join(client, db, clock, owner, "admin", "Kavi")
    accept = invited(client, db, clock, admin, "campaigns")
    kept = invited(client, db, clock, owner, "campaigns")
    removed = client.delete(
        f"{team.TEAM}/members/{admin.member_id}",
        headers=with_code(
            client, owner.headers, "change_team", change=f"remove:{admin.member_id}"
        ),
    )
    assert removed.status_code in (200, 204), removed.text

    team.problem(accept(), 404, "team_invite_not_found")
    assert kept().status_code == 201


def test_a_role_lost_a_moment_ago_changes_no_team(client, db, clock, owner):
    """Read before the team's lock, it must be read again under it."""
    admin = team.join(client, db, clock, owner, "admin", "Kavi")
    _, phone = team.person(db, clock)
    account = db.get_one(Account, admin.account_id)
    brand = db.scalars(select(Brand).where(Brand.account_id == owner.account_id)).one()
    access = brand_access.access_in(db, account, brand.id)
    team_service.leave(db, account, brand.id, clock.now)

    with pytest.raises(TeamChangeNotAllowed):
        team_service.invite(
            db, access, account, phone, "campaigns", "Mani", None, clock.now
        )


@pytest.mark.parametrize("change", ["finance", "admin"])
def test_an_invite_is_over_only_once_its_sender_could_not_send_it(
    client, db, clock, owner, change
):
    """An admin made something less, and one who is still an admin."""
    admin = team.join(client, db, clock, owner, "admin", "Kavi")
    accept = invited(client, db, clock, admin, "campaigns")
    changed = client.patch(
        f"{team.TEAM}/members/{admin.member_id}",
        json={"role": change},
        headers=with_code(
            client,
            owner.headers,
            "change_team",
            change=f"role:{admin.member_id}:{change}",
        )
        if change != "admin"
        else owner.headers,
    )
    assert changed.status_code == 200, changed.text

    assert accept().status_code == (201 if change == "admin" else 404)


def test_an_invite_whose_sender_has_gone_is_shown_to_nobody_and_makes_room(
    client, db, clock, owner
):
    admin = team.join(client, db, clock, owner, "admin", "Kavi")
    person, phone = team.person(db, clock)
    body = {"phone": phone, "role": "finance", "first_name": "Mani"}
    sent = client.post(team.INVITES, json=body, headers=admin.headers)
    assert sent.status_code == 201, sent.text
    account = db.get_one(Account, admin.account_id)
    brand = db.scalars(select(Brand).where(Brand.account_id == owner.account_id)).one()
    team_service.leave(db, account, brand.id, clock.now)

    assert client.get(team.TEAM, headers=owner.headers).json()["invites"] == []
    assert client.get(team.MY_INVITES, headers=person.headers).json() == []
    again = client.post(team.INVITES, json=body, headers=owner.headers)
    assert again.status_code == 201, again.text
    assert len(client.get(team.MY_INVITES, headers=person.headers).json()) == 1


def test_a_code_spent_on_a_role_lost_meanwhile_makes_no_admin(
    client, db, clock, owner, monkeypatch
):
    """The brand handed over between the former owner's code and the lock."""
    taker = team.join(client, db, clock, owner, "admin", "Kavi")
    other = team.join(client, db, clock, owner, "campaigns", "Mani")
    account = db.get_one(Account, owner.account_id)
    brand = db.scalars(select(Brand).where(Brand.account_id == owner.account_id)).one()
    access = brand_access.access_in(db, account, brand.id)
    hand_over(client, owner, taker, keep=False)
    monkeypatch.setattr(team_service.step_ups, "consume", lambda *_: None)
    _, phone = team.person(db, clock)

    for attempt in (
        lambda: team_service.invite(
            db, access, account, phone, "admin", "Mani", "1", clock.now
        ),
        lambda: team_service.change_role(
            db, access, account, other.member_id, "admin", "1", clock.now
        ),
        lambda: team_service.remove(db, access, account, other.member_id, "1", clock.now),
        lambda: team_service.revoke_invite(
            db, access, account, other.member_id, clock.now
        ),
    ):
        with pytest.raises(TeamChangeNotAllowed):
            attempt()


def test_a_former_owner_kept_as_an_admin_makes_no_admin_with_an_old_code(
    client, db, clock, owner, monkeypatch
):
    taker = team.join(client, db, clock, owner, "admin", "Kavi")
    other = team.join(client, db, clock, owner, "campaigns", "Mani")
    account = db.get_one(Account, owner.account_id)
    brand = db.scalars(select(Brand).where(Brand.account_id == owner.account_id)).one()
    access = brand_access.access_in(db, account, brand.id)
    hand_over(client, owner, taker, keep=True)
    monkeypatch.setattr(team_service.step_ups, "consume", lambda *_: None)
    _, phone = team.person(db, clock)

    with pytest.raises(TeamChangeNotAllowed):
        team_service.invite(db, access, account, phone, "admin", "M", "1", clock.now)
    with pytest.raises(TeamChangeNotAllowed):
        team_service.change_role(
            db, access, account, other.member_id, "admin", "1", clock.now
        )


def _role(client, owner, member_id, role: str) -> None:
    changed = client.patch(
        f"{team.TEAM}/members/{member_id}",
        json={"role": role},
        headers=with_code(
            client, owner.headers, "change_team", change=f"role:{member_id}:{role}"
        ),
    )
    assert changed.status_code == 200, changed.text


@pytest.mark.parametrize("left", ["role", "team", "removed"])
def test_an_ended_invite_does_not_come_back_with_its_senders_role(
    client, db, clock, owner, left
):
    admin = team.join(client, db, clock, owner, "admin", "Kavi")
    accept = invited(client, db, clock, admin, "campaigns")
    account = db.get_one(Account, admin.account_id)
    brand = db.scalars(select(Brand).where(Brand.account_id == owner.account_id)).one()
    if left == "role":
        _role(client, owner, admin.member_id, "finance")
        _role(client, owner, admin.member_id, "admin")
    else:
        if left == "team":
            team_service.leave(db, account, brand.id, clock.now)
        else:
            gone = client.delete(
                f"{team.TEAM}/members/{admin.member_id}",
                headers=with_code(
                    client,
                    owner.headers,
                    "change_team",
                    change=f"remove:{admin.member_id}",
                ),
            )
            assert gone.status_code == 204, gone.text
        db.add(
            BrandMember(
                brand_id=brand.id,
                account_id=account.id,
                role="admin",
                first_name="Kavi",
                created_at=clock.now,
                updated_at=clock.now,
            )
        )
        db.flush()

    team.problem(accept(), 404, "team_invite_not_found")


def test_an_invite_ended_by_a_hand_over_stays_ended_if_the_brand_comes_back(
    client, db, clock, owner
):
    taker = team.join(client, db, clock, owner, "admin", "Kavi")
    accept = invited(client, db, clock, owner, "finance")
    hand_over(client, owner, taker, keep=False)
    brand = db.scalars(select(Brand).where(Brand.account_id == taker.account_id)).one()
    brand.account_id = owner.account_id
    db.flush()

    team.problem(accept(), 404, "team_invite_not_found")


def test_only_the_invites_of_whoever_lost_the_role_end(client, db, clock, owner):
    admin = team.join(client, db, clock, owner, "admin", "Kavi")
    other = team.join(client, db, clock, owner, "admin", "Mani")
    invited(client, db, clock, admin, "campaigns")
    kept = [
        invited(client, db, clock, other, "campaigns"),
        invited(client, db, clock, owner, "campaigns"),
    ]
    _role(client, owner, admin.member_id, "finance")

    ended = db.scalars(select(BrandInvite).where(BrandInvite.revoked_at.is_not(None)))
    assert [i.invited_by_account_id for i in ended] == [admin.account_id]
    assert [accept().status_code for accept in kept] == [201, 201]


@pytest.mark.parametrize("field", ["suspended_at", "deleted_at"])
def test_an_invite_cannot_be_used_while_its_sender_is_suspended_or_gone(
    client, db, clock, owner, field
):
    admin = team.join(client, db, clock, owner, "admin", "Kavi")
    accept = invited(client, db, clock, admin, "campaigns")
    db.execute(
        update(Account)
        .where(Account.id == admin.account_id)
        .values(
            {"suspended_at": clock.now, "suspension_reason": "non_payment"}
            if field == "suspended_at"
            else {
                "deletion_requested_at": clock.now - timedelta(days=30),
                "deletion_takes_effect_at": clock.now,
                "deleted_at": clock.now,
                "phone": None,
            }
        )
    )

    team.problem(accept(), 404, "team_invite_not_found")
    assert client.get(team.TEAM, headers=owner.headers).json()["invites"] == []

    if field == "suspended_at":  # lifted, it stands again: they may send it again
        db.execute(
            update(Account)
            .where(Account.id == admin.account_id)
            .values(suspended_at=None, suspension_reason=None)
        )
        assert accept().status_code == 201


def test_a_former_owner_cannot_withdraw_the_new_owners_offer(client, db, clock, owner):
    """Let in as the owner a moment before the brand changed hands."""
    taker = team.join(client, db, clock, owner, "admin", "Kavi")
    other = team.join(client, db, clock, owner, "campaigns", "Mani")
    account = db.get_one(Account, owner.account_id)
    brand = db.scalars(select(Brand).where(Brand.account_id == owner.account_id)).one()
    access = brand_access.access_in(db, account, brand.id)
    hand_over(client, owner, taker, keep=False)
    db.add(
        BrandHandoverOffer(
            brand_id=brand.id,
            member_id=other.member_id,
            offered_by_account_id=taker.account_id,
            first_name="Kavi",
            expires_at=clock.now + HANDOVER_OFFER_LIFETIME,
            created_at=clock.now,
            updated_at=clock.now,
        )
    )
    db.flush()

    with pytest.raises(TeamChangeNotAllowed):
        handover_service.withdraw(db, access, account, clock.now)


def _suspend(db, account_id, now) -> None:
    db.execute(
        update(Account)
        .where(Account.id == account_id)
        .values(suspended_at=now, suspension_reason="non_payment")
    )


def test_a_suspended_senders_invite_is_shown_to_nobody_and_makes_room(
    client, db, clock, owner
):
    admin = team.join(client, db, clock, owner, "admin", "Kavi")
    person, phone = team.person(db, clock)
    body = {"phone": phone, "role": "finance", "first_name": "Mani"}
    assert client.post(team.INVITES, json=body, headers=admin.headers).status_code == 201
    _suspend(db, admin.account_id, clock.now)

    assert client.get(team.MY_INVITES, headers=person.headers).json() == []
    again = client.post(team.INVITES, json=body, headers=owner.headers)
    assert again.status_code == 201, again.text
    [shown] = client.get(team.MY_INVITES, headers=person.headers).json()
    assert shown["id"] == again.json()["id"]


def test_one_persons_role_changing_ends_nobody_elses_invite(client, db, clock, owner):
    """Not even a suspended admin's, which stands again once that is lifted."""
    admin = team.join(client, db, clock, owner, "admin", "Kavi")
    other = team.join(client, db, clock, owner, "campaigns", "Mani")
    accept = invited(client, db, clock, admin, "campaigns")
    _suspend(db, admin.account_id, clock.now)
    team_service.leave(
        db,
        db.get_one(Account, other.account_id),
        db.scalars(select(Brand.id).where(Brand.account_id == owner.account_id)).one(),
        clock.now,
    )
    db.execute(
        update(Account)
        .where(Account.id == admin.account_id)
        .values(suspended_at=None, suspension_reason=None)
    )

    assert accept().status_code == 201
