"""Sending alerts as a scheduled DBOS workflow (E1, D-254; D-060).

Every minute, one run at a time. No backfill: the next run finds whatever has
no row yet, or is still waiting. Off, and doing nothing, while our push key is
not set. The workflow's only input is the scheduled time, so nothing personal
is ever stored by DBOS (D-060 point 5).
"""

from datetime import datetime
from functools import lru_cache
from typing import Any

import httpx2
from dbos import DBOS, ScheduleInput

from app.core.config import settings
from app.core.deadline import Deadline
from app.core.job_runs import EVERY_MINUTE_BUDGET_SECONDS, run_alone
from app.core.outside_http import limited_client
from app.db.session import SessionLocal
from app.modules.auth.dependencies import get_now
from app.modules.notifications import delivery_service

EVERY_MINUTE_CRON = "* * * * *"
SCHEDULE_NAME = "alerts-send"
# connect 3 s, read 10 s (backend.md section 6)
TIMEOUT = httpx2.Timeout(10.0, connect=3.0)


@lru_cache(maxsize=1)
def _client() -> httpx2.Client:
    return limited_client(TIMEOUT)


def run_sending(budget: Deadline | None = None) -> delivery_service.SendingRun | None:
    """The work itself, callable without DBOS. None while alerts are off."""
    signer = settings.web_push_signer()
    if signer is None:
        return None
    with SessionLocal() as db:
        return delivery_service.run(db, _client(), signer, get_now, budget=budget)


@DBOS.step(name="alerts.send_due")
def sending_step() -> None:
    # One step: every alert commits as it goes, so a crash is redone from
    # where it stopped. One run at a time per schedule (D-186).
    run_alone(SCHEDULE_NAME, lambda: run_sending(Deadline(EVERY_MINUTE_BUDGET_SECONDS)))


@DBOS.workflow(name="alerts.send")
def send_alerts(scheduled_at: datetime, context: Any) -> None:
    sending_step()


def schedules() -> list[ScheduleInput]:
    return [
        {
            "schedule_name": SCHEDULE_NAME,
            "workflow_fn": send_alerts,
            "schedule": EVERY_MINUTE_CRON,
            "automatic_backfill": False,
        }
    ]
