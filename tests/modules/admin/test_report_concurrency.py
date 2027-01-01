"""One person's taps landing together make one report of a kind (D-269).

Real committed connections, started together, with every write held open a
moment, so the bad ordering happens on every run (testing.md section 4).
"""

import threading
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import delete, func, select

from app.db.session import SessionLocal
from app.modules.admin import report_service
from app.modules.admin.models.report import Report
from app.modules.auth.models.account import Account
from app.modules.auth.models.brand import Brand
from app.modules.notifications.models import Notification
from tests.factories import build_brand, create_account, unique_test_phone
from tests.modules.conftest import CONCURRENCY_NOW

THREADS = 4


@pytest.fixture
def people() -> Iterator[tuple[uuid.UUID, uuid.UUID]]:
    """A committed reporter and the committed brand they report."""
    with SessionLocal() as session:
        reporter = create_account(session, "creator", phone=unique_test_phone())
        owner = create_account(session, "brand", phone=unique_test_phone())
        brand = build_brand(
            session,
            account_id=owner.id,
            email=f"report-conc-{uuid.uuid4().hex[:12]}@example.com",
        )
        session.add(brand)
        session.commit()
        reporter_id, owner_id, brand_id = reporter.id, owner.id, brand.id
    try:
        yield reporter_id, brand_id
    finally:
        with SessionLocal() as session:
            session.execute(delete(Report).where(Report.subject_id == brand_id))
            session.execute(
                delete(Notification).where(Notification.account_id == reporter_id)
            )
            session.execute(delete(Brand).where(Brand.id == brand_id))
            session.execute(
                delete(Account).where(Account.id.in_([reporter_id, owner_id]))
            )
            session.commit()


def filed(people: tuple[uuid.UUID, uuid.UUID], category: str) -> tuple[uuid.UUID, bool]:
    reporter_id, brand_id = people
    with SessionLocal() as session:
        result = report_service.file_report(
            session,
            session.get_one(Account, reporter_id),
            subject_kind="brand",
            subject_id=brand_id,
            category=category,
            note=None,
            now=CONCURRENCY_NOW,
        )
        return result.report.id, result.already_open


def test_four_urgent_taps_beside_a_slow_report_make_one_urgent_report(
    people, slow_writes
):
    slow, _ = filed(people, "non_payment")
    barrier = threading.Barrier(THREADS)
    answers: list[tuple[uuid.UUID, bool]] = []
    errors: list[BaseException] = []

    def tap() -> None:
        barrier.wait()
        try:
            answers.append(filed(people, "intimate_content"))
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=tap) for _ in range(THREADS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert sorted(already for _, already in answers) == [False, True, True, True]
    (urgent,) = {report_id for report_id, _ in answers}
    assert urgent != slow
    with SessionLocal() as session:
        kept = session.scalar(select(func.count()).where(Report.subject_id == people[1]))
        told = session.scalar(
            select(func.count()).where(Notification.account_id == people[0])
        )
    assert (kept, told) == (2, 2)
