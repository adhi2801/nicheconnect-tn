"""Blocking (item 59): once either side blocks, nothing new starts between them.

Every effect is tested in both directions, because a block works both ways
whoever placed it, and every refusal must read as "not found" so the block
is never revealed to the person blocked.
"""

import uuid

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError

from app.modules.auth.models.brand import Brand
from app.modules.auth.models.creator import Creator
from app.modules.safety.block_router import WRITE_LIMIT
from tests.deal_flow import (
    CAMPAIGNS_URL,
    LINK,
    MEMOS_URL,
    PITCH,
    User,
    accepted_memo,
    brand_user,
    creator_user,
)
from tests.factories import FIXED_NOW
from tests.modules.campaigns.test_invitation_api import invite, open_campaign
from tests.query_counts import queries_for
from tests.step_up import download_export

URL = "/api/v1/me/blocks"


def ids(db, brand: User, creator: User) -> tuple[str, str]:
    brand_id = db.scalar(select(Brand.id).where(Brand.account_id == brand.account_id))
    creator_id = db.scalar(
        select(Creator.id).where(Creator.account_id == creator.account_id)
    )
    return str(brand_id), str(creator_id)


def published(db, creator: User) -> None:
    db.execute(
        update(Creator)
        .where(Creator.account_id == creator.account_id)
        .values(passport_published_at=FIXED_NOW)
    )
    db.flush()


@pytest.fixture
def brand(db, clock) -> User:
    return brand_user(db, clock)


@pytest.fixture
def creator(db, clock) -> User:
    return creator_user(db, clock)


@pytest.fixture(params=["creator blocks brand", "brand blocks creator"])
def blocked(request, client, db, brand, creator):
    """A block in place, placed by either side."""
    brand_id, creator_id = ids(db, brand, creator)
    if request.param == "creator blocks brand":
        response = client.post(URL, json={"brand_id": brand_id}, headers=creator.headers)
    else:
        response = client.post(
            URL, json={"creator_id": creator_id}, headers=brand.headers
        )
    assert response.status_code == 201, response.text
    return {"brand_id": brand_id, "creator_id": creator_id}


# --- placing one -----------------------------------------------------------------------


def test_a_creator_blocks_a_brand(client, db, brand, creator):
    brand_id, _ = ids(db, brand, creator)

    response = client.post(URL, json={"brand_id": brand_id}, headers=creator.headers)

    assert response.status_code == 201
    body = response.json()
    assert response.headers["Location"] == f"{URL}/{body['id']}"
    assert (body["brand_id"], body["creator_id"], body["name"]) == (
        brand_id,
        None,
        "Acme",
    )


def test_a_brand_blocks_a_creator(client, db, brand, creator):
    _, creator_id = ids(db, brand, creator)

    body = client.post(URL, json={"creator_id": creator_id}, headers=brand.headers).json()

    assert body["creator_id"] == creator_id
    assert body["name"].startswith("proof")  # the creator's handle


def test_blocking_twice_is_one_block(client, db, brand, creator):
    brand_id, _ = ids(db, brand, creator)

    first = client.post(URL, json={"brand_id": brand_id}, headers=creator.headers).json()
    second = client.post(URL, json={"brand_id": brand_id}, headers=creator.headers).json()

    assert first["id"] == second["id"]
    assert len(client.get(URL, headers=creator.headers).json()["items"]) == 1


@pytest.mark.parametrize(
    "body", [{}, {"brand_id": str(uuid.uuid4()), "creator_id": str(uuid.uuid4())}]
)
def test_name_exactly_one(client, creator, body):
    assert client.post(URL, json=body, headers=creator.headers).status_code == 422


def test_only_the_other_side_can_be_blocked(client, db, brand, creator, clock):
    other_creator = creator_user(db, clock)
    _, other_id = ids(db, brand, other_creator)

    response = client.post(URL, json={"creator_id": other_id}, headers=creator.headers)

    assert response.status_code == 404
    assert response.json()["code"] == "block_target_not_found"


def test_an_unknown_id_is_not_found(client, creator):
    response = client.post(
        URL, json={"brand_id": str(uuid.uuid4())}, headers=creator.headers
    )

    assert response.json()["code"] == "block_target_not_found"


def test_blocking_needs_a_login(client):
    assert client.post(URL, json={"brand_id": str(uuid.uuid4())}).status_code == 401
    assert client.get(URL).status_code == 401


# --- what it stops, in both directions ----------------------------------------------------


def test_no_invitation(client, db, brand, creator, blocked):
    campaign_id = open_campaign(client, brand)

    response = invite(client, brand, campaign_id, blocked["creator_id"])

    assert response.status_code == 404
    assert response.json()["code"] == "creator_not_found"  # never "blocked"


def test_no_repeat_of_an_earlier_deal(client, db, clock):
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    memo_id = accepted_memo(client, brand, creator)
    brand_id, _ = ids(db, brand, creator)
    client.post(URL, json={"brand_id": brand_id}, headers=creator.headers)
    campaign_id = open_campaign(client, brand, title="Diwali")

    response = client.post(
        f"{MEMOS_URL}/{memo_id}/repeat",
        json={"campaign_id": campaign_id},
        headers=brand.headers,
    )

    assert response.status_code == 404
    assert response.json()["code"] == "creator_not_found"


def test_no_application(client, brand, creator, blocked):
    campaign_id = open_campaign(client, brand)

    response = client.post(
        f"{CAMPAIGNS_URL}/{campaign_id}/applications",
        json={"pitch": PITCH},
        headers=creator.headers,
    )

    assert response.status_code == 404
    assert response.json()["code"] == "campaign_not_found"


def test_out_of_the_brands_search(client, db, brand, creator, blocked):
    published(db, creator)

    found = client.get("/api/v1/creators", headers=brand.headers).json()["items"]

    assert blocked["creator_id"] not in [row["creator_id"] for row in found]


def test_out_of_the_creators_discovery(client, brand, creator, blocked):
    campaign_id = open_campaign(client, brand)

    found = client.get(f"{CAMPAIGNS_URL}/discover", headers=creator.headers).json()[
        "items"
    ]

    assert campaign_id not in [row["id"] for row in found]


def test_others_are_untouched(client, db, clock, brand, creator, blocked):
    other = creator_user(db, clock)
    published(db, other)
    campaign_id = open_campaign(client, brand)
    _, other_id = ids(db, brand, other)

    found = client.get("/api/v1/creators", headers=brand.headers).json()["items"]

    assert other_id in [row["creator_id"] for row in found]
    assert invite(client, brand, campaign_id, other_id).status_code == 201


def test_a_deal_already_agreed_carries_on(client, db, clock):
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    memo_id = accepted_memo(client, brand, creator)
    brand_id, _ = ids(db, brand, creator)
    client.post(URL, json={"brand_id": brand_id}, headers=creator.headers)

    proof = client.post(
        f"{MEMOS_URL}/{memo_id}/proof",
        json={"content_url": LINK, "format": "reel", "disclosure_confirmed": True},
        headers=creator.headers,
    )

    assert proof.status_code == 201, proof.text


# --- private, and undoable ----------------------------------------------------------------


def test_the_blocked_side_cannot_see_it(client, db, brand, creator):
    brand_id, _ = ids(db, brand, creator)
    client.post(URL, json={"brand_id": brand_id}, headers=creator.headers)

    assert client.get(URL, headers=brand.headers).json()["items"] == []
    exported = download_export(client, brand.headers).json()["data"]
    assert exported.get("blocks", []) == []


def test_the_blocker_exports_it(client, db, brand, creator):
    brand_id, _ = ids(db, brand, creator)
    client.post(URL, json={"brand_id": brand_id}, headers=creator.headers)

    [row] = download_export(client, creator.headers).json()["data"]["blocks"]

    assert row["blocked_account_id"] == str(brand.account_id)


def test_unblocking_lets_them_reach_each_other_again(client, db, brand, creator):
    _, creator_id = ids(db, brand, creator)
    block_id = client.post(
        URL, json={"creator_id": creator_id}, headers=brand.headers
    ).json()["id"]
    campaign_id = open_campaign(client, brand)

    assert client.delete(f"{URL}/{block_id}", headers=brand.headers).status_code == 204
    assert invite(client, brand, campaign_id, creator_id).status_code == 201


def test_only_the_blocker_can_unblock(client, db, brand, creator):
    brand_id, _ = ids(db, brand, creator)
    block_id = client.post(
        URL, json={"brand_id": brand_id}, headers=creator.headers
    ).json()["id"]

    response = client.delete(f"{URL}/{block_id}", headers=brand.headers)

    assert response.status_code == 404
    assert response.json()["code"] == "block_not_found"


def test_blocking_is_rate_limited(client, db, clock, creator):
    allowed = int(WRITE_LIMIT.split()[0])
    brands = [ids(db, brand_user(db, clock), creator)[0] for _ in range(allowed + 1)]

    answers = [
        client.post(URL, json={"brand_id": b}, headers=creator.headers).status_code
        for b in brands
    ]

    assert answers[:allowed] == [201] * allowed
    assert answers[allowed] == 429


def test_a_longer_list_costs_no_more_queries(client, db, clock, creator):
    first = ids(db, brand_user(db, clock), creator)[0]
    client.post(URL, json={"brand_id": first}, headers=creator.headers)
    one = queries_for(client, URL, creator.headers)

    for _ in range(4):
        brand_id = ids(db, brand_user(db, clock), creator)[0]
        client.post(URL, json={"brand_id": brand_id}, headers=creator.headers)
    five = queries_for(client, URL, creator.headers)

    assert five == one


# --- the database's own rules -------------------------------------------------------------


def test_nobody_blocks_themselves(db, creator):
    with pytest.raises(IntegrityError, match="ck_account_block_not_oneself"):
        db.execute(
            text(
                "INSERT INTO account_block (blocker_account_id, blocked_account_id) "
                "VALUES (:me, :me)"
            ),
            {"me": creator.account_id},
        )


def test_one_block_per_pair(db, brand, creator):
    insert = text(
        "INSERT INTO account_block (blocker_account_id, blocked_account_id) VALUES (:a, :b)"
    )
    db.execute(insert, {"a": creator.account_id, "b": brand.account_id})

    with pytest.raises(IntegrityError, match="uq_account_block_pair"):
        db.execute(insert, {"a": creator.account_id, "b": brand.account_id})


def test_out_of_the_campaigns_suggested_creators(client, db, brand, creator, blocked):
    published(db, creator)
    campaign_id = open_campaign(client, brand, cities=["Coimbatore"])

    handle = db.scalar(
        select(Creator.handle).where(Creator.account_id == creator.account_id)
    )

    matches = client.get(f"{CAMPAIGNS_URL}/{campaign_id}/matches", headers=brand.headers)

    assert matches.status_code == 200, matches.text
    # A match names its creator by handle. This read `m["creator_id"]`, a key
    # a match never had: on an empty database the list was empty and the
    # check never ran, so it passed whatever the code did. Found when the
    # load test's seed data filled the list (D-092).
    assert handle not in [m["creator"]["handle"] for m in matches.json()["matches"]]


def test_out_of_the_creators_suggested_campaigns(client, db, brand, creator, blocked):
    campaign_id = open_campaign(client, brand, cities=["Coimbatore"])

    found = client.get(f"{CAMPAIGNS_URL}/discover/for-me", headers=creator.headers)

    assert found.status_code == 200, found.text
    assert campaign_id not in [m["campaign"]["id"] for m in found.json()["matches"]]


def test_unblocked_they_are_suggested(client, db, brand, creator):
    """The two tests above mean something only if the pair is found unblocked."""
    published(db, creator)
    campaign_id = open_campaign(client, brand, cities=["Coimbatore"])
    handle = db.scalar(
        select(Creator.handle).where(Creator.account_id == creator.account_id)
    )

    matches = client.get(f"{CAMPAIGNS_URL}/{campaign_id}/matches", headers=brand.headers)
    for_me = client.get(f"{CAMPAIGNS_URL}/discover/for-me", headers=creator.headers)

    assert handle in [m["creator"]["handle"] for m in matches.json()["matches"]]
    assert campaign_id in [m["campaign"]["id"] for m in for_me.json()["matches"]]


# --- many brands at once (the bug CI caught on 10 October 2026) ---------------------------
#
# The first version looked up a campaign's brand in a subquery that did not
# correlate to the campaign row, so it read every campaign's brand. With one
# campaign in the database it happened to work; with several, Postgres
# refused it as "more than one row" or the wrong campaigns were hidden. These
# tests have several brands and campaigns, so that shape can never pass.


def test_only_the_blocked_brands_campaigns_leave_discovery(client, db, clock, creator):
    blocked_brand, other_brand = brand_user(db, clock), brand_user(db, clock)
    # A city of this test's own, so campaigns other tests or sample data left
    # cannot push these off the first page (testing.md section 4, D-092).
    city = f"Testpur {uuid.uuid4().hex[:8]}"
    hidden = [
        open_campaign(client, blocked_brand, title=f"Hidden {n}", cities=[city])
        for n in range(2)
    ]
    shown = [
        open_campaign(client, other_brand, title=f"Shown {n}", cities=[city])
        for n in range(2)
    ]
    brand_id, _ = ids(db, blocked_brand, creator)
    client.post(URL, json={"brand_id": brand_id}, headers=creator.headers)

    response = client.get(
        f"{CAMPAIGNS_URL}/discover", params={"city": city}, headers=creator.headers
    )

    assert response.status_code == 200, response.text
    found = {row["id"] for row in response.json()["items"]}
    assert set(shown) <= found
    assert not set(hidden) & found


def test_only_the_blocked_brands_campaigns_leave_suggestions(client, db, clock, creator):
    blocked_brand, other_brand = brand_user(db, clock), brand_user(db, clock)
    hidden = open_campaign(client, blocked_brand, cities=["Coimbatore"])
    shown = open_campaign(client, other_brand, cities=["Coimbatore"])
    brand_id, _ = ids(db, blocked_brand, creator)
    client.post(URL, json={"brand_id": brand_id}, headers=creator.headers)

    response = client.get(f"{CAMPAIGNS_URL}/discover/for-me", headers=creator.headers)

    assert response.status_code == 200, response.text
    found = {m["campaign"]["id"] for m in response.json()["matches"]}
    assert shown in found and hidden not in found


def test_the_brand_lookup_is_tied_to_each_campaign():
    """The SQL itself: the brand inside the check is the campaign's own."""
    from sqlalchemy import select
    from sqlalchemy.dialects import postgresql

    from app.modules.campaigns.models import Campaign
    from app.modules.safety.blocks import not_blocked_with_brand

    sql = str(
        select(Campaign.id)
        .where(not_blocked_with_brand(uuid.uuid4(), Campaign.brand_id))
        .compile(dialect=postgresql.dialect())
    )

    assert "brand.id = campaign.brand_id" in sql
    assert "FROM brand, campaign" not in sql


@pytest.mark.parametrize("blocker", ["brand", "creator"])
def test_no_counter_offer_across_a_block(client, db, brand, creator, blocker):
    """Item 44: an application made before the block takes no offer either way,
    and an open offer cannot be accepted; saying no stays open to both."""
    from tests.modules.campaigns.test_offer_api import apply, made, offers_url

    application_id = apply(client, brand, creator)
    offer_id = made(client, brand, application_id, 400_000)
    brand_id, creator_id = ids(db, brand, creator)
    if blocker == "creator":
        placed = client.post(URL, json={"brand_id": brand_id}, headers=creator.headers)
    else:
        placed = client.post(URL, json={"creator_id": creator_id}, headers=brand.headers)
    assert placed.status_code == 201, placed.text

    for user in (brand, creator):
        response = client.post(
            offers_url(application_id),
            json={"amount_paise": 500_000},
            headers=user.headers,
        )
        assert response.status_code == 404
        assert response.json()["code"] == "application_not_found"
    accepted = client.post(
        f"{offers_url(application_id)}/{offer_id}/accept", headers=creator.headers
    )
    declined = client.post(
        f"{offers_url(application_id)}/{offer_id}/decline", headers=creator.headers
    )

    assert accepted.status_code == 404
    assert declined.status_code == 200, declined.text


def test_no_campaign_alert_across_a_block(client, db, clock, brand, creator, blocked):
    """Item 43: a fitting alert tells nobody across a block, either way."""
    from tests.modules.campaigns.test_campaign_alert_sending import (
        alerts_to,
        clear_other_sends,
        publish,
        run,
        with_alert,
    )

    clear_other_sends(db)
    unblocked = creator_user(db, clock)
    for user in (creator, unblocked):
        with_alert(db, user, niche="food")
    publish(client, brand)

    run(db, clock)

    assert alerts_to(db, creator) == []
    assert len(alerts_to(db, unblocked)) == 1


# --- a brand's team (D-148 piece 2) -------------------------------------------------------


def test_a_team_member_blocks_for_the_whole_brand(client, db, clock, brand, creator):
    from tests.modules.me.test_team_api import join

    manager = join(client, db, clock, brand, "campaigns")
    _, creator_id = ids(db, brand, creator)
    campaign_id = open_campaign(client, brand)

    placed = client.post(URL, json={"creator_id": creator_id}, headers=manager.headers)

    assert placed.status_code == 201, placed.text
    assert [b["id"] for b in client.get(URL, headers=brand.headers).json()["items"]] == [
        placed.json()["id"]
    ]
    applied = client.post(
        f"{CAMPAIGNS_URL}/{campaign_id}/applications",
        json={"pitch": PITCH},
        headers=creator.headers,
    )
    assert applied.json()["code"] == "campaign_not_found"
    removed = client.delete(f"{URL}/{placed.json()['id']}", headers=manager.headers)
    assert removed.status_code == 204
    assert client.get(URL, headers=brand.headers).json()["items"] == []


def test_finance_never_blocks_for_the_brand(client, db, clock, brand, creator):
    from tests.modules.me.test_team_api import join

    finance = join(client, db, clock, brand, "finance")
    _, creator_id = ids(db, brand, creator)
    placed = client.post(URL, json={"creator_id": creator_id}, headers=brand.headers)

    refused = client.post(URL, json={"creator_id": creator_id}, headers=finance.headers)
    unblock = client.delete(f"{URL}/{placed.json()['id']}", headers=finance.headers)

    assert refused.status_code == 403
    assert refused.json()["code"] == "brand_role_not_allowed"
    assert unblock.json()["code"] == "brand_role_not_allowed"
    # Reading the brand's blocks is everyone's on the team.
    assert len(client.get(URL, headers=finance.headers).json()["items"]) == 1


def test_a_brand_s_blocks_go_with_it_to_a_new_owner(client, db, clock, brand, creator):
    """Every block check of a brand reads its owner: a hand-over must not lift one."""
    from tests.modules.me.test_team_api import join
    from tests.step_up import with_code

    brand_id, _ = ids(db, brand, creator)
    blocked_by_brand = creator_user(db, clock)
    _, other_id = ids(db, brand, blocked_by_brand)
    client.post(URL, json={"brand_id": brand_id}, headers=creator.headers)
    client.post(URL, json={"creator_id": other_id}, headers=brand.headers)
    admin = join(client, db, clock, brand, "admin")
    mid = admin.member_id  # type: ignore[attr-defined]

    handed = client.post(
        "/api/v1/brands/me/team/ownership",
        json={"member_id": mid, "your_first_name": "Adhi"},
        headers=with_code(
            client, brand.headers, "change_team", change=f"ownership:{mid}"
        ),
    )

    assert handed.status_code == 200, handed.text
    campaign_id = open_campaign(client, admin)
    for blocked_creator in (creator, blocked_by_brand):
        applied = client.post(
            f"{CAMPAIGNS_URL}/{campaign_id}/applications",
            json={"pitch": PITCH},
            headers=blocked_creator.headers,
        )
        assert applied.json()["code"] == "campaign_not_found"
    [kept] = client.get(URL, headers=admin.headers).json()["items"]
    assert kept["creator_id"] == other_id
    assert [
        b["brand_id"] for b in client.get(URL, headers=creator.headers).json()["items"]
    ] == [brand_id]


# --- what each side reads of the other by id (D-175) -------------------------------------


CREATOR_RECORDS = [
    "media-kit",
    "delivery-record",
    "response-times",
    "feedback",
    "feedback/notes",
]
BRAND_RECORDS = ["reliability", "response-times", "feedback", "feedback/notes"]


@pytest.mark.parametrize("record", CREATOR_RECORDS)
def test_the_brand_reads_every_record_of_the_creator_as_nobodys(
    client, db, clock, blocked, brand, record
):
    """Either way the block was placed (trust-and-safety rule 7). Two of each
    (testing.md section 2): another creator's stays readable."""
    other = creator_user(db, clock)
    _, other_id = ids(db, brand, other)

    response = client.get(
        f"/api/v1/creators/{blocked['creator_id']}/{record}", headers=brand.headers
    )

    assert (response.status_code, response.json()["code"]) == (404, "profile_not_found")
    assert (
        client.get(
            f"/api/v1/creators/{other_id}/{record}", headers=brand.headers
        ).status_code
        == 200
    )


@pytest.mark.parametrize("record", BRAND_RECORDS)
def test_the_creator_reads_every_record_of_the_brand_as_nobodys(
    client, db, clock, blocked, creator, record
):
    """The other way round (D-175, widened 11 November): a 200 here would tell
    the creator the campaign's 404 meant a block."""
    other = brand_user(db, clock)
    other_id, _ = ids(db, other, creator)

    response = client.get(
        f"/api/v1/brands/{blocked['brand_id']}/{record}", headers=creator.headers
    )

    assert response.status_code == 404, response.text
    assert (
        client.get(
            f"/api/v1/brands/{other_id}/{record}", headers=creator.headers
        ).status_code
        == 200
    )


@pytest.mark.parametrize("placed_by", ["creator", "brand"])
def test_the_pre_deal_check_reads_as_not_found_across_a_block(
    client, db, clock, brand, creator, placed_by
):
    """The check (item 133, D-182) gathers the records above, so it closes
    with them, both ways; the deal itself carries on. Two of each: the same
    brand's deal with another creator keeps its check."""
    other = creator_user(db, clock)
    memo_id = accepted_memo(client, brand, creator)
    other_memo = accepted_memo(client, brand, other)
    brand_id, creator_id = ids(db, brand, creator)
    if placed_by == "creator":
        placed = client.post(URL, json={"brand_id": brand_id}, headers=creator.headers)
    else:
        placed = client.post(URL, json={"creator_id": creator_id}, headers=brand.headers)
    assert placed.status_code == 201, placed.text

    from tests.modules.me.test_team_api import join

    # A member of the brand's team reads as the brand: the block is the brand's.
    member = join(client, db, clock, brand, "campaigns")
    for reader in (brand, member, creator):
        response = client.get(f"{MEMOS_URL}/{memo_id}/check", headers=reader.headers)
        assert (response.status_code, response.json()["code"]) == (
            404,
            "memo_not_found",
        )
    assert (
        client.get(f"{MEMOS_URL}/{other_memo}/check", headers=brand.headers).status_code
        == 200
    )
    assert (
        client.get(f"{MEMOS_URL}/{memo_id}", headers=creator.headers).status_code == 200
    )


def test_the_creator_reads_the_brands_open_campaign_as_not_found(
    client, db, clock, brand, creator
):
    campaign_id = open_campaign(client, brand)
    assert (
        client.get(
            f"/api/v1/campaigns/{campaign_id}", headers=creator.headers
        ).status_code
        == 200
    )
    brand_id, _ = ids(db, brand, creator)
    assert (
        client.post(URL, json={"brand_id": brand_id}, headers=creator.headers).status_code
        == 201
    )

    response = client.get(f"/api/v1/campaigns/{campaign_id}", headers=creator.headers)

    assert (response.status_code, response.json()["code"]) == (404, "campaign_not_found")


# --- a brand made at a direct offer's link (D-189) ----------------------------------------


@pytest.mark.parametrize("blocker", ["creator", "brand", None])
def test_a_block_holds_on_a_deal_agreed_at_a_link(
    client, db, clock, monkeypatch, blocker
):
    """A brand that arrived by a direct offer is an ordinary brand: a block
    either way stops a repeat of their deal, as it would any deal's; with no
    block, the same repeat is made."""
    from app.main import app
    from app.modules.auth.sender import FakeOtpSender, get_otp_sender
    from tests.direct_offers import accept, sent, switch_on
    from tests.factories import fake_phone

    switch_on(monkeypatch)
    sender = FakeOtpSender()
    app.dependency_overrides[get_otp_sender] = lambda: sender
    creator = creator_user(db, clock)
    phone = fake_phone()
    accepted = accept(client, sender, sent(client, creator, phone), phone).json()
    brand = User(uuid.UUID(accepted["account"]["id"]), "brand", clock)
    brand_id, creator_id = ids(db, brand, creator)
    if blocker == "creator":
        client.post(URL, json={"brand_id": brand_id}, headers=creator.headers)
    elif blocker == "brand":
        client.post(URL, json={"creator_id": creator_id}, headers=brand.headers)
    campaign_id = open_campaign(client, brand, title="Diwali")

    response = client.post(
        f"{MEMOS_URL}/{accepted['deal_memo_id']}/repeat",
        json={"campaign_id": campaign_id},
        headers=brand.headers,
    )

    if blocker is None:
        assert response.status_code == 201, response.text
    else:
        assert response.status_code == 404
        assert response.json()["code"] == "creator_not_found"


@pytest.mark.parametrize("blocker", ["creator", "brand"])
def test_a_direct_offer_s_code_never_crosses_a_block_and_never_tells(
    client, db, clock, monkeypatch, unlimited, blocker
):
    """A creator holds every link they send, so they can ask for its code
    themselves. To a number whose brand account and the creator have blocked
    each other, either way, nothing is sent, and every answer is the one an
    unblocked number gets, its 202, its expiry and the offer's own cap's 409
    alike, the number's 3 a day and the creator's 10 a day too (D-235: each
    code counted though none is delivered), so the
    creator cannot learn of the block (item 59, D-189)."""
    from app.main import app
    from app.modules.auth.sender import FakeOtpSender, get_otp_sender
    from tests.direct_offers import CODE_URL, link, phone_of, sent, switch_on
    from tests.factories import fake_phone

    switch_on(monkeypatch)
    sender = FakeOtpSender()
    app.dependency_overrides[get_otp_sender] = lambda: sender
    creator = creator_user(db, clock)
    blocking, open_brand = brand_user(db, clock), brand_user(db, clock)
    blocked_phone, open_phone = phone_of(db, blocking), phone_of(db, open_brand)
    brand_id, creator_id = ids(db, blocking, creator)
    if blocker == "creator":
        placed = client.post(URL, json={"brand_id": brand_id}, headers=creator.headers)
    else:
        placed = client.post(
            URL, json={"creator_id": creator_id}, headers=blocking.headers
        )
    assert placed.status_code == 201, placed.text
    to_blocked = sent(client, creator, blocked_phone)
    to_open = sent(client, creator, open_phone)

    def ask(offer: dict) -> list:
        return [
            client.post(CODE_URL, headers=link(offer["link_token"])) for _ in range(4)
        ]

    blocked_answers, open_answers = ask(to_blocked), ask(to_open)
    # A second offer to each number meets the number's own cap, 3 codes in
    # any 24 hours from every offer: the blocked number's codes count there
    # too, so its 429 and Retry-After are the open number's.
    again_blocked, again_open = (
        sent(client, creator, blocked_phone),
        sent(client, creator, open_phone),
    )
    blocked_answers.append(
        client.post(CODE_URL, headers=link(again_blocked["link_token"]))
    )
    open_answers.append(client.post(CODE_URL, headers=link(again_open["link_token"])))

    for blocked_answer, open_answer in zip(blocked_answers, open_answers, strict=True):
        assert blocked_answer.status_code == open_answer.status_code
        assert set(blocked_answer.headers) == set(open_answer.headers)
        assert blocked_answer.headers.get("Retry-After") == open_answer.headers.get(
            "Retry-After"
        )
        blocked_body, open_body = blocked_answer.json(), open_answer.json()
        blocked_body.pop("request_id", None)
        open_body.pop("request_id", None)
        assert blocked_body == open_body
    assert [answer.status_code for answer in blocked_answers] == [202, 202, 202, 409, 429]
    assert blocked_answers[0].json() == {"expires_in_seconds": 300}
    assert blocked_answers[3].json()["code"] == "direct_offer_codes_used_up"
    assert blocked_answers[4].json()["code"] == "otp_send_limit_reached"
    # Nothing reached the blocked number; the open one had its three codes.
    assert [code.phone for code in sender.sent] == [open_phone] * 3
    # The creator's 10 a day counts the blocked number's 3 as well: 6 so
    # far, 4 more elsewhere, and the eleventh is refused.
    rest = [sent(client, creator, fake_phone()) for _ in range(5)]
    answers = [client.post(CODE_URL, headers=link(o["link_token"])) for o in rest]
    assert [a.status_code for a in answers] == [202, 202, 202, 202, 429]
    assert answers[4].json()["code"] == "direct_offer_code_daily_limit"


@pytest.mark.parametrize("blocker", ["creator", "brand"])
def test_a_direct_offer_is_never_accepted_across_a_block_and_never_tells(
    client, db, clock, monkeypatch, unlimited, blocker
):
    """A code that reached the number before a block, either way, still
    accepts nothing: the acceptance is refused exactly as an expired offer's
    is, status, body and every header alike, so the creator, who holds the
    link, cannot tell a block from an offer that ran out; and the code stays
    unused (item 59, D-207)."""
    from datetime import timedelta

    from app.main import app
    from app.modules.auth.models.account import Account
    from app.modules.auth.models.otp_challenge import OtpChallenge
    from app.modules.auth.sender import FakeOtpSender, get_otp_sender
    from tests.direct_offers import (
        ACCEPT_URL,
        accept_body,
        code_for,
        link,
        phone_of,
        sent,
        switch_on,
    )

    switch_on(monkeypatch)
    sender = FakeOtpSender()
    app.dependency_overrides[get_otp_sender] = lambda: sender
    creator, brand = creator_user(db, clock), brand_user(db, clock)
    phone = phone_of(db, brand)
    offer = sent(client, creator, phone)
    code = code_for(client, sender, offer["link_token"], phone)
    brand_id, creator_id = ids(db, brand, creator)
    if blocker == "creator":
        placed = client.post(URL, json={"brand_id": brand_id}, headers=creator.headers)
    else:
        placed = client.post(URL, json={"creator_id": creator_id}, headers=brand.headers)
    assert placed.status_code == 201, placed.text
    same_id = {"X-Request-ID": "same-request"}

    refused = client.post(
        ACCEPT_URL,
        json=accept_body(code, offer["terms_sha256"]),
        headers={**link(offer["link_token"]), **same_id},
    )
    running_out = sent(client, creator)
    clock.advance(timedelta(days=15))
    ran_out = client.post(
        ACCEPT_URL,
        json=accept_body("123456", running_out["terms_sha256"]),
        headers={**link(running_out["link_token"]), **same_id},
    )

    assert (refused.status_code, refused.json()["code"]) == (409, "direct_offer_expired")
    assert refused.status_code == ran_out.status_code
    assert refused.content == ran_out.content
    assert refused.headers.items() == ran_out.headers.items()
    # Nothing was made, and the code was left unused.
    assert (
        db.scalar(
            select(Account.id).where(Account.phone == phone, Account.role == "brand")
        )
        == brand.account_id
    )
    challenge = db.scalars(
        select(OtpChallenge)
        .where(OtpChallenge.phone == phone)
        .execution_options(populate_existing=True)
    ).one()
    assert challenge.consumed_at is None and challenge.attempts == 0
