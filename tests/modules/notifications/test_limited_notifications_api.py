"""What a limited session sees and marks among the notices (AU1), through the API.

Only notices about work begun after its return opened. A new notice about
the owner's old deal, or about the account itself, is the owner's: hidden,
not counted, and never marked read by anyone but them.
"""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.modules.auth import service
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import AccountReturn
from app.modules.auth.models.creator import Creator
from app.modules.campaigns.models import Application
from app.modules.notifications.models import Notification
from tests.factories import build_campaign, build_creator

URL = "/api/v1/notifications"


@pytest.fixture
def creator(db) -> Creator:
    made = build_creator(db, handle=f"l{uuid.uuid4().hex[:12]}")
    db.add(made)
    db.commit()
    return made


@pytest.fixture
def back(db, clock, creator) -> AccountReturn:
    found = AccountReturn(
        account_id=creator.account_id,
        trigger="code_gap",
        band="stranger_possible",
        opened_at=clock.now,
        last_code_login_before=clock.now - timedelta(days=120),
    )
    db.add(found)
    db.commit()
    return found


@pytest.fixture
def notices(db, clock, creator, back) -> dict[str, uuid.UUID]:
    """One notice of each kind, every one of them newer than the return."""
    before, after = clock.now - timedelta(days=1), clock.now + timedelta(hours=1)

    def work(campaign_at, applied_at):
        campaign = build_campaign(db, created_at=campaign_at, updated_at=campaign_at)
        db.add(campaign)
        db.flush()
        applied = Application(
            campaign_id=campaign.id,
            creator_id=creator.id,
            pitch="I film street food in Madurai and would love to show your sweets.",
            quoted_amount_paise=500_000,
            status_changed_at=applied_at,
            created_at=applied_at,
            updated_at=applied_at,
        )
        db.add(applied)
        db.flush()
        return campaign.id, applied.id

    old = work(before, before)
    # Applied since, to a campaign that was already there.
    mixed = work(before, after)
    new = work(after, after)
    links = {
        "old_deal": old,
        "old_campaign": (old[0], None),
        "old_application": (None, old[1]),
        "mixed": mixed,
        "account": (None, None),
        "new": new,
    }
    rows = {
        name: Notification(
            account_id=creator.account_id,
            notification_type="application_accepted",
            campaign_id=campaign_id,
            application_id=application_id,
            details={},
            created_at=after + timedelta(minutes=number),
            updated_at=after,
        )
        for number, (name, (campaign_id, application_id)) in enumerate(links.items())
    }
    db.add_all(rows.values())
    db.commit()
    return {name: row.id for name, row in rows.items()}


def headers(db, creator, now, return_id=None) -> dict[str, str]:
    made = service.issue_session(
        db,
        db.get_one(Account, creator.account_id),
        uuid.uuid4(),
        now,
        untrusted_return_id=return_id,
    )
    db.commit()
    return {"Authorization": f"Bearer {made.access_token}"}


@pytest.fixture
def stranger(db, clock, creator, back):
    return headers(db, creator, clock.now, back.id)


@pytest.fixture
def owner(db, clock, creator):
    return headers(db, creator, clock.now)


def unread(db, notices) -> set[str]:
    db.expire_all()
    left = set(
        db.scalars(
            select(Notification.id).where(
                Notification.id.in_(notices.values()), Notification.read_at.is_(None)
            )
        )
    )
    return {name for name, found in notices.items() if found in left}


def test_a_brand_s_notice_to_its_team_is_not_the_new_holder_s(
    client, db, notices, stranger, owner
):
    """Even about work begun since: a limited sign-in is on nobody's team."""
    db.get_one(Notification, notices["new"]).details = {
        "for_brand_id": str(uuid.uuid4()),
        "for_brand_name": "Madurai Sweets",
    }
    db.commit()

    assert client.get(URL, headers=stranger).json()["items"] == []
    assert client.get(f"{URL}/unread-count", headers=stranger).json()["unread"] == 0
    assert len(client.get(URL, headers=owner).json()["items"]) == len(notices)


def test_it_sees_and_counts_only_work_begun_since(client, notices, stranger, owner):
    seen = client.get(URL, headers=stranger).json()["items"]
    count = client.get(f"{URL}/unread-count", headers=stranger).json()["unread"]

    assert [item["id"] for item in seen] == [str(notices["new"])]
    assert count == 1
    assert len(client.get(URL, headers=owner).json()["items"]) == len(notices)
    assert client.get(f"{URL}/unread-count", headers=owner).json()["unread"] == len(
        notices
    )


def test_marking_all_read_leaves_the_owners_alerts_unread(client, db, notices, stranger):
    marked = client.post(f"{URL}/read-all", headers=stranger).json()["marked_read"]

    assert marked == 1
    assert unread(db, notices) == set(notices) - {"new"}


@pytest.mark.parametrize(
    "name", ["old_deal", "old_campaign", "old_application", "mixed", "account"]
)
def test_the_owners_notice_reads_as_not_found(client, db, notices, stranger, name):
    answer = client.post(f"{URL}/{notices[name]}/read", headers=stranger)

    assert answer.status_code == 404
    assert name in unread(db, notices)


def test_its_own_it_may_mark(client, db, notices, stranger):
    answer = client.post(f"{URL}/{notices['new']}/read", headers=stranger)

    assert answer.status_code == 200, answer.text
    assert "new" not in unread(db, notices)


def test_work_begun_at_the_very_moment_of_the_return_is_its_own(
    client, db, clock, creator, stranger
):
    campaign = build_campaign(db, created_at=clock.now, updated_at=clock.now)
    db.add(campaign)
    db.flush()
    notice = Notification(
        account_id=creator.account_id,
        notification_type="application_accepted",
        campaign_id=campaign.id,
        details={},
        created_at=clock.now,
        updated_at=clock.now,
    )
    db.add(notice)
    db.commit()

    seen = client.get(URL, headers=stranger).json()["items"]

    assert [item["id"] for item in seen] == [str(notice.id)]
