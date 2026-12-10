"""Warnings on free text (item 60): real wording that must flag, and must not.

The examples are the shapes reported in Indian creator scams (fake brands
asking for registration or shipping fees) and the ordinary business wording
that sits right next to them. A false positive found later becomes a case
here.
"""

import pytest

from app.core.text_flags import FieldFlag, field_flags, flags_in, without_contact_details


def money(text: str) -> bool:
    return "asks_for_money" in flags_in(text, money=True, contact=False)


@pytest.mark.parametrize(
    "text",
    [
        "Pay a registration fee of ₹2,000 to confirm your collaboration slot.",
        "A refundable security deposit of Rs 1500 is required.",
        "Processing fee ₹499 applies before we ship the products.",
        "Kindly pay the shipping charges and we will dispatch the hamper.",
        "Courier charges of ₹750 to be paid by the creator.",
        "Please pay first, the amount is refunded after the post goes live.",
        "Send ₹1,000 to this UPI to lock your spot.",
        "pay rs 999 to register for the campaign",
        "Verification fee: INR 300",
        "Joining fees are refundable once you complete 3 posts.",
    ],
)
def test_a_request_for_money_is_flagged(text):
    assert money(text)


@pytest.mark.parametrize(
    "text",
    [
        "We pay ₹5,000 per reel, within 7 days of approval.",
        "Budget: Rs 8,000 to Rs 15,000 depending on reach.",
        "We cover the shipping charges for the sample box.",
        "Fee: ₹12,000 for 3 reels and 2 stories.",
        "Payment by UPI after the content is approved.",
        "Free delivery of the product to your address in Coimbatore.",
        "Our registration with FSSAI is attached for reference.",
        "",
    ],
)
def test_ordinary_business_wording_is_not(text):
    assert not money(text)


@pytest.mark.parametrize(
    ("text", "flag"),
    [
        ("Call me on 98765 43210 to discuss", "phone_number"),
        ("My number is +91-9876543210", "phone_number"),
        ("reach me at 919876543210", "phone_number"),
        # Found by the property tests (D-090): each went unflagged before.
        ("call 987 654 3210", "phone_number"),
        ("call 9876 543 210", "phone_number"),
        ("call 09876543210", "phone_number"),
        ("call 98-76-54-32-10", "phone_number"),
        ("call 98765.43210", "phone_number"),
        ("Mail priya.eats@gmail.com", "email"),
        ("Send it to meena.cooks@okhdfcbank", "upi_id"),
        ("ping wa.me/919876543210", "messaging_link"),
        ("Join https://t.me/ammasweets_collabs", "messaging_link"),
        ("WhatsApp me for details", "messaging_link"),
    ],
)
def test_contact_details_are_flagged_before_a_deal(text, flag):
    assert flag in flags_in(text, money=False, contact=True)


@pytest.mark.parametrize(
    "text",
    [
        "I have 12,000 followers and 4.2% engagement.",
        "Posted 3 reels in September 2026, reach 45,000.",
        "Order 12345678 shipped.",
        "Tracking number 4419876543210 from the courier.",
        "Invoice 98765432101 attached.",
        "Find our menu at ammasweets.in",
        # Beside the wider phone pattern (D-090): ranges, dates and rates.
        "Budget 6000 - 9000 per reel.",
        "Shoot on 2026-10-12, post by 2026-10-20.",
        "Average 9.1k views, 4.2% engagement, 7 reels a month.",
        "Rates: ₹6,500 for a reel, ₹9,000 for two.",
    ],
)
def test_numbers_that_are_not_phones_are_not_flagged(text):
    assert flags_in(text, money=False, contact=True) == []


def test_an_email_is_not_also_a_upi_id():
    assert flags_in("priya@example.com", money=False, contact=True) == ["email"]


def test_nothing_is_flagged_when_neither_check_applies():
    text = "Pay ₹2,000 registration fee. Call 9876543210."

    assert flags_in(text, money=False, contact=False) == []


def test_flags_come_in_a_fixed_order():
    text = "Registration fee ₹500, WhatsApp me on 9876543210 or mail a@b.in"

    assert flags_in(text, money=True, contact=True) == [
        "asks_for_money",
        "phone_number",
        "email",
        "messaging_link",
    ]


FIELDS = {
    "title": "Pay a registration fee of ₹2,000 to confirm your collaboration slot.",
    "brief": None,
    "notes": "Questions? Mail someone@example.com any time.",
}


@pytest.mark.parametrize(
    ("money", "contact", "expected"),
    [
        (True, True, [("title", "asks_for_money"), ("notes", "email")]),
        (True, False, [("title", "asks_for_money")]),
        (False, True, [("notes", "email")]),
        (False, False, []),
    ],
)
def test_each_field_s_flags_named_by_field_in_the_order_given(money, contact, expected):
    """The mutation run found field_flags untested: which field, which flag, and
    which of the two readers' checks apply."""
    assert field_flags(FIELDS, money=money, contact=contact) == [
        FieldFlag(field=name, flag=flag) for name, flag in expected
    ]


# --- cutting contact details out of embedded text (D-221) -------------------


@pytest.mark.parametrize(
    ("text", "cut_away"),
    [
        ("Call me on 98765 43210 to discuss", "98765 43210"),
        ("call 09876543210", "09876543210"),
        ("My number is +91-9876543210", "9876543210"),
        ("Mail priya.eats@gmail.com", "priya.eats@gmail.com"),
        ("Send it to meena.cooks@okhdfcbank", "meena.cooks@okhdfcbank"),
        ("ping wa.me/919876543210", "wa.me"),
        ("Join https://t.me/ammasweets_collabs", "ammasweets_collabs"),
        ("chat.whatsapp.com/KxY7abcInviteCode", "KxY7abcInviteCode"),
        ("https://wa.me/message/ABCDEF123", "ABCDEF123"),
        ("telegram id: ammasweets", "ammasweets"),
        ("Telegram me @ammasweets", "ammasweets"),
        ("WhatsApp me for details", "WhatsApp me"),
    ],
)
def test_each_kind_of_contact_detail_is_cut(text, cut_away):
    """One guard, one test: each pattern is shown cutting on its own."""
    cut = without_contact_details(text)

    assert cut_away not in cut
    assert flags_in(cut, money=False, contact=True) == []


@pytest.mark.parametrize(
    ("text", "joined"),
    [
        ("UPI priya@oksbi9876543210_", "priya@oksbi"),
        ("Pay priya@oksbi9876543210\u0b95\u0bcd\u0b95\u0bc1", "priya@oksbi"),
        (" me@whats9876525467xtelegram_", "me@whats"),
    ],
)
def test_a_detail_one_cut_joins_together_is_cut_too(text, joined):
    """Cutting the phone number joins the text either side into a UPI ID,
    which the first pass, already past the UPI pattern, never saw (found by
    the independent review of D-221)."""
    cut = without_contact_details(text)

    assert joined not in cut
    assert flags_in(cut, money=False, contact=True) == []


def test_an_email_is_cut_whole_not_left_as_a_domain():
    """Cut before the UPI pattern runs, or ".com" would be left behind."""
    assert without_contact_details("Mail priya@example.com now") == "Mail   now"


def test_the_words_around_a_cut_stay_apart():
    assert without_contact_details("food98765 43210travel") == "food travel"
    assert without_contact_details("food 98765 43210 travel").split() == [
        "food",
        "travel",
    ]


@pytest.mark.parametrize(
    "text",
    [
        "I have 12,000 followers and 4.2% engagement.",
        "Order 12345678 shipped.",
        "Find our menu at ammasweets.in",
        "Rates: ₹6,500 for a reel, ₹9,000 for two.",
        "Shoot on 2026-10-12, post by 2026-10-20.",
    ],
)
def test_ordinary_text_is_left_exactly_as_written(text):
    assert without_contact_details(text) == text
