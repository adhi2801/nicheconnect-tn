"""A dispute carries on whatever happens around it (the check of C17).

Money is being argued about, so nothing one side does, and nothing we do to an
account, may silence the other or leave the dispute with nobody to answer it:
the brand changing hands, a block either way, or the creator being withheld.
"""

import pytest

from tests.factories import create_account
from tests.modules.admin.test_takedowns_api import brand_id_of, creator_id_of, withhold
from tests.modules.disputes.test_dispute_closing_api import (
    ADDED,
    CLOSED,
    OPENED,
    REASON,
    Deal,
)
from tests.modules.me import test_team_api as team
from tests.modules.me import test_team_piece2_api as piece2
from tests.modules.test_attention_api import items_of

BLOCKS = "/api/v1/me/blocks"


@pytest.fixture
def deal(client, db, clock):
    return Deal(client, db, clock)


def hand_over(deal, *, keep: bool = False) -> None:
    """The brand goes to a member; `deal.brand` is its owner from here on."""
    taker = team.join(deal.client, deal.db, deal.clock, deal.brand, "campaigns", "Kavi")
    made = piece2.offer(deal.client, deal.brand, taker.member_id)
    assert made.status_code == 201, made.text
    done = piece2.accept(deal.client, taker, keep=keep)
    assert done.status_code == 200, done.text
    deal.former, deal.brand = deal.brand, taker


def test_a_dispute_open_at_a_hand_over_is_the_new_owners_to_answer(deal):
    deal.raised_by("creator")
    hand_over(deal)

    [waiting] = items_of(deal.client, deal.brand, "respond_to_dispute")
    assert waiting["memo_id"] == deal.memo_id
    deal.says("brand", note="I own the brand now, and I am looking into it.")
    assert items_of(deal.client, deal.brand, "respond_to_dispute") == []

    deal.says("creator")
    deal.did(deal.close("creator", "resolved_informally"))
    assert deal.told("brand") == [ADDED, CLOSED]
    assert deal.told("former") == [OPENED]


def test_a_former_owner_kept_as_an_admin_still_speaks_for_the_brand(deal):
    deal.raised_by("creator")
    hand_over(deal, keep=True)

    deal.says("former", note="I made this deal: the transfer went on the 20th.")
    deal.says("creator")

    assert deal.told("former") == [OPENED, ADDED]
    assert deal.told("brand") == [ADDED]


def test_a_former_owner_who_left_no_longer_reaches_the_dispute(deal):
    deal.raised_by("creator")
    hand_over(deal)

    assert deal.call("/dispute", "former", "GET").status_code == 404
    answer = deal.call("/dispute/entries", "former", note="Ignore the new owner.")
    assert answer.status_code == 404


def test_one_the_brand_raised_is_the_new_owners_to_end(deal):
    deal.raised_by("brand")
    hand_over(deal)

    assert deal.did(deal.close("brand", "resolved_withdrawn"))["state"] == (
        "resolved_withdrawn"
    )


@pytest.mark.parametrize("blocker", ["brand", "creator"])
@pytest.mark.parametrize("raised_first", [True, False])
def test_a_block_never_silences_a_dispute(deal, blocker, raised_first):
    """Or a brand that owes money would end the argument with one tap."""
    if raised_first:
        deal.raised_by("creator")
    body = (
        {"creator_id": creator_id_of(deal.db, deal.creator)}
        if blocker == "brand"
        else {"brand_id": brand_id_of(deal.db, deal.brand)}
    )
    placed = deal.client.post(BLOCKS, json=body, headers=getattr(deal, blocker).headers)
    assert placed.status_code == 201, placed.text

    if not raised_first:
        deal.raised_by("creator")
    deal.says("brand")
    deal.says("creator")
    assert len(deal.dispute("brand")["timeline"]) == 3
    assert deal.told("brand") == [OPENED, ADDED]
    assert deal.told("creator") == [ADDED]
    assert deal.did(deal.close("creator", "resolved_paid"))["state"] == "resolved_paid"


@pytest.mark.parametrize("who", ["creator", "brand"])
def test_someone_withheld_can_still_dispute_a_payment(deal, who):
    """A legal order hides a profile. It never costs its owner their money."""
    admin = type(deal.brand)(create_account(deal.db, "admin").id, "admin", deal.clock)
    of = creator_id_of if who == "creator" else brand_id_of
    placed = withhold(deal.client, admin, who, of(deal.db, getattr(deal, who)))
    assert placed.status_code == 201, placed.text

    deal.did(deal.call("/dispute", who, reason=REASON))
    deal.says("brand" if who == "creator" else "creator")
    deal.says(who)
    assert deal.did(deal.close(who, "resolved_informally"))["state"] == (
        "resolved_informally"
    )
