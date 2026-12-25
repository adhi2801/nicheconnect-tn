"""Warnings on free text (item 60): real wording that must flag, and must not.

The examples are the shapes reported in Indian creator scams (fake brands
asking for registration or shipping fees) and the ordinary business wording
that sits right next to them. A false positive found later becomes a case
here.
"""

import time

import pytest

from app.core.text_flags import (
    FieldFlag,
    _cut,
    _spoken_digits,
    field_flags,
    flags_in,
    without_contact_details,
)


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


# --- payment details in a creator's words on a deal (D-246) -----------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Pay me at meena.new@okaxis", ["upi_id"]),
        ("GPay: meena@ybl, or a/c 1234 5678 9012", ["upi_id", "bank_details"]),
        ("IFSC SBIN0001234", ["bank_details"]),
        # Full-width, as D-228 folds them.
        ("Pay meena\uff20okaxis", ["upi_id"]),
        # A PAN is for tax: no money can be sent to it.
        ("PAN ABCDE1234F for the TDS", []),
        ("Mail me at meena@example.com or call 98765 43210", []),
        ("The reel goes up on Friday", []),
    ],
)
def test_only_places_money_can_be_sent_are_payment_details(text, expected):
    assert flags_in(text, money=False, contact=False, payment=True) == expected


def test_payment_and_contact_together_name_each_flag_once():
    text = "Pay meena@okaxis, a/c 12345678901"

    assert flags_in(text, money=False, contact=True, payment=True) == [
        "upi_id",
        "bank_details",
    ]


def test_payment_details_are_not_looked_for_unless_asked():
    assert flags_in("Pay meena@okaxis", money=True, contact=False) == []
    assert field_flags(
        {"body": "Pay meena@okaxis"}, money=False, contact=False, payment=True
    ) == [FieldFlag(field="body", flag="upi_id")]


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


# --- wider shapes, flagged and cut alike (D-228) ----------------------------


def contact(text: str) -> list[str]:
    return flags_in(text, money=False, contact=True)


@pytest.mark.parametrize(
    "number",
    [
        "98765 - 43210",
        "98765  43210",
        "98765 \u2013 43210",
        "98765\u201443210",
        "+91 (98765) 43210",
        "(+91) 98765 43210",
        "+91 - 98765 43210",
        "0091 98765 43210",
        "98765, 43210",
        "98765\u00a043210",
    ],
)
def test_a_mobile_with_padding_between_its_halves_is_flagged_and_cut(number):
    text = f"Call me on {number} today"

    assert contact(text) == ["phone_number"]
    assert without_contact_details(text) == "Call me on   today"


@pytest.mark.parametrize(
    "text",
    [
        "call \uff19\uff18\uff17\uff16\uff15\uff14\uff13\uff12\uff11\uff10 now",
        "call ௯௮௭௬௫௪௩௨௧௦ now",
        "call \u096f\u096e\u096d\u096c\u096b\u096a\u0969\u0968\u0967\u0966 now",
        "call ௯௮௭௬௫ 43210 now",
    ],
)
def test_digits_drawn_in_another_script_are_read_as_digits(text):
    """Full-width, Tamil and Devanagari, every digit 0 to 9 of each."""
    assert contact(text) == ["phone_number"]
    assert without_contact_details(text) == "call   now"


def test_a_full_width_at_and_dot_are_read_as_an_email():
    text = "mail priya\uff20gmail\uff0ecom please"

    assert contact(text) == ["email"]
    assert without_contact_details(text) == "mail   please"


def test_what_is_left_after_a_cut_is_exactly_as_typed():
    """The cut is found in the folded copy and made in the text as written,
    including where one character folds to several: the ligature and the
    telephone sign beside the number are kept, and "9." written as one
    character (U+2490) is cut whole."""
    text = "\uff46\uff4f\uff4f\uff44 \ufb01ne ௯௮௭௬௫43210\u2121 கு"

    assert without_contact_details(text) == "\uff46\uff4f\uff4f\uff44 \ufb01ne  \u2121 கு"
    assert without_contact_details("ok \u24908765 43210 ok") == "ok   ok"


@pytest.mark.parametrize(
    ("text", "flag", "left"),
    [
        (
            "pay priya@okaxisக்கு anuppunga",
            "upi_id",
            "pay  க்கு anuppunga",
        ),
        (
            "mail priya.eats@gmail.comக்கு now",
            "email",
            "mail  க்கு now",
        ),
        ("அனுப்புpriya@ybl", "upi_id", "அனுப்பு "),
    ],
)
def test_an_address_with_a_tamil_word_joined_on_is_flagged_and_cut(text, flag, left):
    """A Tamil letter is a word character, so `\\b` never ended the handle."""
    assert contact(text) == [flag]
    assert without_contact_details(text) == left


def test_an_ascii_letter_after_a_handle_still_ends_no_upi_id():
    """The handle ends where ASCII ends: "insta@priya_eats" is not a UPI ID."""
    assert contact("follow insta@priya_eats") == []


@pytest.mark.parametrize(
    "address",
    [
        "priya [at] gmail [dot] com",
        "priya(at)gmail(dot)com",
        "priya {at} gmail {dot} co {dot} in",
        "priya <@> gmail <.> com",
        "priya@gmail dot com",
        "priya [at] ammasweets.in",
        "priya at gmail dot com",
        "priya at the rate gmail dot com",
        "priya at the rate of yahoo.co.in",
        "priya at rediffmail dot com",
        "priya at outlook dot com",
    ],
)
def test_an_email_written_out_is_flagged_and_cut(address):
    text = f"Contact {address} soon"

    assert contact(text) == ["email"]
    assert without_contact_details(text).split() == ["Contact", "soon"]


@pytest.mark.parametrize(
    "provider",
    [
        "gmail",
        "googlemail",
        "yahoo",
        "ymail",
        "rediffmail",
        "hotmail",
        "outlook",
        "live",
        "icloud",
        "protonmail",
        "proton",
        "zoho",
        "zohomail",
        "aol",
    ],
)
def test_each_mail_provider_counts_in_plain_words(provider):
    assert contact(f"priya at {provider} dot com") == ["email"]


@pytest.mark.parametrize("tld", ["com", "co", "in", "net", "org"])
def test_each_ending_counts_in_plain_words(tld):
    assert contact(f"priya at gmail dot {tld}") == ["email"]


@pytest.mark.parametrize(
    "text",
    [
        "Meet at the shop at 5 pm.",
        "Shop at amazon dot in for the box.",
        "We are at Anna Nagar, near the bank, 2nd floor.",
        "Call me at 5 pm on the 9th.",
        "Reach at gmail, the office.",
        "Posting at noon dot on time.",
    ],
)
def test_at_and_dot_in_ordinary_prose_are_not_an_email(text):
    assert contact(text) == []


@pytest.mark.parametrize(
    "number",
    [
        "044 2345 6789",
        "044-23456789",
        "(044) 23456789",
        "04423456789",
        "0452-2345678",
        "0452 - 2345678",
        "04652 234567",
        "+91 44 2345 6789",
        "0091-452-2345678",
        "(0452)2345678",
    ],
)
def test_a_landline_is_flagged_as_a_phone_number_and_cut(number):
    text = f"Office {number} weekdays"

    assert contact(text) == ["phone_number"]
    assert without_contact_details(text) == "Office   weekdays"


@pytest.mark.parametrize(
    "text",
    [
        "Order 0123456789 shipped.",
        "Code 00122345678 applied.",
        "Ref 0452 23456 dispatched.",
        "Code 0923456789 applied.",
        "Batch 044 1345 6789 packed.",
        "Tracking 044234567890 from the courier.",
    ],
)
def test_numbers_that_only_look_like_a_landline_are_not(text):
    """Ten digits with the 0, a code starting 9 or a 0, a number starting 0
    or 1, or a longer run: not a landline in the national plan."""
    assert contact(text) == []


@pytest.mark.parametrize(
    ("text", "detail"),
    [
        ("A/c no: 1234 5678 9012 please", "1234 5678 9012"),
        ("A / C 123456789 please", "123456789"),
        ("acc 123456789012345678 please", "123456789012345678"),
        ("acct no. 1234-5678-9012 please", "1234-5678-9012"),
        ("SBI account 12345678901 please", "12345678901"),
        ("bank details: HDFC 50100123456789 please", "50100123456789"),
        ("IFSC SBIN0001234 please", "SBIN0001234"),
        ("ifsc sbin0001234 please", "sbin0001234"),
        ("IFSC SBIN0RRDCGB please", "SBIN0RRDCGB"),
        ("PAN ABCDE1234F please", "ABCDE1234F"),
    ],
)
def test_bank_details_are_flagged_and_the_detail_cut(text, detail):
    """Only the number is cut: "account" tells a match nothing about anyone."""
    assert contact(text) == ["bank_details"]
    assert without_contact_details(text) == text.replace(detail, " ")


@pytest.mark.parametrize(
    "text",
    [
        "GSTIN 33ABCDE1234F1Z5, registered in Chennai.",
        "GST 33AABCU9603R1ZM on every invoice.",
        "Order 123456789012 shipped.",
        "Account reach grew 45% in 30 days.",
        "Our bank partner gives 10% off on 3000 orders.",
        "Bank holiday on 25-12-2026.",
        "accounts 123456789 and banking 123456789",
        "Account reach 98,765 in 30 days, 1,20,000 views.",
        "Follow amma0sweets for recipes.",
        "Code abcd0efg123 at checkout.",
        "Model SM-G990E, 128GB.",
        "Invoice INV-2026-000123 attached.",
        "PANCAKE1234 on the menu.",
        "ABCDE12345F is a batch code.",
        "XABCDE1234F is a batch code.",
    ],
)
def test_business_ids_and_long_numbers_are_not_bank_details(text):
    """A GSTIN carries a PAN inside it, but it is a business's public tax
    number, printed on every invoice: a brand showing it helps a creator
    check it is real, so it is never flagged or cut."""
    assert contact(text) == []
    assert without_contact_details(text) == text


def test_bank_details_are_not_a_warning_once_the_deal_is_agreed():
    """The brand needs them then, to pay the creator."""
    assert flags_in("A/c 12345678901, IFSC SBIN0001234", money=True, contact=False) == []


@pytest.mark.parametrize(
    ("text", "left"),
    [
        ("Food creator, insta @priya_eats, Madurai", "Food creator,  , Madurai"),
        ("Food creator, Instagram handle: @priya.eats", "Food creator,  "),
        ("IG @priya_eats for reels", "  for reels"),
        ("yt: @priyacooks weekly", "  weekly"),
        ("youtube channel @priyacooks weekly", "  weekly"),
        ("You Tube - @priyacooks weekly", "  weekly"),
        ("see instagram.com/priya_eats for reels", "see   for reels"),
        ("see https://www.instagram.com/priya_eats/ now", "see   now"),
        ("see instagr.am/priya now", "see   now"),
        ("see youtube.com/@priya now", "see   now"),
        ("see m.youtube.com/@priya now", "see   now"),
        ("see youtu.be/abc123 now", "see   now"),
    ],
)
def test_a_social_handle_is_cut_from_the_index_but_never_flagged(text, left):
    """Showing a brand your work is normal; naming yourself in a shared index
    is not (D-228)."""
    assert contact(text) == []
    assert without_contact_details(text) == left


@pytest.mark.parametrize(
    "text",
    [
        "Food creator. Instagram: 12k, YouTube: 3.4k subscribers.",
        "Reels on insta and shorts on YouTube.",
        "Igloo-themed cafe shoot @ 5 pm.",
    ],
)
def test_naming_a_platform_without_a_handle_is_left_as_written(text):
    assert without_contact_details(text) == text


@pytest.mark.parametrize(
    "spoken",
    [
        "nine eight seven six five four three two one zero",
        "NINE EIGHT SEVEN SIX FIVE FOUR THREE TWO ONE ZERO",
        "nine, eight, seven, six, five, four, three, two, one, oh",
        "double nine eight seven six five four three two one",
        "triple nine eight seven six five four three two",
        "nine one nine eight seven six five four three two one zero",
        "zero nine eight seven six five four three two one zero",
        "ஒன்பது எட்டு ஏழு ஆறு ஐந்து நான்கு மூன்று இரண்டு ஒன்று பூஜ்ஜியம்",
        "onbadhu ettu ezhu aaru anju naalu moonu rendu onnu poojiyam",
    ],
)
def test_a_mobile_spelled_out_is_flagged_and_cut(spoken):
    text = f"Call {spoken} after six"

    assert contact(text) == ["phone_number"]
    assert without_contact_details(text) == "Call   after six"


@pytest.mark.parametrize(
    "text",
    [
        "One reel, two stories and three posts.",
        "one two three four five six seven eight nine zero",
        "nine eight seven six five",
        "nine eight seven six five four three two one zero one",
        "Oh my god, nine reels in one week.",
        "six seven eight nine one two three four five six seven eight",
        "nine eight seven six five four three two one zeroes",
        "canine eight seven six five four three two one zero",
    ],
)
def test_digit_words_that_do_not_read_as_a_mobile_are_not_flagged(text):
    assert contact(text) == []
    assert without_contact_details(text) == text


@pytest.mark.parametrize(
    ("word", "digit"),
    [
        ("zero", "0"),
        ("oh", "0"),
        ("poojiyam", "0"),
        ("பூஜ்ஜியம்", "0"),
        ("பூஜ்யம்", "0"),
        ("சுழியம்", "0"),
        ("ஜீரோ", "0"),
        ("one", "1"),
        ("onnu", "1"),
        ("ஒன்று", "1"),
        ("ஒண்ணு", "1"),
        ("ஒன்னு", "1"),
        ("two", "2"),
        ("rendu", "2"),
        ("இரண்டு", "2"),
        ("ரெண்டு", "2"),
        ("three", "3"),
        ("moonu", "3"),
        ("மூன்று", "3"),
        ("மூணு", "3"),
        ("four", "4"),
        ("naalu", "4"),
        ("நான்கு", "4"),
        ("நாலு", "4"),
        ("five", "5"),
        ("anju", "5"),
        ("ஐந்து", "5"),
        ("அஞ்சு", "5"),
        ("six", "6"),
        ("aaru", "6"),
        ("ஆறு", "6"),
        ("seven", "7"),
        ("ezhu", "7"),
        ("ஏழு", "7"),
        ("eight", "8"),
        ("ettu", "8"),
        ("எட்டு", "8"),
        ("nine", "9"),
        ("onbadhu", "9"),
        ("ombadhu", "9"),
        ("ஒன்பது", "9"),
        ("ஒம்பது", "9"),
    ],
)
def test_each_digit_word_reads_as_its_digit(word, digit):
    """Every word in the table, read back to the digit it means; and a run
    of them that makes a mobile is flagged."""
    run = f"nine {word} {word} {word} {word} {word} {word} {word} {word} {word}"

    assert _spoken_digits(f"double {word} triple {word} {word}") == digit * 6
    assert contact(f"call {run} now") == ["phone_number"]


def test_touching_and_overlapping_cuts_leave_one_space():
    def spans(_text):
        return iter([(0, 2), (2, 4), (3, 5)])

    assert _cut(spans, "abcdefg") == " fg"


def test_a_fee_request_typed_on_a_full_width_keyboard_is_flagged():
    """The money patterns read the folded copy too."""
    assert money(
        "Pay \uff52\uff45\uff47\uff49\uff53\uff54\uff52\uff41\uff54\uff49\uff4f\uff4e fee \u20b9500"
    )


# --- the review of 12 December 2026 ----------------------------------------


@pytest.mark.parametrize(
    ("text", "left"),
    [
        ("pay 98765 43210@ybl", "pay  "),
        ("mail 98765 43210@gmail.com", "mail  "),
        ("call +91 98765 43210@ybl", "call  "),
        ("A/c 1234 5678 9012@ybl", "A/c  "),
    ],
)
def test_a_number_touching_an_address_is_cut_whole(text, left):
    """Finding 4: cut one pattern after another, the email or UPI cut took
    the half touching the @ and left "98765" in the index."""
    assert without_contact_details(text) == left


@pytest.mark.parametrize("invisible", ["\u200b", "\u200d", "\u2060", "\ufeff", "\u00ad"])
@pytest.mark.parametrize(
    ("template", "flag"),
    [
        ("call 98765{}43210", "phone_number"),
        ("priya@{}gmail.com", "email"),
        ("priya{}@okaxis", "upi_id"),
    ],
)
def test_an_invisible_character_hides_no_detail(invisible, template, flag):
    """Finding 3: a zero-width space, joiner, word joiner, byte-order mark or
    soft hyphen typed inside a detail stopped every pattern."""
    text = template.format(invisible)

    assert flag in contact(text)
    assert not any(c.isdigit() or c == "@" for c in without_contact_details(text))


@pytest.mark.parametrize("zero", [0x0D66, 0x0C66, 0x0CE6, 0x09E6, 0x0AE6, 0x0660])
def test_a_number_in_any_script_s_digits_is_flagged_and_cut(zero):
    """Finding 2: Malayalam, Telugu, Kannada, Bengali, Gujarati and
    Arabic-Indic digits were caught before D-228 and missed by it."""
    number = "".join(chr(zero + int(d)) for d in "9876543210")

    assert contact(f"call {number}") == ["phone_number"]
    assert without_contact_details(f"call {number}") == "call  "


@pytest.mark.parametrize("unit", ["a.", "9-", "a+", "a@", "1.", "@a", "x "])
def test_a_crafted_description_is_read_in_linear_time(unit):
    """Finding 1: "a.a.a..." to the 4,000 characters a campaign description
    may hold took 3.6 s to flag, on every read of every campaign; now about
    12 ms. The ceiling leaves room for a slow CI machine and still fails
    the quadratic version by ten times."""
    text = unit * (4_000 // len(unit))
    started = time.perf_counter()
    contact(text)
    without_contact_details(text)

    assert time.perf_counter() - started < 0.35


def test_a_comma_never_joins_a_landline():
    """Finding 6 (a): a list ("rooms 0452, 2345678") is not a landline."""
    assert contact("Room numbers 0452, 2345678") == []


def test_a_comma_after_the_country_code_still_makes_a_landline():
    """As in a mobile, "+91, 44 2345 6789" is a phone number."""
    assert contact("Office +91, 44 2345 6789") == ["phone_number"]
    assert without_contact_details("Office +91, 44 2345 6789") == "Office  "


def test_a_crafted_run_with_no_at_sign_is_read_in_linear_time():
    """The UPI pattern alone, read from inside every run, was quadratic too:
    20,000 characters of "a-" took seconds; now well under one."""
    text = "a-" * 10_000
    started = time.perf_counter()
    contact(text)

    assert time.perf_counter() - started < 1.0


@pytest.mark.parametrize(
    "text",
    [
        # The word and the number more than 25 characters apart.
        "My bank was closed for repairs, so I lost 123456789012",
        # On the next line: the word belongs to another sentence.
        "Bank holiday on Monday\n123456789012 orders shipped",
    ],
)
def test_a_long_number_far_from_the_word_bank_is_not_an_account(text):
    """Finding 6 (b)."""
    assert "bank_details" not in contact(text)


@pytest.mark.parametrize(
    ("text", "left"),
    [
        ("instapage @nykaa_beauty", " "),
        ("telegram @priyaeats for rates", "  for rates"),
        ("TG: @priyaeats", " "),
        ("Insta @10k followers, YT @2.5k subs", "Insta @10k followers, YT @2.5k subs"),
    ],
)
def test_handles_are_cut_and_follower_counts_kept(text, left):
    """Findings 5 and 7: a Telegram handle is a way to message someone, and
    "@10k followers" is a count for matching, not a handle."""
    assert without_contact_details(text) == left


@pytest.mark.parametrize(
    ("text", "left"),
    [
        (
            "mail a@gmail.com then pay ravi@okaxis today please",
            "mail   then pay   today please",
        ),
        ("pay ravi@okaxis or mail a@gmail.com", "pay   or mail  "),
        ("priya@gmail.com ravi@okaxis", "   "),
    ],
)
def test_an_email_and_a_upi_id_in_one_text_are_each_cut_exactly(text, left):
    """The UPI search reads a copy with each email blanked to exactly its own
    length, so its places are places in the text: blanked shorter or longer,
    the cut took the words between ("then pay") or failed (the nightly
    mutation run of 12 December 2026)."""
    assert without_contact_details(text) == left


def test_payment_details_are_flagged_only_when_a_caller_asks():
    text = "UPI meena@ybl, a/c 12345678901"

    assert flags_in(text, money=True, contact=False) == []
    assert field_flags({"note": text}, money=True, contact=False) == []
    assert field_flags({"note": text}, money=True, contact=False, payment=True) != []
