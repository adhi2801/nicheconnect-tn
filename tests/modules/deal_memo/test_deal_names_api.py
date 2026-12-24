"""Which deal a row is (R1 of docs/PROPOSAL_FRONTEND_API_REQUESTS.md).

A row in "My deals" says the campaign and the other side, as the reader
knows them: a brand reads the creator's handle, a creator the brand's name.
On the list and on one deal; a team member reads as the brand.
"""

from sqlalchemy import select

from app.modules.auth.models.brand import Brand
from app.modules.auth.models.creator import Creator
from tests.deal_flow import MEMOS_URL, accepted_memo, brand_user, creator_user
from tests.modules.me.test_team_api import join


def test_each_side_reads_the_campaign_and_the_other_side(client, db, clock):
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    memo_id = accepted_memo(client, brand, creator)
    brand_name = db.scalar(select(Brand.name).where(Brand.account_id == brand.account_id))
    handle = db.scalar(
        select(Creator.handle).where(Creator.account_id == creator.account_id)
    )
    member = join(client, db, clock, brand, "finance")

    def row(user) -> dict:
        listed = client.get(f"{MEMOS_URL}/mine", headers=user.headers)
        assert listed.status_code == 200, listed.text
        [found] = [m for m in listed.json()["items"] if m["id"] == memo_id]
        one = client.get(f"{MEMOS_URL}/{memo_id}", headers=user.headers).json()
        names = ("campaign_id", "campaign_title", "counterparty_name")
        assert [one[name] for name in names] == [found[name] for name in names]
        return found

    assert row(creator)["counterparty_name"] == brand_name
    assert row(brand)["counterparty_name"] == handle
    assert row(member)["counterparty_name"] == handle
    assert row(creator)["campaign_title"] == "Pongal sweets launch"


def test_two_campaigns_with_one_title_are_told_apart_by_their_id(client, db, clock):
    # A brand runs "Pongal sweets launch" twice: a list grouped by title would
    # merge them, so each deal says which campaign it is on (D-241).
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    memo_ids = [accepted_memo(client, brand, creator) for _ in range(2)]

    for user in (brand, creator):
        listed = client.get(f"{MEMOS_URL}/mine", headers=user.headers).json()["items"]
        deals = {deal["id"]: deal for deal in listed if deal["id"] in memo_ids}
        assert len(deals) == 2
        assert {deal["campaign_title"] for deal in deals.values()} == {
            "Pongal sweets launch"
        }
        assert len({deal["campaign_id"] for deal in deals.values()}) == 2
        for deal in deals.values():
            # The same ID the list's own filter takes: it brings back that deal alone.
            kept = client.get(
                f"{MEMOS_URL}/mine",
                params={"campaign_id": deal["campaign_id"]},
                headers=user.headers,
            ).json()["items"]
            assert [found["id"] for found in kept] == [deal["id"]]
