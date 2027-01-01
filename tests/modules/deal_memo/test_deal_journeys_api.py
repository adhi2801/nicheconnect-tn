"""A deal agreed is finished whatever happens around it (the checks of C15 and C16).

Work sent and money owed must not be lost because the brand changed hands, one
side blocked the other, a page was taken down, or an account was suspended: each
deal here goes from its pictures to the money confirmed with that in the middle.
"""

from collections.abc import Iterator

import pytest

from app.core import storage
from tests.deal_flow import MEMOS_URL, accepted_memo, brand_user, creator_user
from tests.factories import create_account
from tests.modules.admin.test_takedowns_api import brand_id_of, creator_id_of, withhold
from tests.modules.auth.test_suspension_api import restore, suspend
from tests.modules.deal_memo.test_proof_file_links_api import clean, png, proof_with
from tests.modules.me import test_team_api as team
from tests.modules.me import test_team_piece2_api as piece2
from tests.modules.test_attention_api import items_of

BLOCKS = "/api/v1/me/blocks"
CASH = {"method": "cash", "reference": "cash"}


@pytest.fixture(autouse=True)
def empty_store() -> Iterator[None]:
    storage.memory_store().clear()
    yield
    storage.memory_store().clear()


class Journey:
    """One deal, from accepted to paid, a step at a time."""

    def __init__(self, client, db, clock):
        self.client, self.db, self.clock = client, db, clock
        self.brand, self.creator = brand_user(db, clock), creator_user(db, clock)
        self.memo_id = accepted_memo(client, self.brand, self.creator)
        self.proof_id = ""

    def call(self, who: str, method: str, path: str, /, **body):
        return self.client.request(
            method,
            f"{MEMOS_URL}/{self.memo_id}{path}",
            json=body or None,
            headers=getattr(self, who).headers,
        )

    def did(self, who: str, method: str, path: str, /, **body):
        answer = self.call(who, method, path, **body)
        assert answer.status_code in (200, 201), answer.text
        return answer.json()

    def send_work(self) -> None:
        self.proof_id = proof_with(
            self.client, self.clock, self.creator, self.memo_id, png()
        )
        clean(self.db, self.clock)

    def open_pictures(self, who: str) -> None:
        answer = self.did(who, "GET", f"/proof/{self.proof_id}/files")
        assert [file["url"] is not None for file in answer] == [True]

    def ask_for_a_fix(self) -> None:
        self.did(
            "brand",
            "POST",
            f"/proof/{self.proof_id}/request-revision",
            note="Please show the shop's name.",
        )

    def approve(self) -> None:
        self.did("brand", "POST", f"/proof/{self.proof_id}/approve")

    def pay(self) -> None:
        self.did("brand", "POST", "/payment/mark-paid", **CASH)

    def confirm(self) -> None:
        self.did("creator", "POST", "/payment/confirm")

    def steps(self):
        """Every step of the deal, in order."""
        return [
            self.send_work,
            lambda: self.open_pictures("brand"),
            self.ask_for_a_fix,
            self.send_work,
            lambda: self.open_pictures("brand"),
            self.approve,
            self.pay,
            self.confirm,
        ]

    def finished(self) -> bool:
        payment = self.did("brand", "GET", "/payment")
        return payment["confirmed_at"] is not None

    def hand_over(self) -> None:
        """`brand` is its new owner from here on, and `former` the one before."""
        taker = team.join(
            self.client, self.db, self.clock, self.brand, "campaigns", "Kavi"
        )
        made = piece2.offer(self.client, self.brand, taker.member_id)
        assert made.status_code == 201, made.text
        done = piece2.accept(self.client, taker, keep=False)
        assert done.status_code == 200, done.text
        self.former, self.brand = self.brand, taker

    def block(self, who: str) -> None:
        body = (
            {"creator_id": creator_id_of(self.db, self.creator)}
            if who == "brand"
            else {"brand_id": brand_id_of(self.db, self.brand)}
        )
        placed = self.client.post(BLOCKS, json=body, headers=getattr(self, who).headers)
        assert placed.status_code == 201, placed.text

    def take_down(self, who: str) -> None:
        admin = type(self.brand)(create_account(self.db, "admin").id, "admin", self.clock)
        of = creator_id_of if who == "creator" else brand_id_of
        placed = withhold(self.client, admin, who, of(self.db, getattr(self, who)))
        assert placed.status_code == 201, placed.text


@pytest.fixture
def deal(client, db, clock):
    return Journey(client, db, clock)


EVENTS = {
    "nothing": lambda deal: None,
    "the brand changes hands": lambda deal: deal.hand_over(),
    "the brand blocks": lambda deal: deal.block("brand"),
    "the creator blocks": lambda deal: deal.block("creator"),
    "the creator's page is taken down": lambda deal: deal.take_down("creator"),
    "the brand's page is taken down": lambda deal: deal.take_down("brand"),
}
# Before any work, with work waiting, with money owed, and with it said to be sent.
MOMENTS = {"no work yet": 0, "work waiting": 1, "money owed": 6, "said to be sent": 7}


@pytest.mark.parametrize("moment", MOMENTS)
@pytest.mark.parametrize("event", EVENTS)
def test_the_deal_still_goes_from_its_pictures_to_the_money(deal, event, moment):
    for index, step in enumerate(deal.steps()):
        if index == MOMENTS[moment]:
            EVENTS[event](deal)
        step()

    assert deal.finished()


def test_work_waiting_at_a_hand_over_is_the_new_owners_alone(deal):
    deal.send_work()
    deal.hand_over()

    [waiting] = items_of(deal.client, deal.brand, "review_proof")
    assert waiting["memo_id"] == deal.memo_id
    files = f"/proof/{deal.proof_id}/files"
    assert deal.call("former", "GET", files).status_code == 404
    # With no brand left there is nothing of theirs to approve or pay for.
    for path, body in [
        (f"/proof/{deal.proof_id}/approve", {}),
        ("/payment/mark-paid", CASH),
    ]:
        refused = deal.call("former", "POST", path, **body)
        assert (refused.status_code, refused.json()["code"]) == (
            409,
            "brand_profile_required",
        )


def test_a_suspended_brand_still_owes_and_its_creator_can_still_say_so(deal):
    """Nobody escapes a debt by being suspended."""
    for step in deal.steps()[:7]:
        step()
    suspend(deal.db, deal.brand.account_id)

    assert deal.call("brand", "GET", "/payment").status_code == 403
    denied = deal.did("creator", "POST", "/payment/not-received")
    assert denied["not_received_at"] is not None
    taken_back = deal.call("creator", "DELETE", "/payment/not-received")
    assert taken_back.status_code == 204, taken_back.text
    deal.confirm()


def test_a_suspended_creator_is_still_paid_and_confirms_once_back(deal):
    deal.send_work()
    suspend(deal.db, deal.creator.account_id)

    deal.open_pictures("brand")
    deal.approve()
    deal.pay()
    assert not deal.finished()
    refused = deal.call("creator", "POST", "/payment/confirm")
    assert refused.status_code == 403, refused.text

    restore(deal.db, deal.creator.account_id)
    deal.confirm()
    assert deal.finished()
