"""A brand hears when a member's sign-in is in question (AU1)."""

from contextlib import nullcontext
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.modules.auth import return_service
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import AccountReturn, AccountReturnAlert
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.brand_team import BrandMember
from app.modules.me import return_team_alerts
from app.modules.me.return_team_alerts import TeamAlertRun, tell_teams
from app.modules.notifications.models import Notification
from app.modules.notifications.preference_models import URGENT_TYPES
from tests.modules.me import test_team_api as team
from tests.modules.me.test_team_piece2_api import shown_to
from tests.query_counts import count_queries

owner = team.owner
KIND = "team_sign_in_unusual"


@pytest.fixture(autouse=True)
def limiting(monkeypatch):
    monkeypatch.setattr(settings, "account_returns_enforce", True)


@pytest.fixture
def admin(client, db, clock, owner):
    return team.join(client, db, clock, owner, "admin", "Mani")


@pytest.fixture
def finance(client, db, clock, owner):
    return team.join(client, db, clock, owner, "finance", "Kavi")


def comes_back(db, clock, user) -> AccountReturn:
    """They sign in by code after far too long."""
    account = db.get_one(Account, user.account_id)
    account.last_code_login_at = clock.now - timedelta(days=200)
    opened = return_service.on_code_sign_in(db, account, clock.now, pass_shown=None)
    db.commit()
    return db.get_one(AccountReturn, opened)


def run(db, clock) -> TeamAlertRun:
    return tell_teams(lambda: nullcontext(db), clock.now)


def heard(db, user) -> list[dict]:
    return [
        row.details
        for row in db.scalars(
            select(Notification).where(
                Notification.account_id == user.account_id,
                Notification.notification_type == KIND,
            )
        )
    ]


def test_the_owner_and_admins_hear_of_a_member_and_nobody_else(
    client, db, clock, owner, admin, finance
):
    comes_back(db, clock, finance)

    assert run(db, clock) == TeamAlertRun(told=1)

    assert (len(heard(db, owner)), len(heard(db, admin))) == (1, 1)
    assert heard(db, finance) == []
    shown = shown_to(client, owner, KIND)
    assert (shown["whose"], shown["unusual_first_name"]) == ("member", "Kavi")
    assert "unusual_member_id" not in shown


def test_the_admins_hear_of_the_owner(db, clock, owner, admin, finance):
    comes_back(db, clock, owner)

    run(db, clock)

    (told,) = heard(db, admin)
    assert told["whose"] == "owner"
    assert heard(db, owner) == heard(db, finance) == []


def test_an_admin_is_not_told_of_their_own(db, clock, owner, admin, finance):
    """It would tell whoever is holding their number that it was noticed."""
    comes_back(db, clock, admin)

    run(db, clock)

    assert len(heard(db, owner)) == 1
    assert heard(db, admin) == []


def test_they_are_told_once(db, clock, owner, admin, finance):
    comes_back(db, clock, finance)

    assert run(db, clock).told == 1
    clock.advance(timedelta(minutes=5))
    assert run(db, clock) == TeamAlertRun()

    assert len(heard(db, owner)) == 1


def test_one_settled_before_the_job_ran_worries_nobody(db, clock, owner, admin, finance):
    found = comes_back(db, clock, finance)
    found.closed_at, found.closed_by = clock.now, "passkey"
    db.commit()

    assert run(db, clock) == TeamAlertRun(settled=1)

    assert heard(db, owner) == []
    of_the_team = select(AccountReturnAlert.id).where(
        AccountReturnAlert.channel == "team"
    )
    assert db.scalars(of_the_team).all() == []


@pytest.mark.parametrize("how", ["ended", "moved"])
def test_one_nobody_proved_is_still_told(db, clock, owner, admin, finance, how):
    """Ending the sign-in, or leaving the number, says nothing of whose it was."""
    found = comes_back(db, clock, finance)
    found.closed_at, found.closed_by = clock.now, how
    db.commit()

    assert run(db, clock) == TeamAlertRun(told=1)

    assert len(heard(db, owner)) == 1


def test_one_replaced_by_a_later_stranger_is_told_once(db, clock, owner, admin, finance):
    found = comes_back(db, clock, finance)
    found.closed_at, found.closed_by = clock.now, "superseded"
    db.commit()

    assert run(db, clock) == TeamAlertRun(settled=1)

    assert heard(db, owner) == []


def test_someone_who_left_the_team_is_nobody_s_worry(db, clock, owner, admin, finance):
    member = db.scalars(
        select(BrandMember).where(BrandMember.account_id == finance.account_id)
    ).one()
    member.removed_at = clock.now
    db.commit()

    comes_back(db, clock, finance)

    assert run(db, clock) == TeamAlertRun()
    assert heard(db, owner) == []


def test_one_who_leaves_before_the_job_runs_is_nobody_s_worry(
    db, clock, owner, admin, finance
):
    comes_back(db, clock, finance)
    member = db.scalars(
        select(BrandMember).where(BrandMember.account_id == finance.account_id)
    ).one()
    member.removed_at = clock.now
    db.commit()

    run(db, clock)

    assert heard(db, owner) == heard(db, admin) == []


def test_nobody_can_mute_it():
    assert KIND in URGENT_TYPES


def test_a_brand_with_no_team_and_a_creator_leave_nothing_to_tell(db, clock, owner):
    comes_back(db, clock, owner)
    comes_back(db, clock, team.make_creator(db, clock))
    assert run(db, clock) == TeamAlertRun()


def test_a_suspended_owner_hears_nothing(db, clock, owner, admin, finance):
    account = db.get_one(Account, owner.account_id)
    account.suspended_at, account.suspension_reason = clock.now, "other"
    db.commit()
    comes_back(db, clock, finance)

    run(db, clock)

    assert (len(heard(db, owner)), len(heard(db, admin))) == (0, 1)


def test_a_suspended_admin_hears_nothing(db, clock, owner, admin, finance):
    account = db.get_one(Account, admin.account_id)
    account.suspended_at, account.suspension_reason = clock.now, "other"
    db.commit()
    comes_back(db, clock, finance)

    run(db, clock)

    assert (len(heard(db, owner)), len(heard(db, admin))) == (1, 0)


def test_a_member_of_several_brands_is_told_of_in_each_at_no_query_each(
    client, db, clock
):
    def statements(brands: int) -> int:
        member, _ = team.person(db, clock)
        owners = [team.brand_user(db, clock) for _ in range(brands)]
        for each in owners:
            brand = db.scalars(
                select(Brand).where(Brand.account_id == each.account_id)
            ).one()
            db.add(
                BrandMember(
                    brand_id=brand.id,
                    account_id=member.account_id,
                    role="finance",
                    first_name="Kavi",
                )
            )
        db.commit()
        comes_back(db, clock, member)
        with count_queries() as counted:
            assert run(db, clock).told == 1
        assert [len(heard(db, each)) for each in owners] == [1] * brands
        return len(counted)

    assert statements(1) == statements(4)


def test_one_that_breaks_is_passed_over_and_the_rest_are_told(
    db, clock, owner, admin, finance, monkeypatch
):
    """The oldest is taken first, so it would else be taken again and again."""
    comes_back(db, clock, finance)
    clock.advance(timedelta(minutes=1))
    comes_back(db, clock, admin)
    notices = return_team_alerts._notices

    def breaks(session, about):
        if about == finance.account_id:
            raise RuntimeError("an error nobody planned for")
        return notices(session, about)

    monkeypatch.setattr(return_team_alerts, "_notices", breaks)
    assert run(db, clock) == TeamAlertRun(told=1)
    monkeypatch.setattr(return_team_alerts, "_notices", notices)

    assert run(db, clock) == TeamAlertRun(told=1)
