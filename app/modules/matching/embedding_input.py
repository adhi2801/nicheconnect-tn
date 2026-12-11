"""What text goes into an embedding, and what never does (constraint 2).

`CLAUDE.md` constraint 2: phone numbers, bank details and similar never enter
anything embedded in pgvector. An embedding is not anonymous — text can be
approximately recovered from a vector — so a field that reaches this module
should be treated as published, not hidden.

Three defences, because a field's name says nothing of what a person typed
into it:

1. **A name that looks like a secret raises at import**, the same way
   `app/core/export.py` guards a data export. The mistake becomes a failed
   start-up rather than a leak nobody notices.
2. **Every column is accounted for**, either embedded or deliberately left
   out. A new column on `creator` or `campaign` fails the test in
   `tests/modules/matching/test_embedding_input_model.py` until somebody
   decides which it is. It fails closed: silence is not consent.
3. **Contact details are cut out of the values themselves**: a phone number
   (a landline or a spelled-out mobile too), an email, a UPI ID, a messaging
   link, bank details or an Instagram or YouTube handle typed into a bio or
   a campaign's description, however its digits are drawn
   (`app/core/text_flags.without_contact_details`). The first two looked
   only at names, so until 10 December 2026 such a value reached the index
   (D-221, widened by D-228).

Nothing here embeds anything. It builds the string an embedding would be made
from, so that string can be tested on its own, before any model or extension
exists (docs/decided/PROPOSAL_MATCHING.md, step 1).
"""

from typing import Any

from app.core.text_flags import without_contact_details

# Substrings that may never appear in the name of an embedded field. Wider
# than the export list on purpose: an export goes to the person the data is
# about, an embedding goes into a shared index.
NEVER_EMBEDDED = frozenset(
    {
        "phone",
        "email",
        "bank",
        "upi",
        "address",
        "account",
        "hash",
        "token",
        "secret",
        "password",
    }
)


class ForbiddenEmbeddingField(ValueError):
    """Raised at import time when a field that must not be embedded is listed."""


def embeddable(*names: str) -> tuple[str, ...]:
    """Declare the fields whose text may go into a vector."""
    for name in names:
        lowered = name.lower()
        for banned in NEVER_EMBEDDED:
            if banned in lowered:
                raise ForbiddenEmbeddingField(
                    f"'{name}' cannot be embedded: names containing "
                    f"'{banned}' never enter a vector (CLAUDE.md constraint 2)"
                )
    return names


# What a creator is matched on. Each is something the creator chose to put on
# a public profile.
CREATOR_FIELDS = embeddable("city", "niches", "languages", "bio")

# Left out on purpose, so a new column cannot join either list by accident.
# `display_name` and `handle` are not secret, but a name does nothing for a
# match and would pull a person's identity into a shared index.
CREATOR_NOT_EMBEDDED = frozenset(
    {
        "id",
        "account_id",
        "account_role",
        "display_name",
        "handle",
        "passport_published_at",
        # A consent timestamp, not a description of anybody's work (D-055).
        "rate_card_public_at",
        # A date that changes often and means nothing about the creator's
        # work; matching filters and ranks on it directly (D-083).
        "booked_until",
        # The bio's own words, kept by the database; the bio itself is
        # embedded (D-173).
        "bio_words",
        "created_at",
        "updated_at",
    }
)

# **Worth revisiting, and the reason is measured.** A creator's packages and
# channels (`creator_package`, `creator_channel`, D-055) are far richer text
# than the four fields above — "1 Instagram Reel, Rs 8,000, delivered in 5
# days" says more about what someone actually does than "Food creator based in
# Madurai." On the current profiles, similarity separates a food creator from
# a fitness creator by 0.0115; on richly written ones the same model separates
# them by 0.2704. The gap is the text, not the model.
#
# Not done here because this module reads columns on one row, and packages are
# another table. It needs its own change, and a decision: a package is
# something the creator published, so embedding it is fair, but it moves the
# embedding input from one table to three.

# What a campaign is matched on. A brand wrote all of it to be read.
CAMPAIGN_FIELDS = embeddable(
    "title", "description", "campaign_type", "cities", "niches", "deliverables"
)

# Budget, dates and status decide whether a campaign is a candidate at all.
# They are filters, and a filter belongs in a WHERE clause where it is exact
# and explainable, never blurred into a vector.
CAMPAIGN_NOT_EMBEDDED = frozenset(
    {
        "id",
        "brand_id",
        "applications_close_on",
        "budget_max_paise",
        "budget_min_paise",
        "currency",
        "status",
        # The title's and description's own words, kept by the database;
        # the text itself is embedded (D-173).
        "brief_words",
        "created_at",
        "updated_at",
    }
)


def _render(value: Any) -> str:
    """One field as text. A list becomes its items, comma separated."""
    if value is None:
        return ""
    if isinstance(value, list | tuple):
        return ", ".join(str(item) for item in value if item)
    return str(value).strip()


def _build(source: object, fields: tuple[str, ...]) -> str:
    """`field: value` lines, in the declared order, skipping empty ones.

    The field name is kept in the text: "city: Madurai" reads to a model as a
    labelled fact, where a bare "Madurai" is just a word.

    Every value is cut free of contact details first. A field's name being
    safe says nothing of what a person typed into it: a bio reading "DM
    98765 43210" would otherwise put a phone number into the index. A field
    that was nothing but a contact detail is left out, like an empty one.
    """
    lines = []
    for field in fields:
        rendered = without_contact_details(_render(getattr(source, field, None))).strip()
        if rendered:
            lines.append(f"{field}: {rendered}")
    return "\n".join(lines)


def creator_text(creator: object) -> str:
    """The text a creator's embedding is built from."""
    return _build(creator, CREATOR_FIELDS)


def campaign_text(campaign: object) -> str:
    """The text a campaign's embedding is built from."""
    return _build(campaign, CAMPAIGN_FIELDS)
