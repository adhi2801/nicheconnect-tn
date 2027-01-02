"""Whether a brand's name looks like a protected brand's (item 75, D-118). Pure rules."""

import time

import pytest

from app.modules.profiles import brand_names
from app.modules.profiles.brand_names import (
    ACCOUNT_CLAIMS,
    FILLER_WORDS,
    NamesHere,
    ProtectedName,
    covers,
    curated,
    flag_for,
    one_slip_apart,
    protected_here,
    resembles,
    spelled_by,
    words,
)
from tests.slip_distance import slip_distance

CYRILLIC_U = chr(0x0443)
NYKAA = ProtectedName("Nykaa", "nykaa.com")
PLUM = ProtectedName("Plum", "plumgoodness.com", "exact")
SUGAR = ProtectedName("SUGAR Cosmetics", "sugarcosmetics.com")


@pytest.mark.parametrize(
    "name",
    [
        "Nykaa",
        "NYKAA",
        "Nykaa Collabs",
        "Nykaa Official India",
        "Nykaa Beauty Partners",
        "N" + CYRILLIC_U + "kaa Official",
        "Nykka",
        "Nyka",
        "Nykaa Pvt. Ltd.",
        "The Nykaa Team",
    ],
)
def test_names_that_borrow_nykaa_resemble_it(name):
    assert resembles(name, NYKAA)


WELL_KNOWN = {entry.name: entry for entry in curated()}


@pytest.mark.parametrize(
    ("name", "like"),
    [
        ("NykaaOfficial", "Nykaa"),
        ("OfficialNykaa", "Nykaa"),
        ("nykaaofficialindia", "Nykaa"),
        ("TheNykaaTeam Chennai", "Nykaa"),
        ("NykaaFashion", "Nykaa"),
        ("Nykaa4Creators", "Nykaa"),
        ("Team MyNykaa", "Nykaa"),
        ("MyNykaaDeals", "Nykaa"),
        ("A N y k a a B", "Nykaa"),
        ("N.y.k.a.a Beauty", "Nykaa"),
        ("N Y K A A", "Nykaa"),
        # "m" reads as two letters, and is still one standing alone.
        ("M y n t r a Deals", "Myntra"),
        ("N" + CYRILLIC_U + "kaaOfficial", "Nykaa"),
        ("SugarCosmeticsOfficial", "SUGAR Cosmetics"),
        ("Sugar CosmeticsDeals", "SUGAR Cosmetics"),
        ("TanishqOfficial", "Tanishq"),
        ("LakmeIndia", "Lakme"),
        ("TeamPothys", "Pothys"),
        ("PlumOfficial", "Plum"),
        ("TeamPlum", "Plum"),
        ("AmazonOfficial", "Amazon"),
    ],
)
def test_leaving_the_space_out_hides_no_well_known_name(name, like):
    """D-273: "Nykaa Official" was held and "NykaaOfficial" was not."""
    found = flag_for(name, None, curated())

    assert found is not None
    assert (found.resembles, found.holds) == (WELL_KNOWN[like], True)


@pytest.mark.parametrize(
    "name",
    [
        "Tanishqraj Textiles",
        "Lakmeshwari Stores",
        "Pothysamy",
        "Sripothys",
        "Amazonite Jewels",
        "Amazonia Spa",
        "Plumeria Salon",
        "Plumber Kovai",
        "PlumCakes",
        "Boathouse Cafe",
        "Sugarcane Juice",
        "Sugar Candy Shop",
        "Pothigai Silks",
        "Swathi Silks",
        "Zomaland",
        "Meeshal Textiles",
        "A R Silks",
        "K.P.N. Travels",
        "Indiamart",
        "Myna Crafts",
        "Lenskraft Studio",
    ],
)
def test_honest_names_that_share_letters_are_not_held(name):
    assert flag_for(name, None, curated()) is None


def test_a_name_glued_to_one_here_is_still_not_warned_about():
    """D-248 chose whole names only for brands here, and this leaves that alone."""
    here = ProtectedName("Chennai Bakes", "chennaibakes.in", "exact", holds=False)

    assert not resembles("ChennaiBakesOfficial", here)


@pytest.mark.parametrize("word", ["official", "co", "collab", "team", "the", "m"])
def test_a_long_name_made_to_be_slow_is_read_quickly(word):
    started = time.perf_counter()

    flag_for((word * 150)[:150], None, curated())

    assert time.perf_counter() - started < 0.5


@pytest.mark.parametrize(
    "name",
    ["Amma Sweets", "Nayak Textiles", "Chennai Bakes", "Kalyan Silks", "Nylon Works"],
)
def test_ordinary_names_do_not(name):
    assert not resembles(name, NYKAA)


def test_a_name_with_every_letter_it_can_swapped_still_resembles():
    """Three Cyrillic letters are three slips apart; only the skeleton sees them as one."""
    cyrillic_a = chr(0x0430)
    disguised = "N" + CYRILLIC_U + "k" + cyrillic_a + cyrillic_a

    assert slip_distance(disguised.casefold(), "nykaa") == 3
    assert resembles(disguised, NYKAA)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Plum", True),
        ("PLUM", True),
        ("Plum Official", True),
        # Found by the property test: "team" reads "tearn" once "m" is made
        # its look-alike "rn", and was then not dropped as filler.
        ("Plum Team", True),
        ("Plum Cakes Chennai", False),
        ("Plumbing Works", False),
        ("Plus", False),
    ],
)
def test_an_everyday_word_is_matched_only_whole(name, expected):
    assert resembles(name, PLUM) is expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("SUGAR Cosmetics Team", True),
        ("Sugar Cosmetic", True),
        ("Sugar Candy Shop", False),
        ("Cosmetics Sugar", False),
    ],
)
def test_a_two_word_name_matches_in_order(name, expected):
    assert resembles(name, SUGAR) is expected


def test_filler_words_alone_are_not_a_name():
    assert words("Official India Store") == ()
    assert not resembles("Official India Store", NYKAA)


@pytest.mark.parametrize(
    ("a", "b", "distance"),
    [
        ("nykaa", "nykaa", 0),
        ("nykka", "nykaa", 1),
        ("nyka", "nykaa", 1),
        ("nkyaa", "nykaa", 1),
        ("zomatto", "zomato", 1),
        ("nylon", "nykaa", 3),
        ("", "abc", 3),
    ],
)
def test_slip_distance(a, b, distance):
    assert slip_distance(a, b) == distance


@pytest.mark.parametrize(
    ("verified", "expected"),
    [
        ("nykaa.com", True),
        ("NYKAA.COM", True),
        ("beauty.nykaa.com", True),
        ("nykaa.com.evil.in", False),
        ("notnykaa.com", False),
        (None, False),
    ],
)
def test_only_the_domain_or_its_subdomains_cover_it(verified, expected):
    assert covers(verified, "nykaa.com") is expected


def test_the_real_brand_is_never_flagged_once_its_domain_is_verified():
    assert flag_for("Nykaa", "nykaa.com", [NYKAA]) is None
    assert flag_for("Nykaa Collabs", "nykaa.com", [NYKAA]) is None


def test_an_impersonator_with_its_own_domain_is_still_flagged():
    flag = flag_for("Nykaa Collabs", "nykaa-collabs.in", [NYKAA])

    assert flag is not None and flag.resembles == NYKAA


def test_a_mixed_alphabet_name_is_flagged_without_a_protected_match():
    flag = flag_for("Amm" + chr(0x0430) + " Sweets", None, [NYKAA])

    assert flag is not None
    assert flag.resembles is None and flag.mixed_script


def test_a_plain_name_has_nothing_to_say():
    assert flag_for("Amma Sweets", None, curated()) is None


def test_the_curated_list_is_read_and_each_entry_is_sound():
    """A guard on the data file: names, domains, and a known kind of match."""
    entries = curated()

    assert len(entries) >= 15
    for entry in entries:
        assert words(entry.name), entry
        assert entry.match in ("word", "exact"), entry
        assert entry.domain == entry.domain.lower() and "." in entry.domain, entry
        # A curated brand never resembles a different curated brand.
        assert [other for other in entries if resembles(entry.name, other)] == [entry]


@pytest.mark.parametrize("name", ["Boot", "Bolt", "Coat"])
def test_a_short_name_allows_no_slip(name):
    """One slip from a four-letter name lands on ordinary words."""
    assert not resembles(name, ProtectedName("boAt", "boat-lifestyle.com", "exact"))


# --- a name protected by a verified domain here (D-248) ---------------------------


@pytest.mark.parametrize(
    ("name", "domain", "expected"),
    [
        ("Chennai Bakes", "chennaibakes.in", True),
        ("Chennai Bakes Pvt Ltd", "chennaibakes.co.in", True),
        ("CHENNAI BAKES", "chennai-bakes.com", True),
        ("Ravi's Sweets", "ravissweets.in", True),
        ("Mom's Magic", "momsmagic.in", True),
        ("Silks", "x123.in", False),
        ("Chennai Bakes", "chennaibakesofficial.in", False),
        ("Chennai Bakes", "bakes.in", False),
        ("The Souled Store", "thesouledstore.com", True),
        # Nothing in it is a name: every shop could spell it.
        ("The Company", "thecompany.in", False),
        ("Fab India", "fabindia.com", True),
        ("Bombay Shaving Company", "bombay-shaving-company.com", True),
        ("Chennai Bakes Official", "chennaibakesofficial.in", False),
        ("Chennai Bakes Brand", "chennaibakesbrand.in", False),
        ("The Chennai Bakes Brands", "thechennaibakesbrands.in", False),
        # "m" reads "rn" once look-alikes are made one: "team" must still be found.
        ("Chennai Bakes Team", "chennaibakesteam.in", False),
        ("Chennai Bakes", "chennaibakes.duckdns.org", False),
        ("Chennai Bakes", None, False),
        ("Official India", "officialindia.in", False),
    ],
)
def test_a_domain_spells_a_name_or_does_not(name, domain, expected):
    assert spelled_by(name, domain) is expected


@pytest.mark.parametrize(
    "victim", ["Kanchi Silks", "Madurai Silk House", "Silks of Salem", "Silks"]
)
def test_renaming_to_a_common_word_protects_nothing(victim):
    """The attack: verify any cheap domain, then take a trade's word as a name."""
    assert protected_here("Silks", "x123.in") is None
    # Even with the domain that spells it, no longer name is touched.
    bought = protected_here("Silks", "silks.in")
    assert bought is not None
    assert (flag_for(victim, None, [bought]) is not None) is (victim == "Silks")


def test_a_name_here_is_warned_about_and_never_held():
    here = protected_here("Chennai Bakes", "chennaibakes.in")
    assert here is not None

    flag = flag_for("Chennai Bakes Official", None, [here])

    assert flag is not None and flag.resembles == here
    assert not flag.holds


def test_a_curated_name_or_a_mixed_alphabet_still_holds():
    borrowed = flag_for("Nykaa Collabs", None, [NYKAA])
    mixed = flag_for("Amm" + chr(0x0430) + " Sweets", None, [])

    assert borrowed is not None and borrowed.holds
    assert mixed is not None and mixed.holds


def test_a_name_its_own_domain_spells_is_not_a_copy_of_one_here():
    """Two shops of one name, each with a domain that spells it."""
    rival = protected_here("Chennai Bakes", "chennaibakes.com")
    assert rival is not None

    assert flag_for("Chennai Bakes", "chennaibakes.in", [rival]) is None
    # Another domain of its own proves nothing about the name.
    assert flag_for("Chennai Bakes", "x123.in", [rival]) is not None


def test_a_domain_that_spells_a_curated_name_does_not_excuse_it():
    flag = flag_for("Nykaa", "nykaa.shop", [NYKAA])

    assert flag is not None and flag.holds


def test_a_curated_brands_own_domain_proves_it_when_it_does_not_spell_it():
    """Lakme's is lakmeindia.com: an impostor's lakme.shop must not turn on Lakme."""
    lakme = ProtectedName("Lakme", "lakmeindia.com")
    impostor = ProtectedName("Lakme", "lakme.shop", "exact", holds=False)

    assert flag_for("Lakme", "lakmeindia.com", [lakme, impostor]) is None


def test_a_copy_of_a_curated_brand_earns_no_protection():
    assert protected_here("Nykaa", "nykaa.shop") is None
    assert protected_here("Nyk" + chr(0x0430) + "a", "nykaa.shop") is None


def test_a_name_like_a_curated_one_and_one_here_is_held():
    """The hold is found first: a brand here must not turn it into a warning."""
    here = protected_here("Nyxaas", "nyxaas.in")
    assert here is not None and resembles("Nyxaa", here)

    flag = flag_for("Nyxaa", None, [*curated(), here])

    assert flag is not None and flag.holds


@pytest.mark.parametrize(
    ("name", "protected", "expected"),
    [
        # "m" is two letters once look-alikes are made one; as written these have four.
        ("Mind", "Mint", False),
        ("Plums", "Plum", False),
        ("Minty", "Mints", True),
    ],
)
def test_a_slip_is_allowed_by_the_letters_as_written(name, protected, expected):
    entry = ProtectedName(protected, "example.in", "exact")

    assert resembles(name, entry) is expected


def test_a_brand_with_an_everyday_word_clears_a_warning_with_its_own_domain():
    rival = protected_here("Souled", "souled.in")
    assert rival is not None

    assert flag_for("The Souled Store", None, [rival]) is not None
    assert flag_for("The Souled Store", "thesouledstore.com", [rival]) is None


def test_every_claim_is_a_filler_word():
    assert ACCOUNT_CLAIMS <= FILLER_WORDS


@pytest.mark.parametrize(
    ("swapped", "meant"),
    [("nyaka", "nykaa"), ("cosmteics", "cosmetics"), ("ynkaa", "nykaa")],
)
def test_two_neighbouring_letters_swapped_are_one_slip(swapped, meant):
    assert one_slip_apart(swapped, meant)
    assert one_slip_apart(meant, swapped)


def test_the_longest_name_a_domain_can_spell_is_still_found():
    # "m" reads "rn", so 63 letters become 126: the most a label can hold.
    name = "m" * 63
    entry = protected_here(name, f"{name}.in")
    assert entry is not None
    here = NamesHere([entry])

    assert here.near(name + "n") == (entry,)


def test_names_looked_up_are_never_kept_and_a_longer_one_has_no_forms():
    # U+FDFA reads as 18 characters: 147 of them once took 9 MB of memory a name.
    long_name = "123" + chr(0xFDFA) * 147
    here = NamesHere([])
    kept = brand_names._remembered_forms.cache_info().currsize

    assert here.near(long_name) == ()
    assert here.near("Chennai Bakes") == ()
    assert brand_names._remembered_forms.cache_info().currsize == kept
    assert brand_names._near_forms("".join(words(long_name))) == frozenset()
