import os
from collections.abc import Iterator

import pytest
from hypothesis import settings
from sqlalchemy.orm import Session

from app.db.session import engine
from tests import migration_check

# Property tests (D-090). Every profile has no deadline: a slow machine is
# not a bug, and a test that fails only when the machine is busy is flaky
# (testing.md section 10). Locally 200 cases each; CI sets
# HYPOTHESIS_PROFILE=ci for 1,000, and prints how to replay any failure.
settings.register_profile(
    "dev",
    max_examples=200,
    deadline=None,
)
settings.register_profile(
    "ci",
    max_examples=1000,
    deadline=None,
    print_blob=True,
    database=None,
)
# Mutation testing runs the chosen tests once per mutant, thousands of times:
# fewer cases each, so a night is enough (D-091).
settings.register_profile("mutation", max_examples=50, deadline=None, database=None)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))


@pytest.fixture
def db() -> Iterator[Session]:
    """A database session whose changes, even commits, are rolled back after each test.

    The session runs inside an outer transaction; its commits only release
    savepoints, so nothing reaches the real database (testing.md section 3).
    """
    connection = engine.connect()
    outer_transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        outer_transaction.rollback()
        connection.close()


def pytest_sessionstart(session: pytest.Session) -> None:
    """Stop at once, naming the fix, if the database is not migrated."""
    found = migration_check.check(engine)
    if found:
        pytest.exit(found, returncode=3)


# The budget on codes across everyone (D-227) counts in the one Valkey every
# test shares, and test numbers sit in a few blocks of 10,000. So each test
# gets a key prefix of its own, and caps (at each setting's own upper bound)
# no test of something else reaches; a test of the budget asks for
# `code_budget_as_set` and keeps the caps the app runs with.
_UNREACHED_CAPS = {
    "code_budget_per_hour": 100_000,
    "code_budget_per_day": 1_000_000,
    "code_budget_per_network_hour": 100_000,
    "code_budget_per_block_hour": 100_000,
}


@pytest.fixture(autouse=True)
def _code_budget_apart(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    import uuid

    from app.core.config import settings as app_settings
    from app.modules.auth import code_budget

    monkeypatch.setattr(code_budget, "KEY_PREFIX", f"test-code-budget:{uuid.uuid4().hex}")
    if "code_budget_as_set" not in request.fixturenames:
        for name, value in _UNREACHED_CAPS.items():
            monkeypatch.setattr(app_settings, name, value)


@pytest.fixture
def code_budget_as_set() -> None:
    """A marker: this test keeps the budget's caps as the app runs with them."""
