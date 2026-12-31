"""Checking brands' domains, as a scheduled DBOS workflow (item 74, D-106, D-060).

Every minute, up to 20 claims are checked: those a brand asked to have
checked, and verified ones a day after their last check. DBOS records each
run under an id fixed by its scheduled minute, so two app instances never
both run the same one; within a run, claims are taken under SKIP LOCKED with
a lease, so even an overlap would not check one twice.

The same run looks for the records of limited sign-ins proving a brand's domain
(`return_domain`, AU1), first, since their owners are locked out meanwhile.

No backfill: a minute missed while the app was down needs no replay, since
the next run picks up everything still due.

The workflow's only input is the scheduled time. DBOS stores workflow inputs
in Postgres, so no domain or token is ever passed in (D-060 point 5).
"""

from datetime import datetime
from typing import Any

from dbos import DBOS, ScheduleInput

from app.core.deadline import Deadline
from app.core.job_runs import EVERY_MINUTE_BUDGET_SECONDS, run_alone
from app.db.session import SessionLocal
from app.modules.profiles import brand_domain_service, return_domain
from app.modules.profiles.domain_lookup import get_domain_lookup

EVERY_MINUTE_CRON = "* * * * *"
SCHEDULE_NAME = "brand-domains-check"


def run_checks(
    scheduled_at: datetime, budget: Deadline | None = None
) -> brand_domain_service.CheckRun:
    """The work itself, callable without DBOS (tests, and a manual rerun).

    No budget unless one is given: the scheduled step gives its own.
    """
    return brand_domain_service.run_checks(
        SessionLocal, get_domain_lookup(), scheduled_at, budget=budget
    )


def run_proofs(scheduled_at: datetime, budget: Deadline | None = None) -> int:
    """Limited sign-ins' proofs, callable without DBOS as `run_checks` is."""
    return return_domain.run_checks(
        SessionLocal, get_domain_lookup(), scheduled_at, budget=budget
    )


def _run_both(scheduled_at: datetime) -> None:
    budget = Deadline(EVERY_MINUTE_BUDGET_SECONDS)
    try:
        run_proofs(scheduled_at, budget)
    finally:
        # A fault in one must not stop the other; it is still raised.
        run_checks(scheduled_at, budget)


@DBOS.step(name="brand_domains.run_checks")
def checking_step(scheduled_at: datetime) -> None:
    # One step: each claim is applied in its own transaction, only if it
    # still has the token looked up, so a crash halfway is safely redone.
    # One run at a time per schedule (item 118, D-186).
    run_alone(SCHEDULE_NAME, lambda: _run_both(scheduled_at))


@DBOS.workflow(name="brand_domains.check")
def check_brand_domains(scheduled_at: datetime, context: Any) -> None:
    checking_step(scheduled_at)


def schedules() -> list[ScheduleInput]:
    return [
        {
            "schedule_name": SCHEDULE_NAME,
            "workflow_fn": check_brand_domains,
            "schedule": EVERY_MINUTE_CRON,
            "automatic_backfill": False,
        }
    ]
