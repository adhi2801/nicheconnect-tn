"""Direct offers' expiry and erasure, as a scheduled DBOS workflow (D-189, D-060).

Every hour, at a quarter past: offers whose 14 days ran out are marked
expired, their number and name erased, and offers that ended without a deal
30 days ago are deleted (`direct_offer_service.expire_and_erase`). An
expired offer's number and name last until the first hourly run that
completes after its 14 days ran out (up to 1,000 offers a run, below); a
withdrawn or stopped offer's are erased at once, in the statement that
ends it.

The same run purges old login codes, and not only offers': up to 1,000
`otp_challenge` rows older than every cap's 24 hours, oldest first, of
every number no account holds, abandoned sign-ups included, whether or not
an offer to the number still waits (D-207, "purge after 24 h", and its
addendum of 3 December 2026; `auth.service.forget_old_codes_of_unheld_numbers`).
So a number's login codes are deleted once older than 24 hours, by the
first hourly run that completes after that (up to 1,000 a run, oldest
first), unless an account holds the number: a run skipped because another
holds the lock (`run_alone`), or one that fails, deletes nothing, and no
backfill replays it. It is scheduled whether direct offers
are switched on or off, so the purge runs with the switch off too.

It calls nothing outside the database, so item 118's limits on outside
calls have nothing to bound here. No backfill: each run takes up to 1,000
offers of each kind and 1,000 codes (`direct_offer_service.JOB_BATCH`),
the offers by id and the codes oldest first, and the next run takes the
rest. Each run logs its counts, never a number or a name.

The workflow's only input is the scheduled time: DBOS stores workflow
inputs in Postgres, so nothing personal may ever be passed in (D-060 point 5).
"""

from datetime import datetime
from typing import Any

from dbos import DBOS, ScheduleInput

from app.core.job_runs import run_alone
from app.db.session import SessionLocal
from app.modules.deal_memo import direct_offer_service

HOURLY_CRON = "15 * * * *"
SCHEDULE_NAME = "direct-offers-expire-and-erase"


def run(scheduled_at: datetime) -> direct_offer_service.JobRun:
    """The work itself, callable without DBOS (tests, and a manual rerun)."""
    with SessionLocal() as db:
        return direct_offer_service.expire_and_erase(db, scheduled_at)


@DBOS.step(name="direct_offers.expire_and_erase")
def expire_and_erase_step(scheduled_at: datetime) -> None:
    # One step: the work is idempotent, so a crash halfway is safely redone.
    # One run at a time per schedule (item 118, D-186).
    run_alone(SCHEDULE_NAME, lambda: run(scheduled_at))


@DBOS.workflow(name="direct_offers.hourly")
def hourly(scheduled_at: datetime, context: Any) -> None:
    expire_and_erase_step(scheduled_at)


def schedules() -> list[ScheduleInput]:
    return [
        {
            "schedule_name": SCHEDULE_NAME,
            "workflow_fn": hourly,
            "schedule": HOURLY_CRON,
            "automatic_backfill": False,
        }
    ]
