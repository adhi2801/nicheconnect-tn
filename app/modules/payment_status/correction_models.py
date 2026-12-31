"""What a payment's reference said before the brand corrected it (D-261).

One row for each correction, holding the method and reference it replaced; what
they say now is on `payment_status`. Both sides of the deal see every row, so a
correction never hides what was said first. The database refuses to change or
delete one, as it does a deal note.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.db.base import Base
from app.modules.payment_status.models import PAYMENT_METHODS, REFERENCE_MAX_LENGTH

# Adhi, 30 December 2026: a brand that mistypes more often than this settles it
# with the creator, and each one is another chance at a believable number.
MAX_CORRECTIONS = 3

FIRST = "payment"
REST = "rest"
# The reference given when it was marked sent, or the one given for the rest.
PARTS: tuple[str, ...] = (FIRST, REST)


class PaymentReferenceCorrection(Base):
    __tablename__ = "payment_reference_correction"
    __table_args__ = (
        # The limit, held by the database too. The index behind it serves the
        # only read: a payment's corrections, in order.
        UniqueConstraint(
            "payment_id", "number", name="uq_payment_reference_correction_number"
        ),
        CheckConstraint(f"number BETWEEN 1 AND {MAX_CORRECTIONS}", name="number_allowed"),
        CheckConstraint(f"part IN {PARTS}", name="part_allowed"),
        CheckConstraint(
            f"previous_method IN {tuple(PAYMENT_METHODS)}", name="previous_method_allowed"
        ),
        CheckConstraint(
            "char_length(btrim(previous_reference)) > 0",
            name="previous_reference_not_blank",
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
    part: Mapped[str] = mapped_column(String(16), nullable=False)
    previous_method: Mapped[str] = mapped_column(String(16), nullable=False)
    previous_reference: Mapped[str] = mapped_column(
        String(REFERENCE_MAX_LENGTH), nullable=False
    )
    corrected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
