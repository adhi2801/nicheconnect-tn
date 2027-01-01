"""The record of a payment a brand says it made and a creator confirms (D-027).

NicheConnect TN never receives, pools or holds campaign money. Brands pay
creators directly. This table is the product's memory of that happening: what
was owed, by when, what the brand says it sent, and whether the creator agrees
it arrived.

**There is no status column, and that is deliberate.**

Every other table here stores its status. This one stores only facts —
`due_on`, `marked_paid_at`, `confirmed_at`, `not_received_at` — and `service.derive_state()`
reads a state out of them against today's date.

The reason is that `late` and `unpaid` are not events anybody causes. Nothing
happens on day 8 except that the day arrives. A stored status would need a
scheduled job to flip it, and a row could then say `due` while a creator has been waiting a month, because a cron
failed quietly. A derived state cannot be stale. For the same
reason a proof the clock approved is settled on every read, and the hourly job
(D-244) only adds the ones nobody read.

The trade is that "show me every late payment" is a query with a `WHERE`
clause rather than an equality check. The partial index below exists for it.

States, all read from the facts:

    due          → not yet paid, on or before due_on
    late         → not yet paid, past due_on
    unpaid       → not yet paid, 14 days past due_on (`service`), no dispute
    paid         → brand marked it paid, creator has not confirmed
    confirmed    → creator confirmed it arrived
    not_received, received_less → what the creator says instead (D-249, D-257)
"""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    literal_column,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.taxonomy import CURRENCY
from app.db.base import Base

# How a brand says it sent the money (D-027). Only UPI carries a reference
# with a fixed machine-checkable shape, which is why only UPI can ever be
# matched automatically; the other two rest on the creator's confirmation.
PAYMENT_METHODS: tuple[str, ...] = ("upi", "bank_transfer", "cash")

# What a brand can answer a creator who says less than agreed arrived (D-257).
SENT_REST = "sent_rest"
PAID_IN_FULL = "paid_in_full"
BRAND_ANSWERS: tuple[str, ...] = (SENT_REST, PAID_IN_FULL)

# Indian payment references are not one shape: a UPI or IMPS RRN is 12 digits,
# a NEFT UTR is 16 characters, an RTGS UTR is 22. Cash has no formal reference,
# so the field carries whatever note identifies the handover. 32 covers all of
# them; per-method rules live in the service, where they can say something
# useful when they fail.
REFERENCE_MAX_LENGTH = 32


# A UPI reference inside what a brand typed (D-260): twelve or more digits in a
# row, as apps show them, or twelve in even groups, as people write them. An
# Indian mobile with its country code has twelve too, so it is read only when
# nothing else is there: a real reference can look like one.
# `same_reference.upi_number` reads the same three; a test holds them together.
_NOT_A_MOBILE = "(?!91[6-9][0-9]{9}(?![0-9]))"
UPI_DIGITS_IN_A_ROW = f"(?<![0-9]){_NOT_A_MOBILE}[0-9]{{12,}}"
UPI_DIGITS_AT_ALL = "[0-9]{12,}"
_GAP = "[ ./:#_-]{0,3}"
UPI_DIGITS_IN_GROUPS = (
    f"(?<![0-9]){_NOT_A_MOBILE}(?:{_GAP.join(['[0-9]{4}'] * 3)}|{_GAP.join(['[0-9]{6}'] * 2)}"
    f"|{_GAP.join(['[0-9]{3}'] * 4)})(?![0-9])"
)


def upi_number_sql(column: str) -> str:
    """The UPI number in a reference, in SQL, exactly as its index holds it."""
    return (
        f"coalesce(substring({column}, '{UPI_DIGITS_IN_A_ROW}'), "
        f"regexp_replace(substring({column}, '{UPI_DIGITS_IN_GROUPS}'), "
        f"'[^0-9]', '', 'g'), substring({column}, '{UPI_DIGITS_AT_ALL}'))"
    )


class PaymentStatus(Base):
    """One payment record per deal memo. Never a transfer, only a record."""

    __tablename__ = "payment_status"
    __table_args__ = (
        CheckConstraint(
            f"method IS NULL OR method IN {tuple(PAYMENT_METHODS)}",
            name="method_allowed",
        ),
        CheckConstraint(f"currency = '{CURRENCY}'", name="currency_allowed"),
        CheckConstraint("amount_paise > 0", name="amount_positive"),
        # A claim of payment always says how it was sent and what identifies
        # it. "I paid you" with no method and no reference is not a record.
        CheckConstraint(
            "marked_paid_at IS NULL OR (method IS NOT NULL AND reference IS NOT NULL)",
            name="paid_needs_method_and_reference",
        ),
        # Nobody can confirm receiving money that was never said to be sent.
        CheckConstraint(
            "confirmed_at IS NULL OR marked_paid_at IS NOT NULL",
            name="confirmed_needs_marked_paid",
        ),
        # And it cannot have arrived before it was sent.
        CheckConstraint(
            "confirmed_at IS NULL OR confirmed_at >= marked_paid_at",
            name="confirmed_after_marked_paid",
        ),
        # Only money said to be sent can be said not to have arrived, and a
        # confirmation settles it: the two are never both true (D-249).
        CheckConstraint(
            "not_received_at IS NULL"
            " OR (confirmed_at IS NULL AND marked_paid_at IS NOT NULL"
            " AND not_received_at >= marked_paid_at)",
            name="not_received_after_marked_unconfirmed",
        ),
        # Less than agreed arrived (D-257): the creator's other answer, so
        # never beside "not received" or a confirmation.
        CheckConstraint(
            "(received_less_at IS NULL AND received_less_paise IS NULL)"
            " OR (received_less_at IS NOT NULL AND received_less_paise IS NOT NULL"
            " AND received_less_paise > 0 AND received_less_paise < amount_paise"
            " AND confirmed_at IS NULL AND not_received_at IS NULL"
            " AND marked_paid_at IS NOT NULL AND received_less_at >= marked_paid_at)",
            name="received_less_unconfirmed",
        ),
        CheckConstraint(
            f"brand_answer IS NULL OR brand_answer IN {BRAND_ANSWERS}",
            name="brand_answer_allowed",
        ),
        CheckConstraint(
            "(brand_answer IS NULL) = (brand_answered_at IS NULL)",
            name="brand_answer_dated",
        ),
        # "I sent the rest" says how and gives what identifies it, as marking
        # the payment sent does.
        CheckConstraint(
            f"(rest_method IS NULL) = (rest_reference IS NULL)"
            f" AND (rest_method IS NULL OR rest_method IN {tuple(PAYMENT_METHODS)})"
            f" AND (brand_answer IS DISTINCT FROM '{SENT_REST}'"
            " OR rest_reference IS NOT NULL)",
            name="rest_needs_method_and_reference",
        ),
        # Only money the creator confirmed can have come twice (item 160).
        CheckConstraint(
            "received_twice_at IS NULL"
            " OR (confirmed_at IS NOT NULL AND received_twice_at >= confirmed_at)",
            name="received_twice_confirmed",
        ),
        CheckConstraint(
            "reference IS NULL OR char_length(btrim(reference)) > 0",
            name="reference_not_blank",
        ),
        # The hot question this table is asked: who has not been paid, and how
        # overdue are they. Partial, because a settled payment is never the
        # answer to it (database.md section 5).
        Index(
            "ix_payment_status_outstanding",
            "due_on",
            postgresql_where=text("marked_paid_at IS NULL"),
        ),
        # One UPI reference on two payments (D-260, same_reference.py), found by
        # its number: the one marked sent with, and the rest's.
        Index(
            "ix_payment_status_upi_digits",
            literal_column(upi_number_sql("reference")),
            postgresql_where=text("method = 'upi'"),
        ),
        Index(
            "ix_payment_status_rest_upi_digits",
            literal_column(upi_number_sql("rest_reference")),
            postgresql_where=text("rest_method = 'upi'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    # One payment record per memo (database.md section 3). RESTRICT, matching
    # deliverable_proof: a record of money moving must never disappear as a
    # side effect of deleting something else.
    deal_memo_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("deal_memo.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    # Copied from the memo rather than read through it, so the record stays
    # true to what was agreed even if the memo is later amended.
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), nullable=False, server_default=CURRENCY
    )
    # Approval date plus the memo's own payment_due_days, worked out once at
    # creation. Storing the date means a later change of policy cannot move a
    # deadline somebody is already counting on.
    due_on: Mapped[date] = mapped_column(Date, nullable=False)

    method: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reference: Mapped[str | None] = mapped_column(
        String(REFERENCE_MAX_LENGTH), nullable=True
    )
    # What the brand says. Only the brand may set this (security.md section 2).
    marked_paid_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # What the creator says. Only the creator may set this.
    confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # When the creator said the money has not arrived (D-249). Only the creator
    # may set or clear it, and confirming clears it. When each was said stays
    # on the sealed deal record.
    not_received_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # How much the creator says has arrived in all, when it is less than agreed,
    # and when they said so (D-257). Only the creator may set or clear them, and
    # confirming clears them; the deal record keeps each time it was said.
    received_less_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    received_less_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The brand's answer to that, kept once the creator confirms: "sent the
    # rest" moves the day the whole amount was sent (`paid_dates`). Cleared when
    # the creator says it again or takes it back; the last reference stays.
    brand_answer: Mapped[str | None] = mapped_column(String(16), nullable=True)
    brand_answered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    rest_method: Mapped[str | None] = mapped_column(String(16), nullable=True)
    rest_reference: Mapped[str | None] = mapped_column(
        String(REFERENCE_MAX_LENGTH), nullable=True
    )

    # When the creator said both payments came, after the brand sent the money
    # again (item 160). Only the creator may set or clear it.
    received_twice_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    @property
    def brand_has_answered(self) -> bool:
        """Whether the brand has answered what the creator says now."""
        return (
            self.received_less_at is not None
            and self.brand_answered_at is not None
            and self.brand_answered_at >= self.received_less_at
        )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
