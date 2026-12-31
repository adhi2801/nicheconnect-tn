"""Recovery codes: a proof an owner keeps away from their phone (AU1).

A set of eight, shown once when made. Only a keyed hash of each is stored. One
row per code: `used_at` says it is spent. Making a new set deletes the old one.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.db.base import Base

RECOVERY_CODE_HASH_PATTERN = r"^[0-9a-f]{64}$"


class RecoveryCode(Base):
    __tablename__ = "recovery_code"
    __table_args__ = (
        CheckConstraint(
            f"code_hash ~ '{RECOVERY_CODE_HASH_PATTERN}'", name="code_hash_format"
        ),
        CheckConstraint(
            "used_at IS NULL OR used_at >= created_at", name="used_after_created"
        ),
        # Finds one code of one account; its first column serves the foreign key.
        UniqueConstraint("account_id", "code_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    # CASCADE: a code means nothing without its account.
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("account.id", ondelete="CASCADE"), nullable=False
    )
    # HMAC-SHA256 of the code, keyed by OTP_HASH_KEY under a label of its own.
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # NULL until the code is used (single use).
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
