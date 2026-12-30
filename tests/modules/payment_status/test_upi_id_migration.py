"""A UPI ID that breaks the new rule stops the migration, and is left alone (D-256)."""

import io

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.modules.auth.models.creator import Creator
from tests.factories import build_creator

REVISION = "8d4b27e6c0f9"
BAD = "9876543210-2@ybl"
INSERT = text(
    "INSERT INTO creator_upi (creator_id, upi_id, consented_at, notice_version) "
    "VALUES (:creator, :upi, now(), 'upi-2026-10')"
)


def written_sql(move: str) -> list[str]:
    """The migration's own SQL, its commits included."""
    written = io.StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql", opts={"as_sql": True, "output_buffer": written}
    )
    script = ScriptDirectory("alembic").get_revision(REVISION)
    with Operations.context(context):
        getattr(script.module, move)()
    parts = (part.strip() for part in written.getvalue().split(";"))
    return [part for part in parts if part]


def statements(move: str) -> list[str]:
    """The same without its commits: these tests never commit."""
    return [part for part in written_sql(move) if part not in ("BEGIN", "COMMIT")]


def a_creator(db, handle: str) -> Creator:
    creator = build_creator(db, handle=handle)
    db.add(creator)
    db.flush()
    return creator


def test_the_new_checks_are_kept_before_old_rows_are_read():
    """Or a bad row would take the checks back with it."""
    upgrade = written_sql("upgrade")
    adds = [n for n, part in enumerate(upgrade) if "NOT VALID" in part]
    reads = [n for n, part in enumerate(upgrade) if "VALIDATE" in part]

    assert (len(adds), len(reads)) == (2, 2)
    assert "COMMIT" in upgrade[max(adds) : min(reads)]


@pytest.mark.owner
def test_a_bad_row_stops_it_and_new_ones_are_already_refused(db):
    for statement in statements("downgrade"):
        db.execute(text(statement))
    creator, another = a_creator(db, "old.upi"), a_creator(db, "new.upi")
    db.execute(INSERT, {"creator": creator.id, "upi": BAD})

    upgrade = statements("upgrade")
    adding = [statement for statement in upgrade if "VALIDATE" not in statement]
    checking = [statement for statement in upgrade if "VALIDATE" in statement]
    assert len(checking) == 2
    for statement in adding:
        db.execute(text(statement))

    with pytest.raises(IntegrityError, match="not_a_phone_number"), db.begin_nested():
        db.execute(text(checking[0]))
    with pytest.raises(IntegrityError, match="not_a_phone_number"), db.begin_nested():
        db.execute(INSERT, {"creator": another.id, "upi": BAD})
    kept = db.scalar(
        select(text("upi_id"))
        .select_from(text("creator_upi"))
        .where(text("creator_id = :creator")),
        {"creator": creator.id},
    )
    assert kept == BAD
