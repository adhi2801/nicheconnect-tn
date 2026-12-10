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
