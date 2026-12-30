"""Approving overdue proof and drafts, as a scheduled DBOS workflow (D-244, D-060).

Every hour, at 35 minutes past: `review_clock_service.approve_overdue`. A
window always closes at midnight in Tamil Nadu, 18:30 UTC, so the run at
18:35 UTC settles the night's five minutes later; the other runs pick up
whatever a failed or skipped one left.

It calls nothing outside the database, so item 118's limits on outside calls
have nothing to bound here. No backfill: the next run finds everything still
due. The workflow's only input is the scheduled time (D-060 point 5), and the
work reads the clock instead: a crashed run is replayed with its first input,
hours or days later, and the deal record must say when it really happened.
"""

import logging
from datetime import datetime
from typing import Any

from dbos import DBOS, ScheduleInput

from app.core.job_runs import run_alone
from app.db.session import SessionLocal
from app.modules.auth.dependencies import get_now
from app.modules.deal_memo import proof_cleaning_service, review_clock_service

logger = logging.getLogger(__name__)

HOURLY_CRON = "35 * * * *"
SCHEDULE_NAME = "review-clock-approve-overdue"


def run() -> review_clock_service.ClockRun:
    """The work itself, callable without DBOS (tests, and a manual rerun).

    First it asks whether proof files are being checked at all: a proof of
    files alone is approved only once one can be opened (D-252). Failing to
    ask never stops the approvals.
    """
    try:
        with SessionLocal() as db:
            proof_cleaning_service.warn_if_stuck(db, get_now())
    except Exception:
        logger.exception("proof_files.stuck_check_failed")
    return review_clock_service.approve_overdue(SessionLocal, get_now)


@DBOS.step(name="review_clock.approve_overdue")
def approve_overdue_step() -> None:
    # One step: the work is idempotent, so a crash halfway is safely redone.
    # One run at a time per schedule (item 118, D-186).
    run_alone(SCHEDULE_NAME, lambda: run())


@DBOS.workflow(name="review_clock.hourly")
def approve_overdue_hourly(scheduled_at: datetime, context: Any) -> None:
    approve_overdue_step()


def schedules() -> list[ScheduleInput]:
    return [
        {
            "schedule_name": SCHEDULE_NAME,
            "workflow_fn": approve_overdue_hourly,
            "schedule": HOURLY_CRON,
            "automatic_backfill": False,
        }
    ]
