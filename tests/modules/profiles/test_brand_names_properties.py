"""What holds for every name a scammer could try (item 75, D-118).

Each property is a disguise: if a protected name is matched, the same name
dressed up any of these ways must still be matched.
"""

from hypothesis import given
from hypothesis import strategies as st

from app.modules.profiles.brand_names import (
    FILLER_WORDS,
    MIN_LETTERS_FOR_A_SLIP,
    NamesHere,
    ProtectedName,
    curated,
    flag_for,
    one_slip_apart,
    protected_here,
    resembles,
    spelled_by,
)
from tests.slip_distance import slip_distance

PROTECTED = st.sampled_from(curated())
FILLERS = st.lists(st.sampled_from(sorted(FILLER_WORDS)), max_size=3)
INVISIBLE = st.sampled_from(
    [chr(0x200B), chr(0x200C), chr(0x200D), chr(0xFE0F), chr(0x2060)]
)
# Latin letters and a Cyrillic or Greek letter that looks the same.
LOOK_ALIKES = {
    "a": chr(0x0430),
    "e": chr(0x0435),
    "o": chr(0x043E),
    "p": chr(0x0440),
    "c": chr(0x0441),
    "y": chr(0x0443),
    "x": chr(0x0445),
    "i": chr(0x0456),
}


@given(PROTECTED)
def test_every_protected_name_resembles_itself(entry):
    assert resembles(entry.name, entry)


@given(PROTECTED, FILLERS, FILLERS)
def test_filler_words_around_a_name_never_hide_it(entry, before, after):
    assert resembles(" ".join([*before, entry.name, *after]), entry)


@given(PROTECTED, FILLERS, FILLERS)
def test_filler_words_glued_to_a_name_never_hide_it(entry, before, after):
    glued = "".join([*before, entry.name.replace(" ", ""), *after])

    assert resembles(glued, entry)


@given(PROTECTED, st.sampled_from([" ", ".", "_", "-", " . "]), FILLERS)
def test_spelling_a_name_out_never_hides_it(entry, between, after):
    spelled = between.join(entry.name.replace(" ", ""))

    assert resembles(" ".join([spelled, *after]), entry)


@given(PROTECTED, st.sampled_from(["upper", "lower", "title", "swapcase"]))
def test_case_never_hides_a_name(entry, case):
    assert resembles(getattr(entry.name, case)(), entry)


@given(PROTECTED, INVISIBLE, st.integers(min_value=0, max_value=20))
def test_an_invisible_character_never_hides_a_name(entry, invisible, at):
    position = at % (len(entry.name) + 1)
    assert resembles(entry.name[:position] + invisible + entry.name[position:], entry)


@given(PROTECTED, st.data())
def test_a_look_alike_letter_never_hides_a_name(entry, data):
    swappable = [i for i, c in enumerate(entry.name) if c.lower() in LOOK_ALIKES]
    if not swappable:
        return
    position = data.draw(st.sampled_from(swappable))
    disguised = (
        entry.name[:position]
        + LOOK_ALIKES[entry.name[position].lower()]
        + entry.name[position + 1 :]
    )
    assert resembles(disguised, entry)


NAMES = st.lists(
    st.sampled_from(
        [
            "chennai",
            "bakes",
            "silks",
            "silk",
            "madurai",
            "house",
            "kanchi",
            "official",
            "amma",
            "sweets",
            "co",
        ]
    ),
    min_size=1,
    max_size=3,
).map(" ".join)
DOMAINS = st.one_of(
    NAMES.map(lambda name: name.replace(" ", "") + ".in"),
    NAMES.map(lambda name: name.replace(" ", "-") + ".com"),
    st.just("x123.in"),
)


@given(NAMES, st.none() | DOMAINS, NAMES, DOMAINS)
def test_no_brand_here_ever_stops_another_publishing(victim, own, attacker, domain):
    """D-248: whatever a brand verifies and calls itself."""
    entry = protected_here(attacker, domain)

    flag = flag_for(victim, own, [] if entry is None else [entry])

    assert flag is None or not flag.holds


@given(NAMES, DOMAINS, NAMES, DOMAINS)
def test_a_name_its_domain_spells_is_never_flagged_for_one_here(
    name, own, attacker, domain
):
    entry = protected_here(attacker, domain)

    if spelled_by(name, own):
        assert flag_for(name, own, [] if entry is None else [entry]) is None


SHORT = st.text(alphabet="abk", min_size=1, max_size=8)


def _altered(name: str, data: st.DataObject) -> str:
    at = data.draw(st.integers(min_value=0, max_value=len(name)))
    put_in = data.draw(st.text(alphabet="abk", max_size=2))
    left_out = data.draw(st.integers(min_value=0, max_value=2))
    return name[:at] + put_in + name[at + left_out :]


@given(SHORT, st.data())
def test_two_names_match_exactly_when_one_slip_apart(protected, data):
    """The quick look at their lengths never changes the answer."""
    # Mostly the same name with a letter or two put in or left out: two names
    # drawn apart are almost never one slip apart.
    name = _altered(protected, data)
    close = len(protected) >= MIN_LETTERS_FOR_A_SLIP and (
        slip_distance(name, protected) <= 1
    )

    found = resembles(name, ProtectedName(protected, "example.in", "exact"))

    assert found is (bool(name) and (name == protected or close))


@given(SHORT, st.data())
def test_looking_names_up_finds_every_one_that_matches(protected, data):
    """The quick way to find a name like this one never misses it."""
    entry = ProtectedName(protected, "example.in", "exact")
    name = _altered(protected, data)

    if resembles(name, entry):
        assert entry in NamesHere([entry]).near(name)


@given(st.text(alphabet="ab", max_size=7), st.data())
def test_one_slip_apart_agrees_with_the_textbook_distance(a, data):
    b = _altered(a, data)

    assert one_slip_apart(a, b) is (slip_distance(a, b) <= 1)
