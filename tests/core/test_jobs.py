"""The job runner (D-060): DBOS really launched against Postgres, then removed.

These tests commit for real, because DBOS keeps its own connections. They use
a throwaway schema for DBOS's state and a date in 2020 for the checkpoint, so
no deal is covered, and they remove everything they wrote afterwards.
"""

import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
from dbos import DBOS
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text

from app.core import jobs
from app.core.config import settings
from app.core.deadline import Deadline
from app.core.job_runs import (
    EVERY_MINUTE_BUDGET_SECONDS,
    LONG_BUDGET_SECONDS,
    one_run_at_a_time,
)
from app.db.session import SessionLocal
from app.main import app
from app.modules.admin import report_clock_jobs
from app.modules.campaigns import alert_jobs, brief_jobs
from app.modules.deal_memo import (
    anchor_jobs,
    anchor_service,
    direct_offer_jobs,
    proof_cleaning_jobs,
    proof_reading_jobs,
    review_clock_jobs,
)
from app.modules.deal_memo.anchor_models import DealRecordCheckpoint, DealRecordTimestamp
from app.modules.deal_memo.timestamp_authority import Stamp
from app.modules.insights import rate_report_jobs
from app.modules.me import (
    account_deletion_jobs,
    connection_jobs,
    data_export_jobs,
    passkey_jobs,
    phone_change_jobs,
    return_team_alert_jobs,
)
from app.modules.notifications import delivery_jobs
from app.modules.profiles import brand_domain_jobs
from app.modules.profiles.domain_lookup import FakeDomainLookup

# The owner: DBOS makes its own schema here, and the record is cleared with
# the triggers set aside, neither of which the app's login may do (item 97).
pytestmark = pytest.mark.owner

TEST_SCHEMA = "dbos_test"
# 18:40 UTC on 1 January 2020 is 00:10 on 2 January in Tamil Nadu.
SCHEDULED = datetime(2020, 1, 1, 18, 40, tzinfo=UTC)
# Before every row any test makes, so a direct-offer run then finds nothing due.
NOTHING_DUE = datetime(1900, 1, 1, tzinfo=UTC)
CHECKPOINT_DAY_START = anchor_service.covers_until(date(2020, 1, 2))


class FakeAuthority:
    def __init__(self, name: str) -> None:
        self.name = name

    def stamp(self, fingerprint: bytes) -> Stamp:
        return Stamp(token=b"fake-" + self.name.encode(), signed_at=SCHEDULED)


def remove_test_checkpoint() -> None:
    with SessionLocal() as db:
        db.execute(text("SET LOCAL session_replication_role = replica"))
        ids = select(DealRecordCheckpoint.id).where(
            DealRecordCheckpoint.covers_until == CHECKPOINT_DAY_START
        )
        db.execute(
            delete(DealRecordTimestamp).where(DealRecordTimestamp.checkpoint_id.in_(ids))
        )
        db.execute(
            delete(DealRecordCheckpoint).where(
                DealRecordCheckpoint.covers_until == CHECKPOINT_DAY_START
            )
        )
        db.commit()


@pytest.fixture
def launched(monkeypatch) -> Iterator[None]:
    monkeypatch.setattr(
        anchor_jobs,
        "default_authorities",
        lambda: [FakeAuthority("digicert"), FakeAuthority("sectigo")],
    )
    remove_test_checkpoint()
    jobs.start(schema=TEST_SCHEMA)
    try:
        yield
    finally:
        # Keep the registry: the workflows stay decorated for other tests.
        DBOS.destroy(destroy_registry=False)
        remove_test_checkpoint()
        with SessionLocal() as db:
            db.execute(text(f"DROP SCHEMA IF EXISTS {TEST_SCHEMA} CASCADE"))
            db.commit()


def test_the_daily_checkpoint_is_scheduled_as_specified(launched):
    schedule = DBOS.get_schedule(anchor_jobs.SCHEDULE_NAME)

    assert schedule is not None
    assert schedule["schedule"] == anchor_jobs.DAILY_CHECKPOINT_CRON


def test_the_workflow_writes_and_stamps_the_days_checkpoint(launched):
    anchor_jobs.daily_checkpoint(SCHEDULED, None)

    with SessionLocal() as db:
        checkpoint = db.scalars(
            select(DealRecordCheckpoint).where(
                DealRecordCheckpoint.covers_until == CHECKPOINT_DAY_START
            )
        ).one()
        authorities = db.scalars(
            select(DealRecordTimestamp.authority).where(
                DealRecordTimestamp.checkpoint_id == checkpoint.id
            )
        ).all()
    assert checkpoint.leaf_count == 0  # nothing was recorded before 2020
    assert sorted(authorities) == ["digicert", "sectigo"]


def test_proof_files_are_cleaned_every_minute_with_no_backfill(launched):
    """A missed minute needs no replay: the next run takes whatever is queued."""
    schedule = DBOS.get_schedule(proof_cleaning_jobs.SCHEDULE_NAME)

    assert schedule is not None
    assert schedule["schedule"] == proof_cleaning_jobs.EVERY_MINUTE_CRON == "* * * * *"


def test_the_cleaning_workflow_runs_through_dbos(launched, monkeypatch):
    runs = []
    monkeypatch.setattr(
        proof_cleaning_jobs,
        "run_cleaning",
        lambda budget=None: runs.append(budget),
    )

    proof_cleaning_jobs.clean_proof_files(SCHEDULED, None)

    # Never the scheduled time: a replayed run would date its files days early.
    assert [type(budget) for budget in runs] == [Deadline]


def test_a_cleaning_run_with_nothing_queued_does_nothing(launched):
    run = proof_cleaning_jobs.run_cleaning()

    assert run.cleaned == run.rejected == 0


def test_proof_files_are_read_every_minute_with_no_backfill(launched):
    schedule = DBOS.get_schedule(proof_reading_jobs.SCHEDULE_NAME)

    assert schedule is not None
    assert schedule["schedule"] == proof_reading_jobs.EVERY_MINUTE_CRON == "* * * * *"


def test_the_reading_workflow_runs_through_dbos(launched, monkeypatch):
    runs = []
    monkeypatch.setattr(
        proof_reading_jobs,
        "run_reading",
        lambda scheduled_at, budget=None: runs.append(scheduled_at),
    )

    proof_reading_jobs.read_proof_files(SCHEDULED, None)

    assert runs == [SCHEDULED]


def test_a_reading_run_while_switched_off_does_nothing(launched):
    """The default until the validation pack answers (D-070): no reader, no call."""
    assert settings.proof_reading_enabled is False

    run = proof_reading_jobs.run_reading(SCHEDULED)

    assert run.read == run.no_numbers == run.failed == run.skipped == 0
    assert run.stopped_at_limit is False


def test_report_deadlines_are_checked_every_five_minutes_with_no_backfill(launched):
    """The shortest clock is 2 hours and the warning comes 30 minutes before
    it, so a 5-minute run warns 25 to 30 minutes ahead (item 51)."""
    schedule = DBOS.get_schedule(report_clock_jobs.SCHEDULE_NAME)

    assert schedule is not None
    assert (
        schedule["schedule"] == report_clock_jobs.EVERY_FIVE_MINUTES_CRON == "*/5 * * * *"
    )


def test_the_warning_workflow_runs_through_dbos(launched, monkeypatch):
    runs = []
    monkeypatch.setattr(
        report_clock_jobs,
        "run_warnings",
        lambda scheduled_at, budget=None: runs.append(scheduled_at),
    )

    report_clock_jobs.warn_about_report_deadlines(SCHEDULED, None)

    assert runs == [SCHEDULED]


def test_a_warning_run_with_nothing_due_does_nothing(launched):
    run = report_clock_jobs.run_warnings(SCHEDULED)

    assert run.due_soon == run.overdue == 0


def test_dbos_keeps_its_state_in_its_own_schema(launched):
    with SessionLocal() as db:
        tables = db.scalars(
            text(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = :s"
            ),
            {"s": TEST_SCHEMA},
        ).all()

    assert "workflow_status" in tables


def test_the_app_does_not_start_jobs_unless_asked(monkeypatch):
    monkeypatch.setattr(settings, "run_jobs", False)
    started: list[bool] = []
    monkeypatch.setattr(jobs, "start", lambda **_: started.append(True))

    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200

    assert started == []


def test_the_app_starts_and_stops_jobs_when_asked(monkeypatch):
    monkeypatch.setattr(settings, "run_jobs", True)
    calls: list[str] = []
    monkeypatch.setattr(jobs, "start", lambda **_: calls.append("start"))
    monkeypatch.setattr(jobs, "stop", lambda: calls.append("stop"))

    with TestClient(app):
        assert calls == ["start"]

    assert calls == ["start", "stop"]


def test_brand_domains_are_checked_every_minute_with_no_backfill(launched):
    """Item 74: checks a brand asked for, and verified domains a day after their last."""
    schedule = DBOS.get_schedule(brand_domain_jobs.SCHEDULE_NAME)

    assert schedule is not None
    assert schedule["schedule"] == brand_domain_jobs.EVERY_MINUTE_CRON == "* * * * *"
    assert schedule["automatic_backfill"] is False


def test_the_domain_checking_workflow_runs_through_dbos(launched, monkeypatch):
    runs = []
    monkeypatch.setattr(
        brand_domain_jobs,
        "run_checks",
        lambda scheduled_at, budget=None: runs.append(scheduled_at),
    )

    brand_domain_jobs.check_brand_domains(SCHEDULED, None)

    assert runs == [SCHEDULED]


def test_the_same_run_looks_for_limited_sign_ins_proofs_first(launched, monkeypatch):
    """AU1: and a fault there must not stop the brands' own checks."""
    runs = []

    def proofs(scheduled_at, budget=None):
        runs.append("proofs")
        raise RuntimeError("the resolver answered nonsense")

    monkeypatch.setattr(brand_domain_jobs, "run_proofs", proofs)
    monkeypatch.setattr(
        brand_domain_jobs, "run_checks", lambda *_, **__: runs.append("claims")
    )

    with pytest.raises(RuntimeError, match="nonsense"):
        brand_domain_jobs._run_both(SCHEDULED)

    assert runs == ["proofs", "claims"]


def test_a_domain_run_with_nothing_due_asks_nobody(launched, monkeypatch):
    fake = FakeDomainLookup()
    monkeypatch.setattr(brand_domain_jobs, "get_domain_lookup", lambda: fake)

    run = brand_domain_jobs.run_checks(SCHEDULED)

    assert run.checked == run.verified == run.lapsed == 0
    assert fake.asked == []


def test_phone_changes_are_made_every_minute_with_no_backfill(launched):
    """Item 80: a change is made within a minute of its 72 hours ending."""
    schedule = DBOS.get_schedule(phone_change_jobs.SCHEDULE_NAME)

    assert schedule is not None
    assert schedule["schedule"] == phone_change_jobs.EVERY_MINUTE_CRON == "* * * * *"
    assert schedule["automatic_backfill"] is False


def test_the_phone_change_workflow_runs_through_dbos(launched, monkeypatch):
    runs = []
    monkeypatch.setattr(
        phone_change_jobs,
        "run_changes",
        lambda scheduled_at, budget=None: runs.append(scheduled_at),
    )

    phone_change_jobs.make_phone_changes(SCHEDULED, None)

    assert runs == [SCHEDULED]


def test_a_phone_change_run_with_nothing_due_changes_nothing(launched):
    run = phone_change_jobs.run_changes(SCHEDULED)

    assert run.due == run.made == run.dropped == 0


def test_data_exports_are_built_every_minute_with_no_backfill(launched):
    """D-111: an export asked for is ready within about a minute."""
    schedule = DBOS.get_schedule(data_export_jobs.SCHEDULE_NAME)

    assert schedule is not None
    assert schedule["schedule"] == data_export_jobs.EVERY_MINUTE_CRON == "* * * * *"
    assert schedule["automatic_backfill"] is False


def test_the_export_workflow_runs_through_dbos(launched, monkeypatch):
    runs = []
    monkeypatch.setattr(
        data_export_jobs,
        "run_exports",
        lambda scheduled_at, budget=None: runs.append(scheduled_at),
    )

    data_export_jobs.build_data_exports(SCHEDULED, None)

    assert runs == [SCHEDULED]


def test_an_export_run_with_nothing_asked_builds_nothing(launched):
    run = data_export_jobs.run_exports(SCHEDULED)

    assert run.built == run.failed == run.expired == 0


def test_passkey_resets_are_settled_every_minute_with_no_backfill(launched):
    """D-113: a reset cancelled by a sign-in is told within a minute."""
    schedule = DBOS.get_schedule(passkey_jobs.SCHEDULE_NAME)

    assert schedule is not None
    assert schedule["schedule"] == passkey_jobs.EVERY_MINUTE_CRON == "* * * * *"
    assert schedule["automatic_backfill"] is False


def test_the_passkey_workflow_runs_through_dbos(launched, monkeypatch):
    runs = []
    monkeypatch.setattr(
        passkey_jobs,
        "run_resets",
        lambda scheduled_at, budget=None: runs.append(scheduled_at),
    )

    passkey_jobs.settle_passkey_resets(SCHEDULED, None)

    assert runs == [SCHEDULED]


def test_a_passkey_run_with_nothing_waiting_resets_nothing(launched):
    run = passkey_jobs.run_resets(SCHEDULED)

    assert run.reset == run.cancelled == 0


def test_account_deletions_run_every_15_minutes_with_no_backfill(launched):
    """D-122: an account is erased within 15 minutes of its 30 days ending."""
    schedule = DBOS.get_schedule(account_deletion_jobs.SCHEDULE_NAME)

    assert schedule is not None
    assert (
        schedule["schedule"]
        == account_deletion_jobs.EVERY_15_MINUTES_CRON
        == "*/15 * * * *"
    )
    assert schedule["automatic_backfill"] is False


def test_the_deletion_workflow_runs_through_dbos(launched, monkeypatch):
    runs = []
    monkeypatch.setattr(
        account_deletion_jobs,
        "run_deletions",
        lambda scheduled_at, budget=None: runs.append(scheduled_at),
    )

    account_deletion_jobs.erase_accounts(SCHEDULED, None)

    assert runs == [SCHEDULED]


def test_a_deletion_run_with_nothing_due_erases_nothing(launched):
    run = account_deletion_jobs.run_deletions(SCHEDULED)

    assert run.due == run.erased == run.held == run.waiting_for_export == 0


def test_campaign_alerts_are_sent_every_minute_with_no_backfill(launched):
    """D-130: a creator hears of a fitting campaign within about a minute."""
    schedule = DBOS.get_schedule(alert_jobs.SCHEDULE_NAME)

    assert schedule is not None
    assert schedule["schedule"] == alert_jobs.EVERY_MINUTE_CRON == "* * * * *"
    assert schedule["automatic_backfill"] is False


def test_the_alert_workflow_runs_through_dbos(launched, monkeypatch):
    runs = []
    monkeypatch.setattr(
        alert_jobs,
        "run_sending",
        lambda scheduled_at, budget=None: runs.append(scheduled_at),
    )

    alert_jobs.send_campaign_alerts(SCHEDULED, None)

    assert runs == [SCHEDULED]


def test_connections_are_refreshed_each_morning_with_no_backfill(launched):
    """D-134: 02:30 UTC, 08:00 in Tamil Nadu; a missed day needs no replay."""
    schedule = DBOS.get_schedule(connection_jobs.SCHEDULE_NAME)

    assert schedule is not None
    assert schedule["schedule"] == connection_jobs.DAILY_CRON == "30 2 * * *"
    assert schedule["automatic_backfill"] is False


def test_the_refresh_workflow_runs_through_dbos(launched, monkeypatch):
    runs = []
    monkeypatch.setattr(
        connection_jobs,
        "run_refresh",
        lambda scheduled_at, budget=None: runs.append(scheduled_at),
    )

    connection_jobs.refresh_connections(SCHEDULED, None)

    assert runs == [SCHEDULED]


def test_a_refresh_run_while_switched_off_reads_nothing(launched):
    run = connection_jobs.run_refresh(SCHEDULED)

    assert run.read == run.expired == run.unavailable == 0


def test_direct_offers_are_expired_and_erased_hourly_with_no_backfill(launched):
    """D-189, D-207: hourly, and no backfill: an hour skipped or failed is
    left to the next run that completes, so an expired offer's number and a
    login code older than 24 hours last until that run."""
    schedule = DBOS.get_schedule(direct_offer_jobs.SCHEDULE_NAME)

    assert schedule is not None
    assert schedule["schedule"] == direct_offer_jobs.HOURLY_CRON == "15 * * * *"
    assert schedule["automatic_backfill"] is False


def test_overdue_work_is_approved_hourly_just_after_midnight_in_tamil_nadu(launched):
    """D-244: windows close at midnight IST, 18:30 UTC; the run is at 18:35 UTC."""
    schedule = DBOS.get_schedule(review_clock_jobs.SCHEDULE_NAME)

    assert schedule is not None
    assert schedule["schedule"] == review_clock_jobs.HOURLY_CRON == "35 * * * *"
    assert schedule["automatic_backfill"] is False


def test_the_review_clock_workflow_runs_through_dbos(launched, monkeypatch):
    """And works by the clock, not the scheduled time a replay would repeat."""
    clocks = []
    monkeypatch.setattr(
        review_clock_jobs.review_clock_service,
        "approve_overdue",
        lambda sessions, clock: clocks.append(clock()),
    )
    before = datetime.now(UTC)

    review_clock_jobs.approve_overdue_hourly(SCHEDULED, None)

    [used] = clocks
    assert before <= used <= datetime.now(UTC)


def test_the_direct_offer_workflow_runs_through_dbos(launched, monkeypatch):
    runs = []
    monkeypatch.setattr(
        direct_offer_jobs, "run", lambda scheduled_at: runs.append(scheduled_at)
    )

    direct_offer_jobs.hourly(SCHEDULED, None)

    assert runs == [SCHEDULED]


def test_a_direct_offer_run_with_nothing_due_changes_nothing(launched):
    """Run at a time before anything a test makes (every far-past year the
    purge tests use is after 1950), so no offer has run out or ended 30 days
    before it and no code is 24 hours older than it. The purge is global, so
    a later time could reach other tests' rows (item 149 review 2, finding
    2)."""
    run = direct_offer_jobs.run(NOTHING_DUE)

    assert run.expired == run.deleted == run.codes_deleted == 0


def test_the_rate_report_is_built_each_morning_with_no_backfill(launched):
    """Item 84, D-200: 06:00 in Tamil Nadu; a missed day is the next day's work."""
    schedule = DBOS.get_schedule(rate_report_jobs.SCHEDULE_NAME)

    assert schedule is not None
    assert schedule["schedule"] == rate_report_jobs.DAILY_CRON == "30 0 * * *"
    assert schedule["automatic_backfill"] is False


def test_the_rate_report_workflow_runs_through_dbos(launched, monkeypatch):
    runs = []
    monkeypatch.setattr(
        rate_report_jobs, "run_build", lambda scheduled_at: runs.append(scheduled_at)
    )

    rate_report_jobs.build_rate_report(SCHEDULED, None)

    assert runs == [SCHEDULED]


def test_a_failing_rate_report_run_is_checked_once_not_once_a_try(launched, monkeypatch):
    """The build is tried 3 times; whether a report is overdue is said once,
    after the last try (item 84, D-200)."""
    tries, checks = [], []

    def failing(scheduled_at):
        tries.append(scheduled_at)
        raise RuntimeError("the database went away")

    monkeypatch.setattr(rate_report_jobs, "run_build", failing)
    monkeypatch.setattr(rate_report_jobs, "run_check", checks.append)
    monkeypatch.setattr(
        rate_report_jobs, "SCHEDULE_NAME", f"test-rate-report-{uuid.uuid4().hex}"
    )

    with pytest.raises(Exception):  # noqa: B017 - DBOS's own after the tries
        rate_report_jobs.build_rate_report(SCHEDULED, None)

    assert tries == [SCHEDULED] * 3
    assert checks == [SCHEDULED]


def test_a_rate_report_run_that_builds_is_checked_once(launched, monkeypatch):
    checks = []
    monkeypatch.setattr(rate_report_jobs, "run_build", lambda scheduled_at: None)
    monkeypatch.setattr(rate_report_jobs, "run_check", checks.append)

    rate_report_jobs.build_rate_report(SCHEDULED, None)

    assert checks == [SCHEDULED]


# --- one run at a time, and each run's budget (item 118, D-186) ----------------------

JOBS = [
    # module, the work it runs, its workflow, its budget (None: it calls nobody outside)
    (
        proof_cleaning_jobs,
        "run_cleaning",
        "clean_proof_files",
        EVERY_MINUTE_BUDGET_SECONDS,
    ),
    (proof_reading_jobs, "run_reading", "read_proof_files", EVERY_MINUTE_BUDGET_SECONDS),
    (brief_jobs, "run_drafting", "draft_briefs", EVERY_MINUTE_BUDGET_SECONDS),
    (data_export_jobs, "run_exports", "build_data_exports", EVERY_MINUTE_BUDGET_SECONDS),
    (brand_domain_jobs, "run_checks", "check_brand_domains", EVERY_MINUTE_BUDGET_SECONDS),
    (account_deletion_jobs, "run_deletions", "erase_accounts", LONG_BUDGET_SECONDS),
    (anchor_jobs, "run_checkpoint", "daily_checkpoint", LONG_BUDGET_SECONDS),
    (connection_jobs, "run_refresh", "refresh_connections", LONG_BUDGET_SECONDS),
    (delivery_jobs, "run_sending", "send_alerts", EVERY_MINUTE_BUDGET_SECONDS),
    (rate_report_jobs, "run_build", "build_rate_report", None),
    (direct_offer_jobs, "run", "hourly", None),
    (review_clock_jobs, "run", "approve_overdue_hourly", None),
    (report_clock_jobs, "run_warnings", "warn_about_report_deadlines", None),
    (alert_jobs, "run_sending", "send_campaign_alerts", None),
    (passkey_jobs, "run_resets", "settle_passkey_resets", None),
    (phone_change_jobs, "run_changes", "make_phone_changes", None),
    (return_team_alert_jobs, "run_alerts", "tell_teams", LONG_BUDGET_SECONDS),
]
JOB_IDS = [module.SCHEDULE_NAME for module, *_ in JOBS]


def own_lock_name(monkeypatch, module) -> str:
    """The job's runs lock a name of this test's own, never the real schedule's.

    The real DBOS scheduler runs while `launched`, and other tests or app
    processes on this database may hold a real schedule's lock; a name no
    one else uses keeps this test from waiting on them, or them on it. The
    workflow reads its module's SCHEDULE_NAME when it runs, so it locks this.
    """
    name = f"test-{module.SCHEDULE_NAME}-{uuid.uuid4().hex}"
    monkeypatch.setattr(module, "SCHEDULE_NAME", name)
    return name


def test_every_schedule_is_bounded_here():
    """A schedule added later must join JOBS, or this fails."""
    scheduled = {
        schedule["schedule_name"]
        for module in vars(jobs).values()
        if hasattr(module, "schedules")
        for schedule in module.schedules()
    }

    assert len(scheduled) == 17
    assert scheduled == set(JOB_IDS)


@pytest.mark.parametrize(("module", "work", "workflow", "budget"), JOBS, ids=JOB_IDS)
def test_each_run_is_given_its_budget(
    launched, monkeypatch, module, work, workflow, budget
):
    given = []
    own_lock_name(monkeypatch, module)
    monkeypatch.setattr(module, work, lambda *args: given.append(args))

    getattr(module, workflow)(SCHEDULED, None)

    if module is review_clock_jobs:
        # Works by the real clock, so it is handed no time at all (D-244).
        assert given == [()]
        return
    if module in (proof_cleaning_jobs, delivery_jobs):
        # The same, with their budget: a file is ready when it is ready (D-252),
        # and an alert is sent when it is sent (D-254).
        [budgets] = given
    else:
        [(scheduled_at, *budgets)] = given
        assert scheduled_at == SCHEDULED
    if budget is None:
        assert budgets == []
    else:
        [deadline] = budgets
        assert budget - 5 < deadline.remaining() <= budget


@pytest.mark.parametrize(("module", "work", "workflow", "budget"), JOBS, ids=JOB_IDS)
def test_a_run_while_the_last_is_still_going_does_nothing(
    launched, monkeypatch, module, work, workflow, budget
):
    given = []
    monkeypatch.setattr(module, work, lambda *args: given.append(args))
    name = own_lock_name(monkeypatch, module)

    with one_run_at_a_time(name) as held:
        assert held is True  # the "last run", on a connection of its own
        getattr(module, workflow)(SCHEDULED, None)

    assert given == []
