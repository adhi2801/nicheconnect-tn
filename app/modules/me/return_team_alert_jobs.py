"""Telling the owner and teams of a sign-in in question, as a DBOS workflow (AU1, D-060).

Every five minutes (`return_team_alerts`): soon enough to act on, late enough
that a person who proves themselves at once worries nobody. DBOS records each
run under an id fixed by its scheduled time, so two app instances never both
run it; no backfill, since a later run reads whatever is still waiting. The
workflow's only input is the scheduled time (D-060 point 5).
"""

from datetime import datetime
from typing import Any

from dbos import DBOS, ScheduleInput

from app.core.deadline import Deadline
from app.core.job_runs import LONG_BUDGET_SECONDS, run_alone
from app.db.session import SessionLocal
from app.modules.me import return_owner_alerts, return_team_alerts

EVERY_FIVE_MINUTES = "*/5 * * * *"
SCHEDULE_NAME = "return-team-alerts"


def run_alerts(
    scheduled_at: datetime, budget: Deadline | None = None
) -> return_team_alerts.TeamAlertRun:
    """The work itself, callable without DBOS (tests, and a manual rerun).
    The owner first: they can end it."""
    return_owner_alerts.tell_owners(SessionLocal, scheduled_at, budget)
    return return_team_alerts.tell_teams(SessionLocal, scheduled_at, budget)


@DBOS.step(name="return_team_alerts.tell")
def alert_step(scheduled_at: datetime) -> None:
    # One step: each row is a transaction of its own, so a crash halfway is
    # safely redone. One run at a time per schedule (item 118, D-186).
    run_alone(
        SCHEDULE_NAME, lambda: run_alerts(scheduled_at, Deadline(LONG_BUDGET_SECONDS))
    )


@DBOS.workflow(name="return_team_alerts.run")
def tell_teams(scheduled_at: datetime, context: Any) -> None:
    alert_step(scheduled_at)


def schedules() -> list[ScheduleInput]:
    return [
        {
            "schedule_name": SCHEDULE_NAME,
            "workflow_fn": tell_teams,
            "schedule": EVERY_FIVE_MINUTES,
            "automatic_backfill": False,
        }
    ]
