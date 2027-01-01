"""The deal record: every step of a deal, each sealed to the one before (D-057).

Rows here are never changed. The database refuses UPDATE, DELETE and TRUNCATE
with a trigger (the migration creates it), so append-only is a property of
the table and not a promise of the code.

Each entry carries the SHA-256 of the entry before it. Change any earlier
entry and every fingerprint after it stops matching. How the fingerprint is
computed lives in `record_service`, and `docs/DEAL_RECORD_VERIFY.md` explains
it to anyone who wants to check it without trusting us.

Two deliberate departures from `database.md`, approved with the table:

- **No `updated_at`.** A row that is never updated would carry a column that
  always equals `recorded_at`, and would invite the question of what
  updates it.
- **A trigger**, the first in the schema: the only way to make the database
  itself refuse to rewrite history.

**Nothing a person typed is stored here.** Terms, proof links, notes and
payment references appear only as SHA-256 fingerprints in `facts`. The text
stays in the ordinary tables, where it can be corrected or erased.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

RECORD_KINDS: tuple[str, ...] = (
    # Opening entry for a deal that had history before the record existed.
    "record_started",
    "memo_sent",
    "memo_change_requested",
    "memo_accepted",
    "memo_declined",
    "memo_cancelled",
    "proof_submitted",
    "proof_approved",
    "proof_auto_approved",
    "proof_revision_requested",
    # A proof file was cleaned of location and hidden data; seals the copy a
    # brand actually sees (D-065).
    "proof_file_cleaned",
    # The numbers read from a cleaned proof file, and how they checked out
    # against what we hold (D-070). Never "verified".
    "proof_results_read",
    "payment_opened",
    "payment_marked_paid",
    "payment_confirmed",
    "dispute_opened",
    "dispute_entry_added",
    "dispute_closed",
    # A note one side wrote about the deal (item 17, D-128): its fingerprint.
    "note_added",
    # A barter deal's goods sent, with the courier and the tracking number's
    # fingerprint, and the creator saying they arrived (item 68, D-131).
    "product_shipped",
    "product_received",
    # One side's feedback on a finished deal (item 77, D-136): its fingerprint.
    "feedback_given",
    # A draft shown before posting, and the brand's answer (item 27, D-140):
    # the draft's fingerprints, and the reason's when changes are asked.
    "draft_submitted",
    "draft_approved",
    "draft_auto_approved",
    "draft_changes_requested",
    # An image on a draft was cleaned, as a proof file is (item 27, piece 2).
    "draft_file_cleaned",
    # A direct offer (D-189): the creator proposed these terms to a brand not
    # yet on the platform (their fingerprint, dated when the offer was sent),
    # and the brand accepted exactly them with a code sent to the number the
    # creator named. A direct deal's record opens with the first.
    "direct_offer_proposed",
    "direct_offer_accepted",
    # The creator saying the money marked sent has not arrived, and taking that
    # back (D-249).
    "payment_not_received",
    "payment_not_received_withdrawn",
    # The creator saying less than agreed arrived, taking that back, the brand's
    # answer, and a confirmation the creator took back (D-257).
    "payment_received_less",
    "payment_received_less_withdrawn",
    "payment_less_answered",
    "payment_confirmation_withdrawn",
    # The brand correcting a mistyped payment reference (D-261): fingerprints of
    # what it said before and what it says now.
    "payment_reference_corrected",
    # The brand answering "it never came": sent again, or its bank says it
    # arrived (item 160).
    "payment_sent_again",
    # The creator saying both payments came, and taking that back.
    "payment_received_twice",
    "payment_received_twice_withdrawn",
)
# The entries that open a chain of their own; any other first entry is
# preceded by `record_started`.
OPENING_KINDS: frozenset[str] = frozenset({"memo_sent", "direct_offer_proposed"})
# The entries that agree terms: the record checks the terms against the
# latest of them.
ACCEPTING_KINDS: frozenset[str] = frozenset({"memo_accepted", "direct_offer_accepted"})
# "system" is us acting on the deal's own rules, such as approving work at the
# end of the review window (D-025) or opening the payment record it causes.
RECORD_ACTORS: tuple[str, ...] = ("brand", "creator", "system")

HASH_BYTES = 32  # SHA-256
GENESIS_HASH = bytes(HASH_BYTES)  # what the first entry's previous_hash holds


class DealRecordEntry(Base):
    """One dated, sealed step in one deal's life."""

    __tablename__ = "deal_record_entry"
    __table_args__ = (
        # Two writers cannot fork a chain: the second fails and retries. The
        # index behind it also serves every read, by deal, in order.
        UniqueConstraint(
            "deal_memo_id", "sequence", name="uq_deal_record_entry_sequence"
        ),
        CheckConstraint("sequence >= 1", name="sequence_positive"),
        CheckConstraint(f"kind IN {tuple(RECORD_KINDS)}", name="kind_allowed"),
        CheckConstraint(
            f"actor_role IN {tuple(RECORD_ACTORS)}", name="actor_role_allowed"
        ),
        # Only "system" acts without an account.
        CheckConstraint(
            "(actor_role = 'system') = (actor_account_id IS NULL)",
            name="actor_account_matches_role",
        ),
        CheckConstraint(
            f"octet_length(previous_hash) = {HASH_BYTES}", name="previous_hash_length"
        ),
        CheckConstraint(
            f"octet_length(entry_hash) = {HASH_BYTES}", name="entry_hash_length"
        ),
        # The first entry, and only the first, starts from the zero hash.
        CheckConstraint(
            f"(sequence = 1) = (previous_hash = '\\x{'00' * HASH_BYTES}'::bytea)",
            name="genesis_only_first",
        ),
        CheckConstraint("jsonb_typeof(facts) = 'object'", name="facts_is_object"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("uuidv7()"),
    )
    # RESTRICT: a deal with a record can never be deleted out from under it.
    deal_memo_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("deal_memo.id", ondelete="RESTRICT"),
        nullable=False,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(10), nullable=False)
    # No foreign key, on purpose: a deleted account must never block the
    # record or change a sealed row.
    actor_account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    # When it took effect, and when we wrote it down. They differ when work
    # is approved at the end of its window but noticed later (D-025).
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    facts: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    previous_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    entry_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
