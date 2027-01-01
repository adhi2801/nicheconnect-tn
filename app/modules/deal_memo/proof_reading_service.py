"""Reading cleaned proof files, checking what they say, sealing it (D-070).

Layer 1 reads (`proof_reader`); this module runs layers 2 and 3: the checks
against facts we already hold, and the seal in the deal record. The checks
are plain rules, no AI:

- **The handle matches** the creator's linked channel on that platform.
- **The post date falls inside the deal**: on or after the day the memo was
  accepted, and not after today (in Tamil Nadu).
- **The numbers agree with each other**: likes, comments, saves, shares and
  reach never above views, reach never above impressions on Instagram, allowing for the
  rounding of a count shown shortened (12.3K).
- **What the creator claimed** about that channel (followers, average views)
  is copied in beside the reading, so a later profile edit cannot change the
  comparison.

A check with nothing to compare against is left empty, never passed.

**No network call inside a transaction** (database.md section 7). A file is
claimed with a Postgres advisory lock, held on a connection of its own for
the whole read, so it is never tied to a pooled connection somebody else
may get. The screenshot is fetched and read with no transaction open; the
result and its seal are then written in one short transaction. Two runs
that overlap never read the same file twice.

A failed reading is retried (an unreachable API, a cut-off answer) up to
three times, a quarter of an hour apart; a refusal or an answer out of shape
is final. Readings stop at the daily limit in settings, a ceiling on the
bill.
"""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from functools import partial
from urllib.parse import urlparse

from sqlalchemy import ColumnElement, and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.core.clock import india_date
from app.core.config import settings
from app.core.deadline import Deadline
from app.core.job_runs import on_its_own, within_budget
from app.core.storage import FileStore, ObjectTooLarge, storage_failures
from app.modules.campaigns.models import Application
from app.modules.deal_memo import record_service as record
from app.modules.deal_memo.exceptions import (
    ProofReadingAlreadyMarked,
    ProofReadingNotFound,
    ProofReadingNotMarkable,
)
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.proof_models import DeliverableProof, ProofFile
from app.modules.deal_memo.proof_reader import PROMPT_VERSION, Reading, ScreenshotReader
from app.modules.deal_memo.proof_reading_models import ProofFileReading
from app.modules.profiles.models import CreatorChannel

logger = logging.getLogger(__name__)

# Screenshots read per run. A run starts every minute; a reading takes
# seconds, so five keep a run near a minute even when the API is slow.
PER_RUN = 5
# Files looked at per run, to find PER_RUN to read. A file whose clean copy
# storage refuses or cannot give now is passed over without a reading, so it
# stays first in line; looking further than PER_RUN keeps five such files
# from holding every other proof back (review of item 118, 18 November
# 2026). A refusal costs one quick request; a slow store is held by the run's
# budget. More than this many stuck at once would starve the rest again
# (D-186 point 14 names it).
CANDIDATES_PER_RUN = 50
MAX_ATTEMPTS = 3
RETRY_AFTER = timedelta(minutes=15)
RETRYABLE = ("api_error", "max_tokens")
# The clean copy is at most 4096 px on its long side (D-065); this is far
# above any such image, and only stops a runaway read.
MAX_CLEAN_BYTES = 40_000_000
# The first half of every advisory lock this module takes, so its locks can
# never collide with another module's.
LOCK_NAMESPACE = 70_070

READ = "read"
NO_NUMBERS = "no_numbers"
FAILED = "failed"
SKIPPED = "skipped"


@dataclass(frozen=True)
class Checks:
    handle_matches: bool | None
    date_within_deal: bool | None
    numbers_consistent: bool | None
    stated_followers: int | None
    stated_average_views: int | None


@dataclass(frozen=True)
class ReadingRun:
    read: int
    no_numbers: int
    failed: int
    skipped: int
    stopped_at_limit: bool


def handle_from_profile_url(platform: str, url: str) -> str | None:
    """The handle in a channel link, when the link names one.

    instagram.com/priya.eats and youtube.com/@priya.eats do; a YouTube
    /channel/ or /c/ link does not, and then there is nothing to compare.
    """
    segments = [part for part in urlparse(url).path.split("/") if part]
    if not segments:
        return None
    first = segments[0].lower()
    if platform == "instagram":
        return first
    if platform == "youtube" and first.startswith("@") and len(first) > 1:
        return first[1:]
    return None


def _rounded_by(number: int) -> int:
    """How far the true count may be from one shown shortened.

    12.3K may stand for anything up to 12,399, or from 12,250 if the app
    rounds; the last figure shown is one unit of this. Below a lakh that is
    never more than a thousand (10K); from there 1L and 100K look the same once
    read, so the widest is allowed.
    """
    unit = 1
    while number and number % (unit * 10) == 0:
        unit *= 10
    return min(unit, 1_000) if number < 100_000 else unit


def numbers_agree(
    numbers: dict[str, int],
    abbreviated: Sequence[str] = (),
    platform: str | None = None,
) -> bool | None:
    """Whether the counts are possible together; None with no pair to compare.

    A count shown shortened is given the benefit of its rounding: 12,345
    reached beside 12.3K views is no contradiction, and a wrong accusation is
    worse than a miss.

    Reach is held against impressions on Instagram only. YouTube counts an
    impression where it shows a thumbnail itself, never on other sites or apps
    (YouTube Help, "Check your YouTube thumbnail impressions", 1 January 2027),
    so people sent from a WhatsApp link are viewers with no impression.
    """
    pairs = [
        (small, big)
        for small, big in (
            ("likes", "views"),
            ("comments", "views"),
            ("saves", "views"),
            ("shares", "views"),
            ("reach", "views"),
            ("reach", "impressions"),
        )
        if small in numbers
        and big in numbers
        and (big != "impressions" or platform == "instagram")
    ]
    if not pairs:
        return None
    spare = {
        metric: _rounded_by(numbers[metric]) if metric in abbreviated else 0
        for metric in numbers
    }
    return all(
        numbers[small] - spare[small] <= numbers[big] + spare[big] for small, big in pairs
    )


def check_reading(
    reading: Reading, memo: DealMemo, channel: CreatorChannel | None, today: date
) -> Checks:
    """Layer 2: what the reading says, against what we hold."""
    channel_handle = (
        handle_from_profile_url(channel.platform, channel.profile_url)
        if channel
        else None
    )
    handle_matches = (
        reading.handle == channel_handle if reading.handle and channel_handle else None
    )
    date_within_deal = None
    if reading.post_date and memo.accepted_at:
        accepted_on = india_date(memo.accepted_at)
        date_within_deal = accepted_on <= reading.post_date <= today
    return Checks(
        handle_matches=handle_matches,
        date_within_deal=date_within_deal,
        numbers_consistent=numbers_agree(
            reading.numbers or {}, reading.abbreviated, reading.platform
        ),
        stated_followers=channel.followers if channel else None,
        stated_average_views=channel.average_views if channel else None,
    )


def creator_channel(
    db: Session, memo: DealMemo, platform: str | None
) -> CreatorChannel | None:
    if platform not in ("instagram", "youtube"):
        return None
    return db.scalars(
        select(CreatorChannel)
        .join(Application, Application.creator_id == CreatorChannel.creator_id)
        .where(Application.id == memo.application_id, CreatorChannel.platform == platform)
    ).first()


def due(now: datetime) -> ColumnElement[bool]:
    """Cleaned proof files never read, or whose last reading failed and may be retried.

    Only a proof's files: a draft's images (item 27, piece 2) show what will be
    posted, not what a post achieved, so there are no results to read.
    """
    return and_(
        ProofFile.status == "cleaned",
        ProofFile.proof_id.is_not(None),
        or_(
            ProofFileReading.id.is_(None),
            and_(
                ProofFileReading.status == "failed",
                ProofFileReading.failure.in_(RETRYABLE),
                ProofFileReading.attempts < MAX_ATTEMPTS,
                ProofFileReading.read_at <= now - RETRY_AFTER,
            ),
        ),
    )


def readings_in_last_day(db: Session, now: datetime) -> int:
    """Tries, not files, of those that reached the model: each of them is paid for.

    A file whose last try got no answer counts once, or an outage would spend the
    day's allowance on calls that are usually not charged for. All of a file's tries count on
    the day of its last. A try may be up to three calls (`core.claude_calls`).
    """
    tries = case((ProofFileReading.input_tokens > 0, ProofFileReading.attempts), else_=1)
    count = db.scalar(
        select(func.sum(tries)).where(ProofFileReading.read_at > now - timedelta(days=1))
    )
    return int(count or 0)


def save_reading(db: Session, file_id: uuid.UUID, reading: Reading, now: datetime) -> str:
    """Write one reading and, unless it failed, seal it. Commits."""
    file = db.scalars(
        select(ProofFile)
        .outerjoin(ProofFileReading, ProofFileReading.proof_file_id == ProofFile.id)
        .where(ProofFile.id == file_id, due(now))
        .with_for_update(of=ProofFile)
    ).first()
    if file is None:
        # Read by someone else meanwhile, or no longer due.
        db.rollback()
        return SKIPPED
    memo = db.get(DealMemo, file.deal_memo_id)
    if memo is None:  # pragma: no cover - RESTRICT makes this impossible
        raise RuntimeError(f"proof file {file.id} has no deal memo")
    checks = check_reading(
        reading, memo, creator_channel(db, memo, reading.platform), india_date(now)
    )
    row = db.scalars(
        select(ProofFileReading).where(ProofFileReading.proof_file_id == file.id)
    ).first()
    if row is None:
        row = ProofFileReading(proof_file_id=file.id, attempts=1)
        db.add(row)
    else:
        row.attempts += 1
    numbers = reading.numbers or {}
    row.status = reading.status
    row.failure = reading.failure
    row.model = reading.model
    row.prompt_version = reading.prompt_version
    row.platform = reading.platform
    row.handle = reading.handle
    row.post_date = reading.post_date
    for metric in (
        "views",
        "reach",
        "impressions",
        "likes",
        "comments",
        "saves",
        "shares",
    ):
        setattr(row, metric, numbers.get(metric))
    row.abbreviated = list(reading.abbreviated)
    row.handle_matches = checks.handle_matches
    row.date_within_deal = checks.date_within_deal
    row.numbers_consistent = checks.numbers_consistent
    row.stated_followers = checks.stated_followers
    row.stated_average_views = checks.stated_average_views
    row.input_tokens = reading.input_tokens
    row.output_tokens = reading.output_tokens
    row.read_at = now
    row.updated_at = now
    if reading.status != FAILED:
        record.append(
            db,
            memo,
            kind="proof_results_read",
            actor_role="system",
            now=now,
            facts={
                "file_id": str(file.id),
                "proof_id": str(file.proof_id),
                # The copy that was read: the one the brand sees (D-066).
                "clean_sha256": file.clean_sha256,
                "status": reading.status,
                "model": reading.model,
                "prompt_version": reading.prompt_version,
                "platform": reading.platform,
                "handle": reading.handle,
                "post_date": reading.post_date.isoformat() if reading.post_date else None,
                "numbers": numbers,
                "abbreviated": list(reading.abbreviated),
                "checks": {
                    "handle_matches": checks.handle_matches,
                    "date_within_deal": checks.date_within_deal,
                    "numbers_consistent": checks.numbers_consistent,
                    "stated_followers": checks.stated_followers,
                    "stated_average_views": checks.stated_average_views,
                },
            },
        )
    db.commit()
    return reading.status


def _read_and_save(
    db: Session,
    reader: ScreenshotReader,
    file_id: uuid.UUID,
    image: bytes,
    content_type: str,
    now: datetime,
) -> str:
    """Every call that may be paid for is counted, whatever goes wrong after it, so
    a file is tried three times, not at every run."""
    nothing = Reading(
        status="failed",
        model="unknown",
        prompt_version=PROMPT_VERSION,
        failure="api_error",
    )
    try:
        reading = reader.read(image, content_type)
        nothing = replace(
            nothing,
            model=reading.model,
            input_tokens=reading.input_tokens,
            output_tokens=reading.output_tokens,
        )
        return save_reading(db, file_id, reading, now)
    except Exception:
        db.rollback()
        save_reading(db, file_id, nothing, now)
        raise


def read_one(
    db: Session,
    store: FileStore,
    reader: ScreenshotReader,
    file_id: uuid.UUID,
    now: datetime,
) -> str:
    """Claim, read, check and seal one file. Returns what happened."""
    lock_key = func.hashtext(str(file_id))
    with db.get_bind().engine.connect() as lock:
        claimed = lock.scalar(select(func.pg_try_advisory_lock(LOCK_NAMESPACE, lock_key)))
        lock.commit()
        if not claimed:
            return SKIPPED
        try:
            file = db.scalars(
                select(ProofFile)
                .outerjoin(
                    ProofFileReading, ProofFileReading.proof_file_id == ProofFile.id
                )
                .where(ProofFile.id == file_id, due(now))
            ).first()
            if file is None or file.clean_key is None:
                db.rollback()
                return SKIPPED
            clean_key, content_type = file.clean_key, file.content_type
            # Nothing held open while storage and the API are called.
            db.rollback()
            try:
                image = store.read(clean_key, max_bytes=MAX_CLEAN_BYTES)
            except KeyError, ObjectTooLarge:
                logger.warning("proof file %s: its clean copy cannot be read", file_id)
                return SKIPPED
            except storage_failures() as error:
                # Storage too slow, unreachable or refusing this time: still
                # due, so the next run tries, and the rest are read now. Its
                # type only: a message could carry the key (backend.md 9).
                logger.warning(
                    "proof file %s: its clean copy could not be read now (%s)",
                    file_id,
                    type(error).__name__,
                )
                return SKIPPED
            return _read_and_save(db, reader, file_id, image, content_type, now)
        finally:
            try:
                db.rollback()  # Whatever failed; nothing once it is saved.
            finally:
                lock.execute(select(func.pg_advisory_unlock(LOCK_NAMESPACE, lock_key)))
                lock.commit()


def read_due(
    db: Session,
    store: FileStore,
    reader: ScreenshotReader | None,
    now: datetime,
    *,
    limit: int = PER_RUN,
    budget: Deadline | None = None,
) -> ReadingRun:
    """One run: up to `limit` of the oldest due files read, up to the daily limit.

    With reading switched off (no reader) nothing happens at all. Up to
    CANDIDATES_PER_RUN due files are looked at, oldest first, until `limit`
    of them have been given to the reader: one storage cannot give now is
    passed over and does not count. Once `budget` is spent no further file
    is started (item 118, D-186); the rest stay due for the next run.
    """
    if reader is None:
        return ReadingRun(
            read=0, no_numbers=0, failed=0, skipped=0, stopped_at_limit=False
        )
    allowance = settings.proof_reading_daily_limit - readings_in_last_day(db, now)
    if allowance <= 0:
        db.rollback()
        logger.warning("proof reading stopped: the daily limit is reached")
        return ReadingRun(
            read=0, no_numbers=0, failed=0, skipped=0, stopped_at_limit=True
        )
    queue = list(
        db.scalars(
            select(ProofFile.id)
            .outerjoin(ProofFileReading, ProofFileReading.proof_file_id == ProofFile.id)
            .where(due(now))
            .order_by(ProofFile.cleaned_at, ProofFile.id)
            .limit(CANDIDATES_PER_RUN)
        ).all()
    )
    db.rollback()
    to_read = min(limit, allowance)
    outcomes: list[str] = []
    for file_id in within_budget(queue, budget, "proof_files.read"):
        outcomes.append(
            on_its_own(
                "proof_reading",
                file_id,
                partial(read_one, db, store, reader, file_id, now),
                FAILED,
            )
        )
        if len(outcomes) - outcomes.count(SKIPPED) >= to_read:
            break
    return ReadingRun(
        read=outcomes.count(READ),
        no_numbers=outcomes.count(NO_NUMBERS),
        failed=outcomes.count(FAILED),
        skipped=outcomes.count(SKIPPED),
        stopped_at_limit=False,
    )


# --- showing readings, and the creator's mark (step 5) -------------------------------------


def views_against_stated(row: ProofFileReading) -> float | None:
    """Views read, or reach when no views were shown, over the creator's own
    stated average views at the time of reading. None with nothing to compare.

    1.0 is exactly what they claim; 0.1 is a tenth of it; 9.0 is nine times.
    """
    observed = row.views if row.views is not None else row.reach
    if observed is None or not row.stated_average_views:
        return None
    return round(observed / row.stated_average_views, 2)


def shown_readings(
    db: Session, file_ids: list[uuid.UUID]
) -> dict[uuid.UUID, ProofFileReading]:
    """The readings to show for these files, in one query.

    A failed reading is not shown: to both sides that file is simply not read
    yet, and it may still be retried.
    """
    if not file_ids:
        return {}
    rows = db.scalars(
        select(ProofFileReading).where(
            ProofFileReading.proof_file_id.in_(file_ids),
            ProofFileReading.status != FAILED,
        )
    ).all()
    return {row.proof_file_id: row for row in rows}


def mark_misread(
    db: Session,
    proof: DeliverableProof,
    file_id: uuid.UUID,
    note: str,
    now: datetime,
) -> ProofFileReading:
    """The creator says this reading is wrong. Kept beside it, never instead.

    Once per reading, and only on numbers that were read. Commits.
    """
    row = db.scalars(
        select(ProofFileReading)
        .join(ProofFile, ProofFile.id == ProofFileReading.proof_file_id)
        .where(
            ProofFile.id == file_id,
            ProofFile.proof_id == proof.id,
            ProofFileReading.status != FAILED,
        )
        .with_for_update(of=ProofFileReading)
    ).first()
    if row is None:
        raise ProofReadingNotFound()
    if row.status != READ:
        raise ProofReadingNotMarkable()
    if row.creator_marked_at is not None:
        raise ProofReadingAlreadyMarked()
    row.creator_marked_at = now
    row.creator_note = note
    row.updated_at = now
    db.commit()
    db.refresh(row)
    return row
