"""Contact details are flagged however they are written (item 60, D-090).

The examples in test_text_flags.py are the shapes people were seen to use.
These try every common way of writing an Indian mobile number inside any
ordinary sentence, because someone moving a deal off the record will space
the digits however the last warning taught them to.
"""

from hypothesis import assume, given
from hypothesis import strategies as st

from app.core.text_flags import flags_in, without_contact_details

words = st.text(
    alphabet=st.characters(categories=["Lu", "Ll"], max_codepoint=0x24F) | st.just(" "),
    max_size=30,
)
gaps = st.sampled_from(["", "", "", " ", "-", "."])


@st.composite
def written_mobiles(draw) -> str:
    """A real mobile number, with a prefix and a separator in any gap."""
    digits = draw(st.from_regex(r"\A[6-9][0-9]{9}\Z"))
    prefix = draw(st.sampled_from(["", "+91 ", "+91-", "+91", "91 ", "0"]))
    return prefix + "".join(
        digit + (draw(gaps) if i < 9 else "") for i, digit in enumerate(digits)
    )


def contact(text: str) -> list[str]:
    return flags_in(text, money=False, contact=True)


@given(before=words, number=written_mobiles(), after=words)
def test_a_mobile_written_any_common_way_is_flagged(before, number, after):
    assert "phone_number" in contact(f"{before} {number} {after}")


@given(
    local=st.from_regex(r"\A[a-z][a-z0-9._]{0,15}[a-z0-9]\Z"),
    domain=st.from_regex(r"\A[a-z][a-z0-9-]{1,15}[a-z0-9]\Z"),
    tld=st.sampled_from(["com", "in", "co.in", "org"]),
    before=words,
)
def test_an_email_inside_any_sentence_is_flagged(local, domain, tld, before):
    assert "email" in contact(f"{before} {local}@{domain}.{tld} thanks")


@given(words)
def test_words_alone_never_raise_a_contact_flag(text):
    assert not {"phone_number", "email", "upi_id"} & set(contact(text))


# --- cutting contact details out of embedded text (D-221) -------------------


@given(before=words, number=written_mobiles(), after=words)
def test_a_mobile_written_any_common_way_is_cut(before, number, after):
    cut = without_contact_details(f"{before} {number} {after}")

    assert contact(cut) == []
    assert "".join(filter(str.isdigit, number))[-10:] not in "".join(
        filter(str.isdigit, cut)
    )
    assert before.strip() in cut
    assert after.strip() in cut


@given(
    local=st.from_regex(r"\A[a-z][a-z0-9._]{0,15}[a-z0-9]\Z"),
    domain=st.from_regex(r"\A[a-z][a-z0-9-]{1,15}[a-z0-9]\Z"),
    tld=st.sampled_from(["com", "in", "co.in", "org"]),
    before=words,
)
def test_an_email_inside_any_sentence_is_cut(local, domain, tld, before):
    cut = without_contact_details(f"{before} {local}@{domain}.{tld} thanks")

    assert f"{local}@" not in cut
    assert contact(cut) == []


@given(st.text(max_size=80))
def test_nothing_flagged_as_contact_survives_any_text(text):
    """Whatever the flags would catch, the cut leaves none of: same patterns."""
    assert contact(without_contact_details(text)) == []


@given(st.text(max_size=80))
def test_a_second_cut_changes_nothing(text):
    """The cut runs to a fixed point, so nothing one cut joins is left."""
    once = without_contact_details(text)
    assert without_contact_details(once) == once


# Everything a contact detail is made of, digits, @, dots and dashes among
# it, so "clean text is unchanged" is tested where it could fail.
rich = st.text(
    alphabet=st.sampled_from("abcxyzABC 0123456789@.-_:/+,"),
    max_size=40,
)


@given(rich)
def test_text_with_no_contact_detail_passes_through_unchanged(text):
    """Text with no contact detail keeps its exact form, so its stored hash
    still matches and nothing is embedded again for no reason."""
    assume(contact(text) == [])
    assert without_contact_details(text) == text


# --- wider shapes (D-228) ---------------------------------------------------

# The same ten digits as drawn on other keyboards: full-width, Tamil and
# Devanagari. A number is typed on one keyboard, so one script per number.
SCRIPTS = {
    "ascii": "0123456789",
    "full_width": "".join(chr(0xFF10 + d) for d in range(10)),
    "tamil": "".join(chr(0x0BE6 + d) for d in range(10)),
    "devanagari": "".join(chr(0x0966 + d) for d in range(10)),
    # Tamil Nadu's neighbours and beyond: every script's digits count
    # (review of 12 December 2026, finding 2).
    "malayalam": "".join(chr(0x0D66 + d) for d in range(10)),
    "telugu": "".join(chr(0x0C66 + d) for d in range(10)),
    "kannada": "".join(chr(0x0CE6 + d) for d in range(10)),
    "bengali": "".join(chr(0x09E6 + d) for d in range(10)),
    "gujarati": "".join(chr(0x0AE6 + d) for d in range(10)),
    "arabic_indic": "".join(chr(0x0660 + d) for d in range(10)),
}
tight = st.sampled_from(["", "", "", " ", "-", "."])
padding = st.sampled_from(
    [
        "",
        " ",
        "  ",
        " - ",
        "-",
        "\u2013",
        " \u2014 ",
        ", ",
        ",",
        ".",
        "\u00a0",
        ") (",
        ")",
        # Invisible format characters (review of 12 December 2026, finding 3).
        "\u200b",
        "\u200d",
        "\u2060",
        "\ufeff",
        "\u00ad",
    ]
)


def ascii_digits(text: str) -> str:
    """Every digit in `text`, in any of the scripts above, as ASCII."""
    return "".join(
        str(SCRIPTS[script].index(ch))
        for ch in text
        for script in SCRIPTS
        if ch in SCRIPTS[script]
    )


@st.composite
def widely_written_mobiles(draw) -> tuple[str, str]:
    """A mobile with any padding between its halves, any prefix, in any
    script; and its ten digits in ASCII."""
    digits = draw(st.from_regex(r"\A[6-9][0-9]{9}\Z"))
    script = SCRIPTS[draw(st.sampled_from(sorted(SCRIPTS)))]
    drawn = [script[int(d)] for d in digits]

    def half(part: list[str]) -> str:
        return "".join(d + (draw(tight) if i < 4 else "") for i, d in enumerate(part))

    prefix = draw(st.sampled_from(["", "+91 ", "+91 (", "(+91) ", "0091 ", "91", "0"]))
    return prefix + half(drawn[:5]) + draw(padding) + half(drawn[5:]), digits


@given(before=words, mobile=widely_written_mobiles(), after=words)
def test_a_mobile_written_any_wider_way_is_flagged_and_cut(before, mobile, after):
    number, digits = mobile
    text = f"{before} {number} {after}"
    cut = without_contact_details(text)

    assert "phone_number" in contact(text)
    assert contact(cut) == []
    assert digits not in ascii_digits(cut)
    assert before.strip() in cut
    assert after.strip() in cut


@st.composite
def written_landlines(draw) -> tuple[str, str]:
    """An Indian landline, its trunk code two to four digits, code and
    number ten together; and those ten digits."""
    code_length = draw(st.sampled_from([2, 3, 4]))
    code = draw(st.from_regex(rf"\A[1-8][0-9]{{{code_length - 1}}}\Z"))
    number = draw(st.from_regex(rf"\A[2-9][0-9]{{{9 - code_length}}}\Z"))
    gap = draw(st.sampled_from(["", " ", "-", " - ", ") "]))
    prefix = draw(st.sampled_from(["0", "(0", "+91 ", "0091-"]))
    if gap == ") " and not prefix.startswith("("):
        gap = " "
    middle = draw(st.integers(0, len(number) - 1))
    spaced = number[:middle] + draw(st.sampled_from(["", " ", "-"])) + number[middle:]
    if middle == 0:
        spaced = number
    return prefix + code + gap + spaced, code + number


@given(before=words, landline=written_landlines(), after=words)
def test_a_landline_written_any_common_way_is_flagged_and_cut(before, landline, after):
    number, digits = landline
    text = f"{before} {number} {after}"
    cut = without_contact_details(text)

    assert "phone_number" in contact(text)
    assert contact(cut) == []
    assert digits not in ascii_digits(cut)
    assert before.strip() in cut
    assert after.strip() in cut


bank_codes = st.from_regex(r"\A[A-Z]{4}0[A-Z0-9]{6}\Z") | st.from_regex(
    r"\A[A-Z]{5}[0-9]{4}[A-Z]\Z"
)


@given(before=words, code=bank_codes, after=words)
def test_an_ifsc_or_a_pan_inside_any_sentence_is_flagged_and_cut(before, code, after):
    text = f"{before} {code} {after}"
    cut = without_contact_details(text)

    assert "bank_details" in contact(text)
    assert code not in cut
    assert contact(cut) == []
    assert before.strip() in cut
    assert after.strip() in cut


# Everything the wider shapes are made of: digits in four scripts, a
# full-width @ and dot, brackets, dashes, a no-break space, a Tamil letter
# and sign. Not the letters of any handle word ("ig", "yt", "insta"), which
# are cut though never flagged.
richer = st.text(
    alphabet=st.sampled_from(
        "abcxyzABC 0123456789@.-_:/+,()[]\u2013\u00a0\uff10\uff19\uff20\uff0e\u0be6\u0bef\u0966\u096fகு"
        "\u0d66\u0c6f\u200b\u00ad"
    ),
    max_size=40,
)


@given(richer)
def test_clean_text_in_any_script_passes_through_byte_for_byte(text):
    """The cut is found in the folded copy but made in the text as written,
    so text with nothing flagged keeps every character it had."""
    assume(contact(text) == [])
    assert without_contact_details(text) == text


@given(richer)
def test_a_second_cut_of_richer_text_changes_nothing(text):
    once = without_contact_details(text)
    assert without_contact_details(once) == once
    assert contact(once) == []


@given(
    before=words,
    mobile=widely_written_mobiles(),
    at=st.sampled_from(["@ybl", "@okaxis", "@gmail.com"]),
    after=words,
)
def test_every_digit_of_a_number_touching_an_address_is_cut(before, mobile, at, after):
    """Nothing flagged is left half in the index: a cut that takes only the
    half of a number touching an @ leaves digits no longer flagged, which
    "nothing flagged survives" cannot see (review of 12 December 2026,
    finding 4)."""
    written, _ = mobile
    cut = without_contact_details(f"{before} {written}{at} {after}")

    assert ascii_digits(cut) == ""
