"""The brand's answers to a creator who says a payment never came (item 160).

One row for each answer: it sent the money again, or its bank says the payment
arrived. Both sides of the deal see every row. Each is what the brand says and
settles nothing: only the creator's confirmation does. The database refuses to
change or delete one, as it does a deal note.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    literal_column,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.db.base import Base
from app.modules.payment_status.models import (
    PAYMENT_METHODS,
    REFERENCE_MAX_LENGTH,
    upi_number_sql,
)

# Adhi, 1 January 2027: after this many the app stops asking, and both sides
# keep the deal's record.
MAX_ANSWERS = 3

SENT_AGAIN = "sent_again"
BANK_SAYS_ARRIVED = "bank_says_arrived"
ANSWERS: tuple[str, ...] = (SENT_AGAIN, BANK_SAYS_ARRIVED)

# What the brand's own app says of the payment before it. Unsettled ones can
# still arrive, so the creator is told to look for both.
CAME_BACK = "came_back"
UNSETTLED = "unsettled"
EARLIER_PAYMENT: tuple[str, ...] = (CAME_BACK, UNSETTLED)


class PaymentSentAgain(Base):
    __tablename__ = "payment_sent_again"
    __table_args__ = (
        # The limit, held by the database too. The index behind it serves the
        # main read: a payment's answers, in order.
        UniqueConstraint("payment_id", "number", name="uq_payment_sent_again_number"),
        CheckConstraint(f"number BETWEEN 1 AND {MAX_ANSWERS}", name="number_allowed"),
        CheckConstraint(f"answer IN {ANSWERS}", name="answer_allowed"),
        CheckConstraint(
            f"method IS NULL OR method IN {tuple(PAYMENT_METHODS)}",
            name="method_allowed",
        ),
        CheckConstraint(
            f"earlier_payment IS NULL OR earlier_payment IN {EARLIER_PAYMENT}",
            name="earlier_payment_allowed",
        ),
        # Money sent again says how, what identifies it and what became of the
        # payment before; the bank's word is about the one already recorded.
        CheckConstraint(
            f"(answer = '{SENT_AGAIN}' AND method IS NOT NULL"
            " AND reference IS NOT NULL AND earlier_payment IS NOT NULL)"
            f" OR (answer = '{BANK_SAYS_ARRIVED}' AND method IS NULL"
            " AND reference IS NULL AND earlier_payment IS NULL)",
            name="sent_again_says_how",
        ),
        CheckConstraint(
            "reference IS NULL OR char_length(btrim(reference)) > 0",
            name="reference_not_blank",
        ),
        # One UPI reference on two payments (D-260, same_reference.py).
        Index(
            "ix_payment_sent_again_upi_digits",
            literal_column(upi_number_sql("reference")),
            postgresql_where=text("method = 'upi'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    # RESTRICT, as every record of the money is: never lost as a side effect.
    payment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("payment_status.id", ondelete="RESTRICT"),
        nullable=False,
    )
    number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    answer: Mapped[str] = mapped_column(String(24), nullable=False)
    method: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reference: Mapped[str | None] = mapped_column(
        String(REFERENCE_MAX_LENGTH), nullable=True
    )
    earlier_payment: Mapped[str | None] = mapped_column(String(16), nullable=True)
    answered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
