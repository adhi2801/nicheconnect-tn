"""One UPI reference on more than one of a brand's payments (D-260).

The brand is asked to check it, once, and can always send it. The creator is
told to look in their bank app, and nothing of anybody else's payment.
"""

import json
import uuid
from datetime import timedelta

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import (
    ARRAY,
    String,
    cast,
    func,
    literal_column,
    or_,
    select,
    text,
    update,
)

from app.modules.deal_memo.models import DealMemo
from app.modules.payment_status import same_reference
from app.modules.payment_status.models import PaymentStatus, upi_number_sql
from tests.deal_flow import MEMOS_URL, accepted_memo, brand_user, creator_user, link_for
from tests.factories import fake_rrn
from tests.limited_sessions import limited_headers
from tests.query_counts import count_queries

BULK_URL = "/api/v1/brands/me/payments/mark-paid"
MINE_URL = "/api/v1/payments/mine"
ASKED = "reference_already_used"


class Deal:
    def __init__(self, client, clock, brand, creator):
        self.client, self.clock = client, clock
        self.brand, self.creator = brand, creator
        self.memo_id = accepted_memo(client, brand, creator)
        proof = client.post(
            f"{MEMOS_URL}/{self.memo_id}/proof",
            json={
                "content_url": link_for(self.memo_id),
                "format": "reel",
                "disclosure_confirmed": True,
            },
            headers=creator.headers,
        ).json()["id"]
        approved = client.post(
            f"{MEMOS_URL}/{self.memo_id}/proof/{proof}/approve", headers=brand.headers
        )
        assert approved.status_code == 200, approved.text

    def call(self, path, who, body=None):
        self.clock.advance(timedelta(minutes=1))
        return self.client.post(
            f"{MEMOS_URL}/{self.memo_id}/payment{path}", json=body, headers=who.headers
        )

    def send(self, reference, method="upi", **extra):
        body = {"method": method, "reference": reference} | extra
        return self.call("/mark-paid", self.brand, body)

    def send_rest(self, reference, **extra):
        about = self.read()["received_less_paise"]
        body = {
            "answer": "sent_rest",
            "received_less_paise": about,
            "method": "upi",
            "reference": reference,
        }
        return self.call("/received-less/answer", self.brand, body | extra)

    def less(self):
        said = self.call("/received-less", self.creator, {"amount_paise": 100})
        assert said.status_code == 200, said.text

    def read(self, who=None):
        response = self.client.get(
            f"{MEMOS_URL}/{self.memo_id}/payment",
            headers=(who or self.creator).headers,
        )
        assert response.status_code == 200, response.text
        return response.json()

    def told(self):
        return self.read()["same_reference"]


@pytest.fixture
def brand(db, clock):
    return brand_user(db, clock)


@pytest.fixture
def make(client, db, clock, brand):
    def deal(creator=None, brand=brand):
        return Deal(client, clock, brand, creator or creator_user(db, clock))

    return deal


def sent(deal, reference, **extra):
    response = deal.send(reference, **extra)
    assert response.status_code == 200, response.text
    return deal


# --- the brand is asked -----------------------------------------------------------


@pytest.mark.parametrize(
    "again",
    [
        "412345678901",
        "4123 4567 8901",
        "4123-4567-8901",
        "UPI Ref: 412345678901",
        "412345 678901",
        "412-345-678-901",
        "4123 - 4567 - 8901",
        # Whatever stands beside it.
        "412345678901/2",
        "UPI 1: 412345678901",
        "412345678901 31-12-2026",
        "4123 4567 8901 2 of 3",
        # Any script's digits.
        "\uff14\uff11\uff12\uff13\uff14\uff15\uff16\uff17\uff18\uff19\uff10\uff11",
        "\u0bea\u0be7\u0be8\u0be9\u0bea\u0beb\u0bec\u0bed\u0bee\u0bef\u0be6\u0be7",
    ],
)
def test_a_reference_given_for_another_creator_is_asked_about(make, again):
    sent(make(), "412345678901")
    second = make()

    refused = second.send(again)

    assert refused.status_code == 409
    assert refused.json()["code"] == ASKED
    assert second.read()["marked_paid_at"] is None


def test_the_longer_id_some_apps_show_is_compared_too(make):
    sent(make(), "T2612311234567890123456")

    assert make().send("t2612311234567890123456").json()["code"] == ASKED


def test_once_checked_it_is_recorded(make):
    sent(make(), "412345678901")

    assert make().send("412345678901", reference_checked=True).status_code == 200


def test_the_question_says_nothing_of_the_other_creator(make):
    first = sent(make(), "412345678901")

    text = make().send("412345678901").text

    payment = first.read()
    for secret in (first.memo_id, payment["id"], str(payment["amount_paise"])):
        assert secret not in text


@pytest.mark.parametrize("method", ["bank_transfer", "cash"])
def test_only_upi_is_compared(make, method):
    """A bank's bulk transfer may give one reference for many people."""
    first = sent(make(), "412345678901", method=method)
    second = sent(make(), "412345678901")
    third = sent(make(), "412345678901", method=method)

    assert [d.told() for d in (first, second, third)] == [None, None, None]


@pytest.mark.parametrize("note", ["paid on 31.12.2026", "paid 31/12/2026 14:30"])
def test_a_note_two_payments_may_share_is_not_a_reference(make, note):
    first = sent(make(), note)

    second = sent(make(), note)

    assert first.told() is None and second.told() is None


def test_another_brands_payments_are_never_compared(make, db, clock):
    sent(make(brand=brand_user(db, clock)), "412345678901")

    mine = sent(make(), "412345678901")

    assert mine.told() is None


def test_already_marked_comes_before_the_question(make):
    sent(make(), "412345678901")
    marked = sent(make(), "412345678902")

    assert marked.send("412345678901").json()["code"] == "payment_already_marked_paid"


# --- the rest of a payment ----------------------------------------------------------


def test_the_rest_cannot_quietly_repeat_the_first_payment(make):
    deal = sent(make(), "412345678901")
    deal.less()

    refused = deal.send_rest("4123 4567 8901")

    assert (refused.status_code, refused.json()["code"]) == (409, ASKED)
    assert deal.read()["brand_answer"] is None

    assert deal.send_rest("412345678901", reference_checked=True).status_code == 200
    assert deal.told()["also_for"] == "this_payment"


def test_nor_repeat_the_rest_it_gave_before(make):
    deal = sent(make(), "412345678901")
    deal.less()
    assert deal.send_rest("412345678902").status_code == 200
    deal.less()

    assert deal.send_rest("412345678902").json()["code"] == ASKED


def test_the_rest_is_compared_with_another_creators_both_ways(make):
    first = sent(make(), "412345678901")
    first.less()
    assert first.send_rest("412345678902").status_code == 200

    # Another creator is given the number of the first one's rest,
    second = make()
    assert second.send("412345678902").json()["code"] == ASKED
    sent(second, "412345678903")
    second.less()
    # and the rest is given the number of the first one's payment.
    assert second.send_rest("412345678901").json()["code"] == ASKED


# --- the creator is told -------------------------------------------------------------


def test_both_creators_are_told_and_neither_learns_whose(make):
    first = sent(make(), "412345678901")
    second = sent(make(), "412345678901", reference_checked=True)

    for mine, other in ((first, second), (second, first)):
        amount = mine.read()["amount_paise"]
        assert mine.told() == {
            "also_for": "another_creator",
            "deals": 1,
            "amount_paise": amount,
        }
        assert other.memo_id not in json.dumps(mine.read())


def test_one_payment_for_several_of_a_creators_deals_asks_nothing(make, db, clock):
    creator = creator_user(db, clock)
    deals = [sent(make(creator), "412345678901") for _ in range(2)]

    total = sum(deal.read()["amount_paise"] for deal in deals)
    for deal in deals:
        assert deal.told() == {
            "also_for": "your_other_deals",
            "deals": 2,
            "amount_paise": total,
        }


def test_another_creator_is_told_before_the_creators_own_deals(make, db, clock):
    creator = creator_user(db, clock)
    mine = [sent(make(creator), "412345678901") for _ in range(2)]
    sent(make(), "412345678901", reference_checked=True)

    told = mine[0].told()

    # Their own two deals are counted, and nothing of the other's.
    assert (told["also_for"], told["deals"]) == ("another_creator", 2)
    assert told["amount_paise"] == sum(d.read()["amount_paise"] for d in mine)


def test_it_is_gone_once_the_creator_confirms(make):
    first = sent(make(), "412345678901")
    second = sent(make(), "412345678901", reference_checked=True)
    assert first.call("/confirm", first.creator).status_code == 200

    assert first.told() is None
    # The other still has to look.
    assert second.told()["also_for"] == "another_creator"


def test_a_limited_sign_in_is_told_nothing_of_deals_begun_before_it(
    client, db, clock, brand, make
):
    """The totals would name what the account's owner earned before (AU1)."""
    creator = creator_user(db, clock)
    before = sent(make(creator), "412345678901")
    db.execute(
        update(DealMemo)
        .where(DealMemo.id == uuid.UUID(before.memo_id))
        .values(created_at=clock.now, sent_at=clock.now)
    )
    clock.advance(timedelta(hours=1))
    opened = clock.now
    after = sent(make(creator), "412345678901")
    db.execute(
        update(DealMemo)
        .where(DealMemo.id == uuid.UUID(after.memo_id))
        .values(created_at=clock.now, sent_at=clock.now)
    )
    limited = limited_headers(db, creator.account_id, opened=opened, now=clock.now)

    one = client.get(f"{MEMOS_URL}/{after.memo_id}/payment", headers=limited)
    listed = client.get(MINE_URL, headers=limited)

    assert one.status_code == listed.status_code == 200, (one.text, listed.text)
    assert one.json()["same_reference"] is None
    assert [
        (item["deal_memo_id"], item["same_reference"]) for item in listed.json()["items"]
    ] == [(after.memo_id, None)]
    assert after.told()["also_for"] == "your_other_deals"


def test_it_is_back_when_the_confirmation_is_taken_back(client, make):
    first = sent(make(), "412345678901")
    sent(make(), "412345678901", reference_checked=True)
    assert first.call("/confirm", first.creator).status_code == 200

    undone = client.delete(
        f"{MEMOS_URL}/{first.memo_id}/payment/confirm", headers=first.creator.headers
    )

    assert undone.status_code == 200, undone.text
    assert undone.json()["same_reference"]["also_for"] == "another_creator"


def test_both_are_told_when_neither_was_asked(db, make):
    """Two marked at the same moment, neither of which could see the other."""
    first, second = sent(make(), "412345678901"), sent(make(), "412345678902")
    db.execute(
        update(PaymentStatus)
        .where(PaymentStatus.deal_memo_id == uuid.UUID(second.memo_id))
        .values(reference="412345678901")
    )

    assert first.told()["also_for"] == second.told()["also_for"] == "another_creator"


def test_a_reference_used_once_says_nothing(make):
    assert sent(make(), "412345678901").told() is None
    assert make().told() is None


# --- lists -------------------------------------------------------------------------


def listed(client, who):
    response = client.get(MINE_URL, headers=who.headers)
    assert response.status_code == 200, response.text
    return {
        item["deal_memo_id"]: item["same_reference"] for item in response.json()["items"]
    }


def test_the_list_says_the_same_as_the_payment(client, make, brand):
    deals = [sent(make(), "412345678901", reference_checked=True) for _ in range(2)]
    deals.append(sent(make(), "412345678902"))

    found = listed(client, brand)

    assert found == {deal.memo_id: deal.told() for deal in deals}
    assert [found[d.memo_id] is None for d in deals] == [False, False, True]


def test_a_longer_list_costs_no_more_queries(client, make, brand):
    def cost():
        with count_queries() as statements:
            listed(client, brand)
        return len(statements)

    for _ in range(2):
        sent(make(), "412345678901", reference_checked=True)
    few = cost()
    for _ in range(3):
        sent(make(), "412345678901", reference_checked=True)

    assert cost() == few


# --- many at once --------------------------------------------------------------------


def mark(client, brand, *rows):
    body = {"payments": [{"method": "upi"} | row for row in rows]}
    response = client.post(BULK_URL, json=body, headers=brand.headers)
    assert response.status_code == 200, response.text
    return response.json()["results"]


def codes(results):
    return [r["problem"]["code"] if r["problem"] else "recorded" for r in results]


def test_two_creators_in_one_batch_are_both_asked_about(client, make, brand):
    """Either could be the slip, so neither is recorded."""
    first, second, third = make(), make(), make()

    results = mark(
        client,
        brand,
        {"memo_id": first.memo_id, "reference": "412345678901"},
        {"memo_id": second.memo_id, "reference": "4123 4567 8901"},
        {"memo_id": third.memo_id, "reference": "412345678902"},
    )

    assert codes(results) == [ASKED, ASKED, "recorded"]


def test_the_brand_answers_row_by_row(client, make, brand):
    first, second = make(), make()

    results = mark(
        client,
        brand,
        {
            "memo_id": first.memo_id,
            "reference": "412345678901",
            "reference_checked": True,
        },
        {"memo_id": second.memo_id, "reference": "412345678901"},
    )

    assert codes(results) == ["recorded", ASKED]
    assert results[0]["payment"]["same_reference"] is None


def test_a_recorded_row_says_what_it_shares(client, make, brand):
    rows = [
        {"memo_id": d.memo_id, "reference": "412345678901", "reference_checked": True}
        for d in (make(), make())
    ]

    results = mark(client, brand, *rows)

    assert [r["payment"]["same_reference"]["also_for"] for r in results] == [
        "another_creator"
    ] * 2


def test_a_batch_is_compared_with_what_was_marked_before(client, make, brand):
    sent(make(), "412345678901")

    results = mark(
        client, brand, {"memo_id": make().memo_id, "reference": "412345678901"}
    )

    assert codes(results) == [ASKED]


def test_one_creators_deals_in_one_batch_ask_nothing(client, make, brand, db, clock):
    creator = creator_user(db, clock)
    rows = [
        {"memo_id": make(creator).memo_id, "reference": "412345678901"} for _ in range(2)
    ]

    assert codes(mark(client, brand, *rows)) == ["recorded"] * 2


def test_a_row_that_cannot_be_recorded_asks_nothing_of_the_others(client, make, brand):
    marked = sent(make(), "412345678902")

    results = mark(
        client,
        brand,
        {"memo_id": marked.memo_id, "reference": "412345678901"},
        {"memo_id": str(uuid.uuid4()), "reference": "412345678901"},
        {"memo_id": make().memo_id, "reference": "412345678901"},
    )

    assert codes(results) == [
        "payment_already_marked_paid",
        "memo_not_found",
        "recorded",
    ]


def test_a_row_refused_for_its_reference_asks_nothing_of_the_others(client, make, brand):
    results = mark(
        client,
        brand,
        {"memo_id": make().memo_id, "reference": "412345678901!"},
        {"memo_id": make().memo_id, "reference": "412345678901"},
    )

    assert codes(results) == ["invalid_payment_reference", "recorded"]


@pytest.mark.parametrize(
    ("reference", "number"),
    [
        ("41234567890", None),
        ("919876543210 412345678901", "412345678901"),
        ("919876543210/4123 4567 8901", "412345678901"),
        ("412345678901 919876543210", "412345678901"),
        # Alone, it may be a reference: nothing says it is not.
        ("919876543210", "919876543210"),
        ("9198765432101", "9198765432101"),
    ],
)
def test_which_number_is_read(reference, number):
    assert same_reference.upi_number("upi", reference) == number


# --- one rule, in the code and in the database --------------------------------------

BESIDE = st.text(alphabet="abUPI :/#.-", max_size=6)


@given(BESIDE, st.text(alphabet="0123456789", min_size=12, max_size=22), BESIDE)
def test_a_number_is_found_whatever_stands_beside_it(before, digits, after):
    assert same_reference.upi_number("upi", before + digits + after) == digits


@given(
    st.text(alphabet="0123456789", min_size=12, max_size=12),
    st.sampled_from([3, 4, 6]),
    st.sampled_from([" ", "-", "/", ".", " - ", ": "]),
)
def test_even_groups_are_one_number(digits, size, gap):
    written = gap.join(digits[at : at + size] for at in range(0, 12, size))

    assert same_reference.upi_number("upi", written) == digits
    assert same_reference.upi_number("cash", written) is None


# With mobiles among them, which chance alone would never write.
WRITTEN = st.lists(
    st.one_of(
        st.text(alphabet="0123456789 -/.:#aU", max_size=8),
        st.from_regex(r"91[5-9][0-9]{9}", fullmatch=True),
        st.from_regex(r"[0-9]{4}[ /-]?[0-9]{4}[ /-]?[0-9]{4}", fullmatch=True),
    ),
    max_size=4,
).map("".join)


@given(st.lists(WRITTEN, max_size=40))
@settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_the_database_reads_a_number_as_the_code_does(db, written):
    """Or a payment would be missed by the search, or found and passed over."""
    number = upi_number_sql("typed")
    found = db.scalars(
        select(literal_column(number, String)).select_from(
            func.unnest(cast(written, ARRAY(String))).alias("typed")
        )
    ).all()

    assert found == [same_reference.upi_number("upi", one) for one in written]


def test_the_search_can_use_both_indexes(db):
    """Written another way, it would read every payment on the platform."""
    db.execute(text("SET LOCAL enable_seqscan = off"))
    search = select(PaymentStatus.id).where(
        or_(
            same_reference._has_number("", ["412345678901"]),
            same_reference._has_number("rest_", ["412345678901"]),
        )
    )
    sql = search.compile(db.get_bind(), compile_kwargs={"literal_binds": True})

    plan = "\n".join(db.scalars(text(f"EXPLAIN {sql}".replace(":", "\\:"))))

    # Read by the reference itself; a whole index read and filtered is no help.
    looked_up = [line for line in plan.splitlines() if "Index Cond" in line]
    assert len(looked_up) == 2, plan
    assert "ix_payment_status_upi_digits" in plan, plan
    assert "ix_payment_status_rest_upi_digits" in plan, plan


def test_the_helper_never_repeats_itself():
    assert fake_rrn() != fake_rrn()
