"""Whether a brand's name looks like a protected brand's (item 75, D-118). Pure rules.

The pay-to-collab scam starts with a believable fake brand (trust-and-safety.md
section 2): "Nykaa Collabs", "Nykaa" with its y typed as the Cyrillic letter U+0443, "Mamaearth Official
India". Three steps, in order:

1. **Look-alike characters** become their Unicode prototypes (UTS #39's
   skeleton, `app/core/confusables.py`), after case folding, so "NYKAA",
   "nykaa" and that Cyrillic spelling read the same.
2. **Filler words** that scammers add to a borrowed name are dropped:
   "official", "india", "collabs", "team", "pvt ltd" and the like.
3. **One slip** is still the same name: words within one edit (Damerau's
   distance: a letter added, dropped, changed, or two swapped) of a protected
   name of at least 5 letters match it, so "Nykka", "Nyka" and "Zomatto" are
   caught; a shorter protected name ("Plum") must match exactly, since one
   slip from it lands on ordinary words.

A well-known name is looked for **glued** to other words too, since a space costs
a copy nothing to leave out: with filler words around it ("NykaaOfficial"), inside
a longer word ("NykaaFashion"), and spelled out ("N.y.k.a.a"). Ordinary words and
people's names that share its letters ("Amazonite", "Tanishqraj") are left alone.

A protected name matched as a **word** matches anywhere in the name
("Nykaa Beauty Partners"); one matched **exactly** ("Plum", "boAt", also
everyday words) only when the whole name is it.

Two kinds of name are protected. The **curated** list's, which nobody else may
publish under. And a brand's **here**, but only one its verified domain spells
("Chennai Bakes" and chennaibakes.in, item 74), only as a whole name, and only
with a warning to creators, never a hold (D-248): any brand can verify some
domain and rename itself, so more would let one shut out every shop whose name
shares a word with its new one.

A brand never resembles a name whose domain it has itself verified: that is
the brand. Nor one here, once its own verified domain spells its own name. And
Latin letters mixed with Cyrillic or Greek ones are
flagged on their own, protected name or not.

What this says is a fact about two names, never a verdict on a business
(legal.md section 3.12): "looks like Nykaa; this account has not verified
nykaa.com".
"""

import json
import re
import string
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache, lru_cache
from pathlib import Path
from typing import Literal

from app.core.confusables import mixes_latin_with_lookalikes, skeleton
from app.modules.profiles.brand_domains import is_registered_name

PROTECTED_LIST = Path(__file__).parent / "protected_brands.json"
FILLER_WORDS = frozenset(
    {
        "official",
        "officials",
        "india",
        "indian",
        "collab",
        "collabs",
        "collaboration",
        "collaborations",
        "partner",
        "partners",
        "team",
        "support",
        "care",
        "pvt",
        "private",
        "ltd",
        "limited",
        "llp",
        "inc",
        "co",
        "company",
        "brand",
        "brands",
        "store",
        "shop",
        "online",
        "global",
        "hq",
        "the",
    }
)
# The filler words that claim to speak for a brand. A domain that spells one, such
# as chennaibakesofficial.in, proves nothing: it is what a copy would buy.
ACCOUNT_CLAIMS = frozenset(
    {
        "official",
        "officials",
        "collab",
        "collabs",
        "collaboration",
        "collaborations",
        "partner",
        "partners",
        "team",
        "support",
        "care",
        "hq",
        "brand",
        "brands",
    }
)
# Below this, one slip lands on ordinary words ("plum" and "plus").
MIN_LETTERS_FOR_A_SLIP = 5
# Names whose words are remembered: every page compares its brands with every
# protected one, so without this the same names are worked out again each time.
REMEMBERED_NAMES = 10_000
# The forms of a protected name take far more room than its words, so fewer are
# kept, and those of a name merely looked up never are: a brand can rename
# itself without end.
REMEMBERED_FORMS = 2_000
# A protected name is spelled by a domain's label: 63 characters at most, each
# read as two at worst ("m" as "rn"), and one slip may add one.
MAX_LETTERS_LIKE_ONE_HERE = 63 * 2 + 1
_WORD = re.compile(r"[^\W_]+")

MatchKind = Literal["word", "exact"]


@dataclass(frozen=True)
class ProtectedName:
    """A name another brand may not borrow, and the domain that proves the real one."""

    name: str
    domain: str
    match: MatchKind = "word"
    # Whether a name like it stops its brand publishing, or only warns creators.
    holds: bool = True
    # Ordinary words or people's names hold it, as Amazonite and Tanishqraj do,
    # and those are not copies.
    in_ordinary_words: bool = False


@dataclass(frozen=True)
class NameFlag:
    """What a creator is told about a brand's name. Facts, never a verdict."""

    resembles: ProtectedName | None
    mixed_script: bool

    @property
    def holds(self) -> bool:
        """Whether the brand may not publish until this is settled."""
        return self.mixed_script or (self.resembles is not None and self.resembles.holds)


@cache
def curated() -> tuple[ProtectedName, ...]:
    """The hand-curated list, read once."""
    data = json.loads(PROTECTED_LIST.read_text(encoding="utf-8"))
    return tuple(
        ProtectedName(
            name=entry["name"],
            domain=entry["domain"],
            match=entry["match"],
            in_ordinary_words=entry.get("in_ordinary_words", False),
        )
        for entry in data["brands"]
    )


def _comparable(text: str) -> str:
    """Case folded, look-alike characters made one: the form every comparison uses."""
    return skeleton(text.casefold()).casefold()


@cache
def _filler_forms() -> frozenset[str]:
    """The filler words in the same form, since the skeleton changes some ("m" reads "rn")."""
    return frozenset(_comparable(word) for word in FILLER_WORDS)


@cache
def _claim_forms() -> frozenset[str]:
    return frozenset(_comparable(word) for word in ACCOUNT_CLAIMS)


@lru_cache(maxsize=REMEMBERED_NAMES)
def words(name: str) -> tuple[str, ...]:
    """The name's words, look-alike characters made one, case folded, filler dropped."""
    fillers = _filler_forms()
    return tuple(w for w in _WORD.findall(_comparable(name)) if w not in fillers)


@lru_cache(maxsize=REMEMBERED_NAMES)
def _letters(name: str) -> int:
    """How many letters a name has as written, filler dropped: the comparable form
    counts "m" as two."""
    fillers = _filler_forms()
    return sum(
        len(word)
        for word in _WORD.findall(name.casefold())
        if _comparable(word) not in fillers
    )


def one_slip_apart(a: str, b: str) -> bool:
    """Whether one letter put in, left out or changed, or two neighbours swapped,
    at most, turns `a` into `b`: what is left between their shared start and
    shared end says so."""
    if abs(len(a) - len(b)) > 1:
        return False
    start = 0
    while start < min(len(a), len(b)) and a[start] == b[start]:
        start += 1
    a, b = a[start:], b[start:]
    while a and b and a[-1] == b[-1]:
        a, b = a[:-1], b[:-1]
    return max(len(a), len(b)) <= 1 or (len(a) == 2 and a == b[::-1])


def _same(candidate: str, protected: str, *, slip_allowed: bool) -> bool:
    return candidate == protected or (
        slip_allowed and one_slip_apart(candidate, protected)
    )


@cache
def _single_letters() -> frozenset[str]:
    """One letter in the comparable form, where "m" is the two it is mistaken for."""
    return frozenset(_comparable(one) for one in string.ascii_lowercase + string.digits)


@lru_cache(maxsize=REMEMBERED_NAMES)
def _unspelled(name: str) -> tuple[str, ...]:
    """The name's words, letters standing alone in a row made one: "N.y.k.a.a"."""
    found: list[str] = []
    alone = False
    for word in words(name):
        was_alone, alone = alone, word in _single_letters()
        if alone and was_alone:
            found[-1] += word
        else:
            found.append(word)
    return tuple(found)


@cache
def _between_fillers(protected: str) -> re.Pattern[str]:
    """A protected name with nothing but filler words glued around it."""
    fillers = "|".join(sorted(_filler_forms()))
    return re.compile(f"(?:{fillers})*{re.escape(protected)}(?:{fillers})*")


def _glued(name: str, theirs: str, protected: ProtectedName) -> bool:
    """Whether a well-known name is hidden by leaving spaces out, or putting them
    between its letters. An everyday word still only counts as the whole name.
    Never asked for a brand here, whose name only warns (D-248)."""
    mine = _unspelled(name)
    if protected.match == "exact" or len(words(protected.name)) > 1:
        # A name of several words may have any of its spaces left out.
        mine = ("".join(mine),)
    if protected.match == "word" and not protected.in_ordinary_words:
        return any(theirs in word for word in mine)
    return any(_between_fillers(theirs).fullmatch(word) for word in mine)


def resembles(name: str, protected: ProtectedName) -> bool:
    """Whether `name` reads as `protected`'s name, whole or, for a word match, inside."""
    mine, theirs = words(name), words(protected.name)
    if not mine or not theirs:
        return False
    if protected.holds and _glued(name, "".join(theirs), protected):
        return True
    slip_allowed = _letters(protected.name) >= MIN_LETTERS_FOR_A_SLIP
    if _same("".join(mine), "".join(theirs), slip_allowed=slip_allowed):
        return True
    if protected.match == "exact":
        return False
    size = len(theirs)
    return any(
        _same(
            "".join(mine[start : start + size]),
            "".join(theirs),
            slip_allowed=slip_allowed,
        )
        for start in range(len(mine) - size + 1)
    )


def covers(verified_domain: str | None, protected_domain: str) -> bool:
    """Whether a verified domain is the protected one, or one of its subdomains."""
    if verified_domain is None:
        return False
    verified, wanted = verified_domain.lower(), protected_domain.lower()
    return verified == wanted or verified.endswith("." + wanted)


def spelled_by(name: str, domain: str | None) -> bool:
    """Whether a brand's registrable domain spells its name: "Chennai Bakes Pvt
    Ltd" and chennai-bakes.in, or its full name, The Souled Store and
    thesouledstore.com, unless that claims to be an account (ACCOUNT_CLAIMS). A
    name a service hands out, such as chennaibakes.duckdns.org, spells nothing:
    it can cost nothing."""
    if domain is None or not is_registered_name(domain):
        return False
    kept = "".join(words(name))
    if not kept:
        return False
    label = _comparable(domain.split(".")[0].replace("-", ""))
    if label == kept:
        return True
    every_word = _WORD.findall(_comparable(name))
    return label == "".join(every_word) and _claim_forms().isdisjoint(every_word)


@lru_cache(maxsize=REMEMBERED_NAMES)
def protected_here(name: str, domain: str) -> ProtectedName | None:
    """The protection a brand here has earned by its verified domain, if any.

    None for a name that is itself held: a copy of a curated brand must not
    have creators warned about the real one.
    """
    if not spelled_by(name, domain) or flag_for(name, domain, curated()) is not None:
        return None
    return ProtectedName(name=name, domain=domain, match="exact", holds=False)


def _near_forms(joined: str) -> frozenset[str]:
    """A joined-up name, whole and with each one letter left out. Two names at
    most one slip apart always share a form. None for one too long to be like
    any name here: its forms would grow with the square of its length."""
    if len(joined) > MAX_LETTERS_LIKE_ONE_HERE:
        return frozenset()
    return frozenset(
        {joined, *(joined[:i] + joined[i + 1 :] for i in range(len(joined)))}
    )


_remembered_forms = lru_cache(maxsize=REMEMBERED_FORMS)(_near_forms)


class NamesHere:
    """The names protected here, found by likeness instead of read one by one."""

    def __init__(self, entries: Iterable[ProtectedName]) -> None:
        self._by_form: dict[str, list[ProtectedName]] = {}
        for entry in entries:
            for form in _remembered_forms("".join(words(entry.name))):
                self._by_form.setdefault(form, []).append(entry)

    def near(self, name: str) -> tuple[ProtectedName, ...]:
        """Every one `name` could resemble, for `flag_for` to judge; the order is
        fixed, so a name like two of them always names the same one."""
        found = {
            entry
            for form in _near_forms("".join(words(name)))
            for entry in self._by_form.get(form, ())
        }
        return tuple(sorted(found, key=lambda entry: entry.domain))


def flag_for(
    name: str, verified_domain: str | None, protected: Iterable[ProtectedName]
) -> NameFlag | None:
    """What to tell a creator about this name, or None when there is nothing to say.

    `protected` is read in order, so the curated names, which hold, go first.
    A name is proven, and never flagged for one here, by a domain that spells
    it or by the curated brand's own (Lakme's is lakmeindia.com).
    """
    protected = tuple(protected)
    proven = spelled_by(name, verified_domain) or any(
        entry.holds and covers(verified_domain, entry.domain) and resembles(name, entry)
        for entry in protected
    )
    resembled = next(
        (
            entry
            for entry in protected
            if (entry.holds or not proven)
            and not covers(verified_domain, entry.domain)
            and resembles(name, entry)
        ),
        None,
    )
    mixed = mixes_latin_with_lookalikes(name)
    if resembled is None and not mixed:
        return None
    return NameFlag(resembles=resembled, mixed_script=mixed)
