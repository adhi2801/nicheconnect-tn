"""The deal record's fingerprint and Merkle proofs, for any input (D-090).

The record is only worth anything if anyone can recompute it (D-057): the
same facts must always give the same bytes, whatever order they were built
in, and every proof must check against its root while a changed leaf fails.
"""

import json

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.modules.deal_memo import merkle
from app.modules.deal_memo.record_service import LARGEST_EXACT_INTEGER, canonical

# What may go on the record: strings, whole numbers RFC 8785 writes exactly,
# booleans, null, and lists and ASCII-keyed objects of them. No floats (D-057).
exact_integers = st.integers(
    min_value=-LARGEST_EXACT_INTEGER, max_value=LARGEST_EXACT_INTEGER
)
facts = st.recursive(
    st.none() | st.booleans() | exact_integers | st.text(max_size=20),
    lambda inner: (
        st.lists(inner, max_size=4)
        | st.dictionaries(
            st.text(st.characters(max_codepoint=127), max_size=8), inner, max_size=4
        )
    ),
    max_leaves=20,
)


def reordered(item):
    """The same facts, every object's keys inserted in reverse."""
    if isinstance(item, dict):
        return {key: reordered(item[key]) for key in reversed(list(item))}
    if isinstance(item, list):
        return [reordered(each) for each in item]
    return item


@given(facts)
def test_the_same_facts_give_the_same_bytes_whatever_their_order(value):
    assert canonical(reordered(value)) == canonical(value)


@given(facts)
def test_the_bytes_read_back_as_the_facts(value):
    assert json.loads(canonical(value).decode("utf-8")) == value


@given(facts)
def test_there_is_one_spelling_compact_with_keys_sorted(value):
    """RFC 8785's bytes, for the values the record allows."""
    expected = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )

    assert canonical(value) == expected.encode("utf-8")


# --- RFC 8785, written from the RFC itself, for the values the record allows ----

# Section 3.2.2.2: ECMAScript's two-character escapes; every other control
# character as a lowercase \u00xx; nothing else escaped.
_SHORT_ESCAPES = {
    '"': '\\"',
    "\\": "\\\\",
    "\b": "\\b",
    "\f": "\\f",
    "\n": "\\n",
    "\r": "\\r",
    "\t": "\\t",
}


def _rfc8785_string(text: str) -> str:
    out = []
    for char in text:
        if char in _SHORT_ESCAPES:
            out.append(_SHORT_ESCAPES[char])
        elif ord(char) < 0x20:
            out.append(f"\\u{ord(char):04x}")
        else:
            out.append(char)
    return '"' + "".join(out) + '"'


def rfc8785(value) -> str:
    """Section 3.2: the literals; a safe integer as ECMAScript prints it (its
    digits); object members sorted by their names' UTF-16 code units
    (section 3.2.3), not by code points."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return _rfc8785_string(value)
    if isinstance(value, list):
        return "[" + ",".join(rfc8785(item) for item in value) + "]"
    names = sorted(value, key=lambda name: name.encode("utf-16-be"))
    members = (f"{_rfc8785_string(name)}:{rfc8785(value[name])}" for name in names)
    return "{" + ",".join(members) + "}"


@given(facts)
def test_the_bytes_are_rfc_8785s(value):
    """Audit C14: anyone can reproduce a seal with RFC 8785, checked against
    the RFC's own rules rather than against our spelling of them."""
    assert canonical(value) == rfc8785(value).encode("utf-8")


@pytest.mark.parametrize(
    "number", [LARGEST_EXACT_INTEGER + 1, -LARGEST_EXACT_INTEGER - 1]
)
def test_a_number_rfc_8785_would_round_is_refused(number):
    """RFC 8785 writes numbers as doubles, so 2**53 + 1 would be spelled
    9007199254740992; refusing past the edge keeps every accepted one exact."""
    with pytest.raises(ValueError, match="2\\*\\*53"):
        canonical({"facts": [{"amount": number}]})


def test_the_edge_is_2_to_the_53_minus_1_written_out():
    """Review finding 4: the bound held as literals, not as the module's own
    constant, so a wrong constant or `>` turned into `>=` fails here."""
    assert canonical({"n": 9007199254740991}) == b'{"n":9007199254740991}'
    assert canonical({"n": -9007199254740991}) == b'{"n":-9007199254740991}'
    for past in (9007199254740992, -9007199254740992):
        with pytest.raises(ValueError):
            canonical({"n": past})


def test_a_key_whose_order_rfc_8785_sorts_differently_is_refused():
    """U+FF61 comes before U+1F600 by code point and after it by UTF-16 code
    unit (0xD83D), so the two orders disagree; keys must be ASCII."""
    value = {"｡": 1, "\U0001f600": 2}
    by_code_point = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    assert rfc8785(value) != by_code_point

    with pytest.raises(ValueError, match="ASCII"):
        canonical({"facts": value})


@given(facts, st.floats(allow_nan=False))
def test_a_float_anywhere_is_refused(value, number):
    with pytest.raises(TypeError):
        canonical({"facts": value, "nested": [{"amount": number}]})


leaves = st.lists(st.binary(min_size=1, max_size=48), min_size=1, max_size=40)


@given(leaves, st.data())
def test_every_leafs_proof_checks_against_the_root(found, data):
    index = data.draw(st.integers(min_value=0, max_value=len(found) - 1))
    path = merkle.audit_path(index, found)

    assert merkle.root_from_path(index, len(found), found[index], path) == (
        merkle.root(found)
    )


@given(leaves, st.data(), st.binary(min_size=1, max_size=48))
def test_a_changed_leaf_does_not_check(found, data, other):
    index = data.draw(st.integers(min_value=0, max_value=len(found) - 1))
    if other == found[index]:
        return
    path = merkle.audit_path(index, found)

    assert merkle.root_from_path(index, len(found), other, path) != merkle.root(found)


@given(st.lists(st.binary(min_size=1, max_size=48), min_size=2, max_size=40), st.data())
def test_a_proof_claimed_for_another_place_does_not_check(found, data):
    index, claimed = data.draw(
        st.lists(
            st.integers(min_value=0, max_value=len(found) - 1),
            min_size=2,
            max_size=2,
            unique=True,
        )
    )
    path = merkle.audit_path(index, found)
    try:
        result = merkle.root_from_path(claimed, len(found), found[index], path)
    except ValueError:
        return  # refused outright: the path has the wrong length for that place
    assert result != merkle.root(found) or found[index] == found[claimed]
