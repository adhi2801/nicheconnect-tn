"""What a limited session sees of campaigns and applications (AU1), through the API.

Only campaigns begun at or after the moment its return opened, and what hangs
from them. An older one is answered as one that does not exist, however new
its applications are; a trusted session of the same account sees everything.
"""

import uuid
from datetime import timedelta

import pytest

from app.modules.auth import agent_tokens, service
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import HOLDS_LIFT_AFTER, AccountReturn
from app.modules.auth.models.agent_token import AgentToken
from app.modules.auth.models.brand_team import BrandMember
from app.modules.campaigns.alert_models import CampaignAlert
from app.modules.campaigns.brief_models import CampaignBriefDraft
from app.modules.campaigns.models import Application, Campaign
from app.modules.campaigns.offer_models import QuoteOffer
from tests.factories import build_brand, build_campaign, build_creator, create_account
from tests.query_counts import queries_for

V1 = "/api/v1"
CAMPAIGNS = f"{V1}/campaigns"
MINE = f"{V1}/applications/me"
ALERTS = f"{V1}/me/campaign-alerts"
PITCH = "I film street food in Madurai and would love to show your sweets."
# Before the return by the least the database can tell, at it, and after it.
BEGAN = {
    "old": -timedelta(microseconds=1),
    "edge": timedelta(0),
    "new": timedelta(hours=1),
}
SHOWN = ["new", "edge"]
OF_CAMPAIGN = ["/applications", "/summary", "/report", "/report.csv"]
OF_APPLICATION = ["", "/offers"]


class World:
    """One brand, one creator, and a campaign of each age with its application.

    Every application is newer than both returns, so only its campaign's age
    can tell an old one from a new one.
    """

    def __init__(self, db, clock):
        self.db, self.opened = db, clock.now
        self.brand = build_brand(db, email=f"b-{uuid.uuid4().hex[:12]}@example.com")
        self.creator = build_creator(db, handle=f"l{uuid.uuid4().hex[:12]}")
        db.add_all([self.brand, self.creator])
        db.flush()
        self.campaigns = {name: self.campaign(BEGAN[name]) for name in BEGAN}
        self.applications = {
            name: self.application(campaign, minutes)
            for minutes, (name, campaign) in enumerate(self.campaigns.items())
        }

    def campaign(self, after: timedelta, **fields) -> Campaign:
        at = self.opened + after
        made = build_campaign(
            self.db,
            **{"brand_id": self.brand.id, "created_at": at, "updated_at": at, **fields},
        )
        self.db.add(made)
        self.db.flush()
        return made

    def application(self, campaign: Campaign, minutes: int, **fields) -> Application:
        at = self.opened + timedelta(hours=2, minutes=minutes)
        made = Application(
            **{
                "campaign_id": campaign.id,
                "creator_id": self.creator.id,
                "pitch": PITCH,
                "quoted_amount_paise": 500_000,
                "status_changed_at": at,
                "created_at": at,
                "updated_at": at,
                **fields,
            }
        )
        self.db.add(made)
        self.db.flush()
        self.db.add(
            QuoteOffer(
                application_id=made.id, side="brand", amount_paise=400_000, made_at=at
            )
        )
        self.db.flush()
        return made

    def limit(self, account_id, band: str = "stranger_possible") -> uuid.UUID:
        """The account's open return, opened at `self.opened`."""
        found = AccountReturn(
            account_id=account_id,
            trigger="code_gap",
            band=band,
            opened_at=self.opened,
            last_code_login_before=self.opened - timedelta(days=40),
            holds_lift_at=(
                self.opened + HOLDS_LIFT_AFTER if band == "stranger_unlawful" else None
            ),
        )
        self.db.add(found)
        self.db.flush()
        return found.id

    def headers(self, account_id, now, return_id=None) -> dict[str, str]:
        made = service.issue_session(
            self.db,
            self.db.get_one(Account, account_id),
            uuid.uuid4(),
            now,
            untrusted_return_id=return_id,
        )
        self.db.commit()
        return {"Authorization": f"Bearer {made.access_token}"}


@pytest.fixture
def world(db, clock) -> World:
    return World(db, clock)


@pytest.fixture
def brand(world, clock) -> dict[str, dict[str, str]]:
    """The brand's trusted and limited sessions."""
    return both(world, clock, world.brand.account_id)


@pytest.fixture
def creator(world, clock) -> dict[str, dict[str, str]]:
    return both(world, clock, world.creator.account_id)


def both(world, clock, account_id) -> dict[str, dict[str, str]]:
    return {
        "trusted": world.headers(account_id, clock.now),
        "limited": world.headers(account_id, clock.now, world.limit(account_id)),
    }


def page(client, url, headers, **params) -> dict:
    answer = client.get(url, headers=headers, params=params)
    assert answer.status_code == 200, answer.text
    return answer.json()


def ids(items: list[dict]) -> list[str]:
    return [item["id"] for item in items]


def of(rows: dict, names: list[str]) -> list[str]:
    return [str(rows[name].id) for name in names]


def told(answer) -> tuple:
    """Everything an answer says, but the request's own id."""
    said = answer.json()
    said.pop("request_id")
    headers = {
        name: value
        for name, value in answer.headers.items()
        if name not in {"x-request-id", "date"} and not name.startswith("x-ratelimit")
    }
    return answer.status_code, said, headers


# --- the lists ----------------------------------------------------------------------


def test_the_brands_list_holds_only_campaigns_begun_since(client, world, brand):
    limited = page(client, CAMPAIGNS, brand["limited"])

    assert ids(limited["items"]) == of(world.campaigns, SHOWN)
    assert [item["applicant_count"] for item in limited["items"]] == [1, 1]
    assert ids(page(client, CAMPAIGNS, brand["trusted"])["items"]) == of(
        world.campaigns, [*SHOWN, "old"]
    )


def test_the_creators_list_goes_by_the_campaigns_age(client, world, creator):
    limited = page(client, MINE, creator["limited"])

    assert ids(limited["items"]) == of(world.applications, SHOWN)
    assert ids(page(client, MINE, creator["trusted"])["items"]) == of(
        world.applications, [*SHOWN, "old"]
    )


@pytest.mark.parametrize("side", ["brand", "creator"])
def test_the_last_page_never_says_an_older_one_exists(client, world, request, side):
    who = request.getfixturevalue(side)
    url, rows = {
        "brand": (CAMPAIGNS, world.campaigns),
        "creator": (MINE, world.applications),
    }[side]

    first = page(client, url, who["limited"], limit=1)
    second = page(client, url, who["limited"], limit=1, cursor=first["next_cursor"])

    assert ids(first["items"] + second["items"]) == of(rows, SHOWN)
    assert second["next_cursor"] is None
    # The trusted page is the same rows, and does say so.
    trusted = page(client, url, who["trusted"], limit=2)
    assert ids(trusted["items"]) == of(rows, SHOWN)
    # A cursor the owner was given opens nothing.
    assert page(client, url, who["limited"], cursor=trusted["next_cursor"]) == {
        "items": [],
        "next_cursor": None,
    }


@pytest.mark.parametrize(
    ("side", "url", "status"),
    [("brand", CAMPAIGNS, "closed"), ("creator", MINE, "rejected")],
)
def test_a_status_filter_finds_nothing_older(
    client, db, world, request, side, url, status
):
    world.campaigns["old"].status = "closed"
    old = world.applications["old"]
    old.status, old.rejection_reason = "rejected", "budget_mismatch"
    db.commit()
    who = request.getfixturevalue(side)

    assert page(client, url, who["limited"], status=status)["items"] == []
    assert len(page(client, url, who["trusted"], status=status)["items"]) == 1


def test_a_new_campaigns_board_is_shown_whole(client, world, brand):
    url = f"{CAMPAIGNS}/{world.campaigns['new'].id}/applications"

    limited = page(client, url, brand["limited"])

    assert ids(limited["items"]) == of(world.applications, ["new"])
    assert limited == page(client, url, brand["trusted"])


# --- one at a time ------------------------------------------------------------------


@pytest.mark.parametrize("part", OF_CAMPAIGN)
def test_an_older_campaign_reads_as_one_that_never_was(client, world, brand, part):
    def ask(campaign_id, who):
        return client.get(f"{CAMPAIGNS}/{campaign_id}{part}", headers=brand[who])

    old = ask(world.campaigns["old"].id, "limited")

    assert old.status_code == 404
    assert told(old) == told(ask(uuid.uuid4(), "limited"))
    assert ask(world.campaigns["old"].id, "trusted").status_code == 200
    for name in SHOWN:
        assert ask(world.campaigns[name].id, "limited").status_code == 200, name


@pytest.mark.parametrize("side", ["brand", "creator"])
@pytest.mark.parametrize("part", OF_APPLICATION)
def test_an_older_campaigns_application_reads_as_one_that_never_was(
    client, world, request, side, part
):
    who = request.getfixturevalue(side)

    def ask(application_id, session):
        return client.get(
            f"{V1}/applications/{application_id}{part}", headers=who[session]
        )

    old = ask(world.applications["old"].id, "limited")

    assert old.status_code == 404
    assert told(old) == told(ask(uuid.uuid4(), "limited"))
    assert ask(world.applications["old"].id, "trusted").status_code == 200
    for name in SHOWN:
        found = ask(world.applications[name].id, "limited")
        assert found.status_code == 200, name
        assert found.json() == ask(world.applications[name].id, "trusted").json()


def test_an_older_open_campaign_reads_as_to_any_stranger(
    client, db, world, clock, brand, creator
):
    """Discovery lists it, so it opens, and the same for the owner's number as
    for anyone's: nothing says whose it is."""
    url = f"{CAMPAIGNS}/{world.campaigns['old'].id}"
    stranger = world.headers(create_account(db, "creator").id, clock.now)
    seen = page(client, url, stranger)

    assert page(client, url, creator["limited"]) == seen
    assert page(client, url, brand["limited"]) == seen
    assert seen["applicant_count"] is None
    found = page(client, f"{CAMPAIGNS}/discover", creator["limited"], limit=50)
    assert seen["id"] in ids(found["items"])


@pytest.mark.parametrize("status", ["draft", "closed"])
def test_an_older_campaign_that_is_not_open_reads_as_one_that_never_was(
    client, world, brand, status
):
    old = world.campaign(-timedelta(days=1), status=status)
    new = world.campaign(timedelta(hours=1), status=status)

    def ask(campaign_id, who):
        return client.get(f"{CAMPAIGNS}/{campaign_id}", headers=brand[who])

    assert ask(old.id, "limited").status_code == 404
    assert told(ask(old.id, "limited")) == told(ask(uuid.uuid4(), "limited"))
    assert ask(old.id, "trusted").status_code == 200
    assert ask(new.id, "limited").status_code == 200


def test_counts_and_the_report_are_the_new_campaigns_alone(client, world, brand):
    new = f"{CAMPAIGNS}/{world.campaigns['new'].id}"

    summary = page(client, f"{new}/summary", brand["limited"])
    report = page(client, f"{new}/report", brand["limited"])

    assert sum(summary["applications"].values()) == 1
    assert sum(report["totals"]["applications"].values()) == 1


def test_a_repeat_does_not_name_the_deal_it_repeats(client, db, world, brand, creator):
    campaign = world.campaign(timedelta(hours=3))
    repeat = world.application(
        campaign,
        30,
        origin="invited",
        status="invited",
        pitch=None,
        quoted_amount_paise=None,
        repeat_of_application_id=world.applications["old"].id,
    )
    db.commit()
    lists = [(brand, f"{CAMPAIGNS}/{campaign.id}/applications"), (creator, MINE)]

    def named(who: dict[str, str], url: str) -> str | None:
        found = page(client, url, who)
        rows = found.get("items", [found])
        [row] = [row for row in rows if row["id"] == str(repeat.id)]
        return row["repeat_of_application_id"]

    for who, url in [*lists, (brand, f"{V1}/applications/{repeat.id}")]:
        assert named(who["limited"], url) is None, url
        assert named(who["trusted"], url) == str(world.applications["old"].id), url


# --- drafted briefs and saved alerts --------------------------------------------------


def test_only_a_brief_asked_for_since_is_read(client, db, world, brand):
    drafts = {
        name: CampaignBriefDraft(
            brand_id=world.brand.id,
            requested_by_account_id=world.brand.account_id,
            idea="Our millet laddu box for Pongal, two reels from Madurai.",
            created_at=world.opened + after,
            updated_at=world.opened,
        )
        for name, after in BEGAN.items()
    }
    db.add_all(drafts.values())
    db.commit()

    def ask(draft_id, who):
        return client.get(f"{V1}/brief-drafts/{draft_id}", headers=brand[who])

    old = ask(drafts["old"].id, "limited")
    assert old.status_code == 404
    assert told(old) == told(ask(uuid.uuid4(), "limited"))
    assert ask(drafts["old"].id, "trusted").status_code == 200
    for name in SHOWN:
        assert ask(drafts[name].id, "limited").status_code == 200, name


def test_only_alerts_saved_since_are_listed(client, db, world, creator):
    niches = {"old": "food", "edge": "travel", "new": "fashion"}
    db.add_all(
        CampaignAlert(
            creator_id=world.creator.id,
            niche=niches[name],
            created_at=world.opened + after,
            updated_at=world.opened,
        )
        for name, after in BEGAN.items()
    )
    db.commit()

    def saved(who):
        answer = client.get(ALERTS, headers=creator[who])
        assert answer.status_code == 200, answer.text
        return [alert["niche"] for alert in answer.json()]

    assert saved("limited") == ["fashion", "travel"]
    assert saved("trusted") == ["fashion", "travel", "food"]


# --- a brand's team, and an assistant ---------------------------------------------------


def test_a_limited_member_is_answered_as_someone_in_no_team(client, db, world, clock):
    draft = world.campaign(timedelta(hours=1), status="draft")
    member, outsider = create_account(db, "brand"), create_account(db, "brand")
    db.add(
        BrandMember(
            brand_id=world.brand.id,
            account_id=member.id,
            role="admin",
            first_name="Ravi",
            created_at=clock.now,
            updated_at=clock.now,
        )
    )
    db.flush()
    sessions = both(world, clock, member.id)
    stranger = world.headers(outsider.id, clock.now)
    named = {"Brand-Id": str(world.brand.id)}
    asked = [
        (CAMPAIGNS, {}, 409),
        (CAMPAIGNS, named, 404),
        (f"{CAMPAIGNS}/{draft.id}", {}, 404),
        (f"{V1}/applications/{world.applications['new'].id}", {}, 404),
    ]

    for url, extra, status in asked:
        limited = client.get(url, headers=sessions["limited"] | extra)
        assert limited.status_code == status, url
        assert told(limited) == told(client.get(url, headers=stranger | extra)), url
        trusted = client.get(url, headers=sessions["trusted"] | extra)
        assert trusted.status_code == 200, url


def test_the_owners_assistant_still_sees_everything(client, db, world, brand, clock):
    token = agent_tokens.new_agent_token()
    db.add(
        AgentToken(
            account_id=world.brand.account_id,
            token_hash=agent_tokens.hash_agent_token(token),
            name="Assistant",
            scopes=["campaigns:read"],
            expires_at=clock.now + timedelta(days=30),
            created_at=clock.now,
            updated_at=clock.now,
        )
    )
    db.commit()

    seen = page(client, CAMPAIGNS, {"Authorization": f"Bearer {token}"})

    assert ids(seen["items"]) == of(world.campaigns, [*SHOWN, "old"])


# --- writes, once waiting has opened them ------------------------------------------------


@pytest.mark.parametrize(
    ("side", "path", "rows"),
    [
        ("brand", "campaigns/{}/close", "campaigns"),
        ("brand", "applications/{}/reject", "applications"),
        ("creator", "applications/{}/withdraw", "applications"),
    ],
)
def test_day_30_does_not_unseal_the_past(client, db, world, clock, side, path, rows):
    """A held write answers with the whole object, so it must not reach one
    the same session may not read."""
    account_id = getattr(world, side).account_id
    return_id = world.limit(account_id, "stranger_unlawful")
    clock.now += HOLDS_LIFT_AFTER
    limited = world.headers(account_id, clock.now, return_id)

    def act(name):
        url = f"{V1}/{path.format(getattr(world, rows)[name].id)}"
        body = {"reason": "budget_mismatch"} if path.endswith("reject") else None
        return client.post(url, headers=limited, json=body)

    assert act("old").status_code == 404
    assert act("new").status_code == 200


# --- the cost ---------------------------------------------------------------------------


@pytest.mark.parametrize("listed", ["campaigns", "board", "mine"])
def test_a_longer_page_costs_a_limited_session_no_more(
    client, db, world, brand, creator, listed
):
    board = world.campaigns["new"]
    url, headers = {
        "campaigns": (CAMPAIGNS, brand["limited"]),
        "board": (f"{CAMPAIGNS}/{board.id}/applications", brand["limited"]),
        "mine": (MINE, creator["limited"]),
    }[listed]

    # Committed first, as below: opening a savepoint is a statement too.
    db.commit()
    db.expire_all()
    short = queries_for(client, url, headers)
    before = len(page(client, url, headers)["items"])
    for number in range(6):
        if listed == "board":
            other = build_creator(db, handle=f"l{uuid.uuid4().hex[:12]}")
            db.add(other)
            db.flush()
            world.application(board, 10 + number, creator_id=other.id)
        else:
            world.application(world.campaign(timedelta(hours=2 + number)), 10 + number)
    db.commit()
    db.expire_all()

    assert queries_for(client, url, headers) == short
    assert len(page(client, url, headers)["items"]) == before + 6
