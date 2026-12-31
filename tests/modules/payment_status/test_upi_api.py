"""Paying a creator by UPI (D-085, D-266): the creator's UPI ID, given with consent, and
the brand paying it from its own UPI app.

The rules that matter: nobody can add one until the notice exists; consent
is explicit and versioned; a phone-number UPI ID is refused; withdrawing is
always possible; only the brand on the deal sees the ID, and only while the
payment is open; no link above UPI's limit; and nothing here ever moves
money.

Since item 82 (D-107) setting one needs a code for that exact ID, and a new
ID waits 24 hours before brands see it: those rules are tested in
test_upi_hold_api.py. Here, `give` asks for the code as an app would, and
`give_and_wait` lets the 24 hours pass.
"""

from datetime import timedelta
from urllib.parse import parse_qs

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.rate_limit import limiter
from app.modules.auth.models.creator import Creator
from app.modules.payment_status import upi_service
from app.modules.payment_status.upi_change_models import UPI_CHANGE_HOLD
from app.modules.payment_status.upi_router import PAY_DETAILS_LIMIT, WRITE_LIMIT
from tests.deal_flow import (
    LINK,
    MEMOS_URL,
    Clock,
    User,
    accepted_memo,
    brand_user,
    creator_user,
)
from tests.step_up import download_export, with_code

URL = "/api/v1/creators/me/upi"
NOTICE = "upi-2026-10"
UPI_ID = "meena.cooks@okhdfcbank"


@pytest.fixture(autouse=True)
def notice_ready(monkeypatch):
    """The notice exists, as it will once the validation pack supplies it."""
    monkeypatch.setattr(settings, "upi_notice_version", NOTICE)


@pytest.fixture
def creator(db, clock) -> User:
    return creator_user(db, clock)


@pytest.fixture
def brand(db, clock) -> User:
    return brand_user(db, clock)


def give(
    client,
    user: User,
    upi_id: str = UPI_ID,
    *,
    with_step_up: bool = True,
    **overrides: object,
):
    """Set a UPI ID with a code asked for it; without, for answers that come first."""
    body: dict[str, object] = {
        "upi_id": upi_id,
        "consent": True,
        "notice_version": NOTICE,
    }
    body.update(overrides)
    headers = (
        with_code(client, user.headers, "set_upi_id", upi_id=upi_id.lower())
        if with_step_up
        else user.headers
    )
    return client.put(URL, json=body, headers=headers)


def give_and_wait(client, clock: Clock, user: User, upi_id: str = UPI_ID):
    """Set a UPI ID and let its 24 hours pass, so brands see it."""
    response = give(client, user, upi_id)
    assert response.status_code == 200, response.text
    clock.advance(UPI_CHANGE_HOLD)
    return response


def approved_deal(client, brand: User, creator: User, **memo_fields: object) -> str:
    """A deal whose work is approved, so its payment record is open."""
    memo_id = accepted_memo(client, brand, creator, **memo_fields)
    proof_id = client.post(
        f"{MEMOS_URL}/{memo_id}/proof",
        json={"content_url": LINK, "format": "reel", "disclosure_confirmed": True},
        headers=creator.headers,
    ).json()["id"]
    approved = client.post(
        f"{MEMOS_URL}/{memo_id}/proof/{proof_id}/approve", headers=brand.headers
    )
    assert approved.status_code == 200, approved.text
    return memo_id


def pay_details(client, user: User, memo_id: str):
    return client.get(f"{MEMOS_URL}/{memo_id}/payment/pay-details", headers=user.headers)


def assert_problem(response, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    assert response.json()["code"] == code


# --- the creator's own UPI ID -------------------------------------------------------------


def test_nobody_can_add_one_until_the_notice_exists(client, creator, monkeypatch):
    monkeypatch.setattr(settings, "upi_notice_version", None)

    assert_problem(give(client, creator), 503, "upi_not_open_yet")


def stamp(moment) -> str:
    return moment.isoformat().replace("+00:00", "Z")


def test_a_creator_gives_their_upi_id_with_consent(client, creator, clock):
    given_at = clock.now
    response = give(client, creator, "Meena.Cooks@OKHDFCBANK")

    assert response.status_code == 200, response.text
    waiting = response.json()["waiting"]
    assert waiting["upi_id"] == UPI_ID  # stored in one spelling
    assert waiting["notice_version"] == NOTICE
    assert waiting["consented_at"] == stamp(given_at)

    clock.advance(UPI_CHANGE_HOLD)
    body = client.get(URL, headers=creator.headers).json()
    assert body["upi_id"] == UPI_ID
    assert body["consented_at"] == stamp(given_at)
    assert body["waiting"] is None


def test_none_given_reads_as_nothing(client, creator):
    assert client.get(URL, headers=creator.headers).json() == {
        "upi_id": None,
        "consented_at": None,
        "notice_version": None,
        "updated_at": None,
        "waiting": None,
    }


@pytest.mark.parametrize(
    "overrides",
    [{"consent": False}, {"consent": None}, {"notice_version": ""}, {"note": "hi"}],
    ids=["consent refused", "consent missing", "no notice version", "unknown field"],
)
def test_consent_is_explicit(client, creator, overrides):
    body = {"upi_id": UPI_ID, "consent": True, "notice_version": NOTICE, **overrides}
    body = {key: value for key, value in body.items() if value is not None}

    response = client.put(URL, json=body, headers=creator.headers)

    assert response.status_code == 422


def test_consent_to_an_old_notice_is_sent_back(client, creator):
    assert_problem(
        give(client, creator, notice_version="upi-2026-01"), 409, "upi_notice_changed"
    )


@pytest.mark.parametrize(
    "upi_id",
    [
        "meena",
        "meena@",
        "@okaxis",
        "m@okaxis",
        "meena cooks@okaxis",
        "meena@1bank",
        "a@b@c",
    ],
)
def test_a_upi_id_that_is_not_one_is_refused(client, creator, upi_id):
    assert give(client, creator, upi_id, with_step_up=False).status_code == 422


WITH_A_NUMBER = [
    "9876543210@ybl",
    "919876543210@paytm",
    "09876543210@ybl",
    "6000000000@okaxis",
    # What PhonePe and others add for a second account.
    "9876543210-2@ybl",
    "9876543210.pay@okaxis",
    "meena9876543210@ybl",
    "meena.9876543210.cooks@ybl",
    "98765-43210@ybl",
    "98765.43210@ybl",
    "9_8_7_6_5_4_3_2_1_0@ybl",
    "98765--43210@ybl",
    "98765432101@ybl",
]


@pytest.mark.parametrize("upi_id", WITH_A_NUMBER)
def test_a_upi_id_with_a_phone_number_in_it_is_refused_and_says_why(
    client, creator, upi_id
):
    response = give(client, creator, upi_id, with_step_up=False)

    assert response.status_code == 422
    message = response.json()["errors"][0]["message"]
    assert "phone number" in message
    # A way out for everyone, one whose app gives no choice of name included.
    assert "add one with a name" in message
    assert "bank transfer" in message


@pytest.mark.parametrize("upi_id", ["98765@ybl", "meena987654321@ybl", "5876543210@ybl"])
def test_a_upi_id_with_digits_that_is_not_a_phone_number_is_fine(client, creator, upi_id):
    assert give(client, creator, upi_id).status_code == 200


def test_a_number_split_by_a_letter_is_a_known_limit(client, creator):
    """Not looked for (D-256 point 5): no app makes such an ID by itself."""
    assert give(client, creator, "98765x43210@ybl").status_code == 200


@pytest.mark.parametrize("upi_id", ["priya_1998_12_25_2001@ybl", "shop7000123456@ybl"])
def test_long_numbers_that_are_not_phones_are_refused_too(client, creator, upi_id):
    """The price of the rule, known and written down (D-256 point 3)."""
    assert give(client, creator, upi_id, with_step_up=False).status_code == 422


def test_changing_it_gives_consent_again(client, creator, clock):
    give_and_wait(client, clock, creator)
    clock.advance(timedelta(days=3))

    body = give(client, creator, "meena.new@okaxis").json()

    assert body["upi_id"] == UPI_ID  # still in effect for 24 hours
    assert body["waiting"]["upi_id"] == "meena.new@okaxis"
    assert body["waiting"]["consented_at"] == stamp(clock.now)


def test_withdrawing_deletes_it(client, creator, clock):
    give_and_wait(client, clock, creator)

    removed = client.delete(URL, headers=creator.headers)

    assert removed.status_code == 204
    assert client.get(URL, headers=creator.headers).json()["upi_id"] is None


def test_withdrawing_works_even_while_adding_is_closed(client, creator, monkeypatch):
    give(client, creator)
    monkeypatch.setattr(settings, "upi_notice_version", None)

    assert client.delete(URL, headers=creator.headers).status_code == 204
    assert client.delete(URL, headers=creator.headers).status_code == 204  # repeatable


def test_a_brand_has_no_upi_id(client, brand):
    assert client.get(URL, headers=brand.headers).status_code == 403
    assert give(client, brand, with_step_up=False).status_code == 403


def test_without_a_login_it_is_refused(client):
    assert client.get(URL).status_code == 401
    assert client.put(URL, json={}).status_code == 401
    assert client.delete(URL).status_code == 401


def test_giving_it_is_rate_limited(client, creator):
    """Counted whether or not a code came with it: every try is a try."""
    allowed = int(WRITE_LIMIT.split()[0])

    answers = [
        give(client, creator, with_step_up=False).status_code for _ in range(allowed + 1)
    ]

    assert answers[:allowed] == [401] * allowed
    assert answers[allowed] == 429


def test_it_is_in_the_creators_export_and_not_the_brands(client, clock, creator, brand):
    give_and_wait(client, clock, creator)
    give(client, creator, "meena.new@okaxis")
    # Two codes went on the IDs; the export takes two more (D-111). The
    # limiter counts real minutes, which the test's clock does not move.
    limiter.reset()

    creator_data = download_export(client, creator.headers).json()["data"]
    brand_data = download_export(client, brand.headers).json()["data"]

    [row] = creator_data["upi_id"]
    assert row["upi_id"] == UPI_ID
    assert row["notice_version"] == NOTICE
    [waiting] = creator_data["upi_id_change"]
    assert waiting["upi_id"] == "meena.new@okaxis"
    assert set(waiting) == set(upi_service.CHANGE_EXPORT_FIELDS)
    assert "upi_id" not in brand_data
    assert "upi_id_change" not in brand_data


# --- the brand paying --------------------------------------------------------------------


def test_the_brand_gets_a_code_to_scan_for_the_open_payment(
    client, db, clock, brand, creator
):
    give_and_wait(client, clock, creator)
    memo_id = approved_deal(client, brand, creator)
    name = db.scalar(
        select(Creator.display_name).where(Creator.account_id == creator.account_id)
    )

    response = pay_details(client, brand, memo_id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["upi_id"] == UPI_ID
    assert body["amount_paise"] == 800_000
    assert body["currency"] == "INR"
    assert body["unavailable_reason"] is None
    assert body["qr_text"] == upi_service.qr_text(
        UPI_ID, name, 800_000, "Pongal sweets launch"
    )
    assert body["qr_text"].startswith("upi://pay?pa=meena.cooks@okhdfcbank&pn=")
    assert "&am=8000.00&cu=INR&tn=Pongal%20sweets%20launch" in body["qr_text"]


def test_a_fresh_upi_id_is_flagged_to_the_brand(client, clock, brand, creator):
    """Counted from when brands began to see it, the end of its wait."""
    memo_id = approved_deal(client, brand, creator)
    give_and_wait(client, clock, creator)

    body = pay_details(client, brand, memo_id).json()
    assert body["upi_id_changed_recently"] is True
    assert body["upi_id_set_at"] == stamp(clock.now)

    clock.advance(timedelta(hours=25))
    assert pay_details(client, brand, memo_id).json()["upi_id_changed_recently"] is False


def test_without_a_upi_id_the_brand_is_told_to_pay_another_way(client, brand, creator):
    memo_id = approved_deal(client, brand, creator)

    body = pay_details(client, brand, memo_id).json()

    assert body["qr_text"] is None
    assert body["upi_id"] is None
    assert body["unavailable_reason"] == "no_upi_id"


def test_above_upis_limit_there_is_no_code(client, clock, brand, creator):
    give_and_wait(client, clock, creator)
    memo_id = approved_deal(client, brand, creator, fee_amount_paise=1_00_001 * 100)

    body = pay_details(client, brand, memo_id).json()

    assert body["qr_text"] is None
    assert body["unavailable_reason"] == "above_upi_limit"


def test_exactly_at_the_limit_there_is_a_code(client, clock, brand, creator):
    give_and_wait(client, clock, creator)
    memo_id = approved_deal(client, brand, creator, fee_amount_paise=1_00_000 * 100)

    body = pay_details(client, brand, memo_id).json()

    assert body["unavailable_reason"] is None
    assert "&am=100000.00&" in body["qr_text"]


def test_once_marked_paid_the_upi_id_is_not_shown_again(client, clock, brand, creator):
    give_and_wait(client, clock, creator)
    memo_id = approved_deal(client, brand, creator)
    client.post(
        f"{MEMOS_URL}/{memo_id}/payment/mark-paid",
        json={"method": "upi", "reference": "412345678901"},
        headers=brand.headers,
    )

    assert_problem(
        pay_details(client, brand, memo_id), 409, "payment_already_marked_paid"
    )


def test_before_the_work_is_approved_there_is_nothing_to_pay(
    client, clock, brand, creator
):
    give_and_wait(client, clock, creator)
    memo_id = accepted_memo(client, brand, creator)

    assert_problem(pay_details(client, brand, memo_id), 404, "payment_record_not_found")


def test_the_creator_does_not_read_pay_details(client, brand, creator):
    memo_id = approved_deal(client, brand, creator)

    assert pay_details(client, creator, memo_id).status_code == 403


def test_another_brand_cannot_see_the_upi_id(client, db, clock, brand, creator):
    give_and_wait(client, clock, creator)
    memo_id = approved_deal(client, brand, creator)

    assert_problem(
        pay_details(client, brand_user(db, clock), memo_id), 404, "memo_not_found"
    )


def test_pay_details_need_a_login(client, brand, creator):
    memo_id = approved_deal(client, brand, creator)

    assert client.get(f"{MEMOS_URL}/{memo_id}/payment/pay-details").status_code == 401


def test_pay_details_are_rate_limited_harder_than_other_reads(client, brand, creator):
    memo_id = approved_deal(client, brand, creator)
    allowed = int(PAY_DETAILS_LIMIT.split()[0])

    answers = [
        pay_details(client, brand, memo_id).status_code for _ in range(allowed + 1)
    ]

    assert allowed < 60
    assert answers[:allowed] == [200] * allowed
    assert answers[allowed] == 429


# --- the code itself ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("paise", "amount"),
    [(800_000, "8000.00"), (5, "0.05"), (1_00_000_00, "100000.00"), (12_345, "123.45")],
)
def test_the_amount_is_rupees_with_two_decimals(paise, amount):
    assert f"&am={amount}&" in upi_service.qr_text(UPI_ID, "Meena", paise, "x")


def test_only_the_upi_ids_own_at_sign_is_left_as_it_is():
    """As NPCI's examples write it; one in a name or a note is encoded."""
    text = upi_service.qr_text("a.b@okaxis", "Meena @ home", 100, "with @brand")

    assert "?pa=a.b@okaxis&" in text
    assert text.count("@") == 1


def test_the_longest_tamil_name_and_note_still_make_a_code_a_phone_can_read():
    name, note = (
        ("\u0bae\u0bc0\u0ba9\u0bbe " * 20)[:100],
        "\u0baa\u0bca\u0b99\u0bcd\u0b95\u0bb2\u0bcd " * 10,
    )

    text = upi_service.qr_text("a" * 116 + "@okhdfcbank", name, 1_00_000_00, note)
    fields = parse_qs(text.removeprefix("upi://pay?"))

    # What a QR code of size 15 holds at medium error correction.
    assert len(text) <= 412
    # Whole words only, from the start.
    assert name.startswith(fields["pn"][0] + " ")
    assert note.startswith(fields["tn"][0] + " ")


def test_one_long_word_is_cut_and_a_short_name_is_not():
    long = parse_qs(
        upi_service.qr_text(UPI_ID, "\u0bae" * 100, 100, "x").partition("?")[2]
    )
    short = parse_qs(
        upi_service.qr_text(UPI_ID, "Meena Cooks", 100, "x").partition("?")[2]
    )

    assert long["pn"] == ["\u0bae" * 13]
    assert short["pn"] == ["Meena Cooks"]


def test_no_link_to_open_is_ever_offered(client, clock, brand, creator):
    """UPI apps must refuse a link that pays a person (NPCI, OC 76A)."""
    give_and_wait(client, clock, creator)
    memo_id = approved_deal(client, brand, creator)

    body = pay_details(client, brand, memo_id).json()

    assert "pay_link" not in body
    assert [name for name, value in body.items() if "upi://" in str(value)] == ["qr_text"]


def test_every_value_is_percent_encoded():
    link = upi_service.qr_text("a.b@okaxis", "Meena & Co", 100, "Diwali: 2 reels/day")

    assert "pn=Meena%20%26%20Co" in link
    assert "tn=Diwali%3A%202%20reels%2Fday" in link
    assert " " not in link


def test_only_person_to_person_fields_are_sent():
    link = upi_service.qr_text(UPI_ID, "Meena", 100, "x")
    keys = [part.split("=")[0] for part in link.removeprefix("upi://pay?").split("&")]

    assert keys == ["pa", "pn", "am", "cu", "tn"]


def test_the_note_is_kept_short():
    link = upi_service.qr_text(UPI_ID, "Meena", 100, "x" * 80)

    assert link.endswith("tn=" + "x" * upi_service.NOTE_MAX_LENGTH)


# --- the database's own rules -------------------------------------------------------------


def _insert(db, creator_id, upi_id: str, notice: str = NOTICE) -> None:
    db.execute(
        text(
            "INSERT INTO creator_upi (creator_id, upi_id, consented_at, notice_version) "
            "VALUES (:creator_id, :upi_id, now(), :notice)"
        ),
        {"creator_id": creator_id, "upi_id": upi_id, "notice": notice},
    )


def _creator_id(db, user: User):
    return db.scalar(select(Creator.id).where(Creator.account_id == user.account_id))


@pytest.mark.parametrize("upi_id", WITH_A_NUMBER)
def test_the_database_refuses_a_number_anywhere_in_the_name(db, creator, upi_id):
    with pytest.raises(IntegrityError, match="upi_id_not_a_phone_number"):
        _insert(db, _creator_id(db, creator), upi_id)


@pytest.mark.parametrize(
    ("upi_id", "notice", "constraint"),
    [
        ("9876543210@ybl", NOTICE, "upi_id_not_a_phone_number"),
        ("Meena@okaxis", NOTICE, "upi_id_format"),
        ("meena", NOTICE, "upi_id_format"),
        (UPI_ID, "  ", "notice_version_not_blank"),
    ],
)
def test_the_database_refuses_a_bad_row(db, creator, upi_id, notice, constraint):
    with pytest.raises(IntegrityError, match=f"ck_creator_upi_{constraint}"):
        _insert(db, _creator_id(db, creator), upi_id, notice)


def test_the_database_keeps_one_per_creator(db, creator):
    _insert(db, _creator_id(db, creator), UPI_ID)

    with pytest.raises(IntegrityError, match="uq_creator_upi_creator_id"):
        _insert(db, _creator_id(db, creator), "meena.two@okaxis")
