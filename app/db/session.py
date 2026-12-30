from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

# Sync SQLAlchemy (D-009). Pool and timeout settings come from config
# (database.md section 7); every connection gets the statement timeout.
engine = create_engine(
    settings.database_url,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    # Seconds to wait for a free connection; then a 503, never a long hang
    # (D-093).
    pool_timeout=settings.db_pool_timeout_seconds,
    pool_pre_ping=True,
    # A failed statement's values never go into its error: they hold phone
    # numbers and secrets, and an error is logged and reported.
    hide_parameters=True,
    connect_args={"options": f"-c statement_timeout={settings.db_statement_timeout_ms}"},
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed afterwards."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
