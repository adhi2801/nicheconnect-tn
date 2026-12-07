"""The daily checkpoint: one root over every deal, stamped from outside (D-060).

Each day's checkpoint is named by its date in Tamil Nadu and covers every
entry recorded before midnight at the start of that date. Its leaves are
each deal's latest seal as of then, in order of deal id:

    leaf = deal memo id (16 bytes) + that deal's latest seal (32 bytes)

The leaves are not stored. The record is append-only, so they can always be
recomputed from it, and a proof recomputes them rather than trusting a copy.

A checkpoint is written before it is stamped. If an authority cannot be
reached, the checkpoint stands unstamped, which is a visible gap, and the
next run tries again for up to `RESTAMP_DAYS` days.

**What reaches a founder** (audit C14; `logger.error` is what Sentry sends,
`app/core/error_tracking.py`). One authority failing once is a warning: the
next run asks again. Three things are errors, each naming only a date and
authorities:

- `checkpoint.unstamped`: neither authority stamped today's checkpoint, so
  something on our side (the network, the clock) is likely wrong;
- `checkpoint.stamp_gap_permanent`: the last day a checkpoint can be stamped
  passed with an authority still missing, so the gap is now for good;
- `checkpoint.mismatch`: a checkpoint the run looks at no longer matches
  the record. Each run re-checks every checkpoint in the window, as a
  Certificate Transparency monitor re-checks a log (RFC 9162 section 8.2),
  so a rewrite is found by us within a day, not only when a party asks for
  a proof.
"""

import logging
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import IST, india_date
from app.core.deadline import Deadline
from app.core.job_runs import within_budget
from app.modules.deal_memo import merkle, timestamp_authority
from app.modules.deal_memo.anchor_models import DealRecordCheckpoint, DealRecordTimestamp
from app.modules.deal_memo.exceptions import RecordDoesNotMatchCheckpoint
from app.modules.deal_memo.record_models import DealRecordEntry
from app.modules.deal_memo.timestamp_authority import (
    MAX_CLOCK_SKEW,
    ClockDisagrees,
    Stamp,
    TimestampFailed,
)

logger = logging.getLogger(__name__)

# How far back a missing stamp is retried. After that the gap is permanent,
# and is shown as such rather than filled in late.
RESTAMP_DAYS = 7


class Authority(Protocol):
    name: str

    def stamp(self, fingerprint: bytes) -> Stamp: ...


def covers_until(day: date) -> datetime:
    """Midnight in Tamil Nadu at the start of `day`."""
    return datetime.combine(day, time(0, 0), tzinfo=IST)


def leaf(memo_id: uuid.UUID, seal: bytes) -> bytes:
    return memo_id.bytes + seal


def leaves_at(db: Session, cutoff: datetime) -> list[tuple[uuid.UUID, bytes]]:
    """Each deal's latest seal recorded before `cutoff`, in order of deal id."""
    rows = db.execute(
        select(DealRecordEntry.deal_memo_id, DealRecordEntry.entry_hash)
        .where(DealRecordEntry.recorded_at < cutoff)
        .distinct(DealRecordEntry.deal_memo_id)
        .order_by(DealRecordEntry.deal_memo_id, DealRecordEntry.sequence.desc())
    ).all()
    # Sorted by the id's bytes, which is how the leaf is written, so the
    # order never depends on how a database compares UUIDs.
    return sorted(((memo_id, seal) for memo_id, seal in rows), key=lambda r: r[0].bytes)


def checkpoint_for(db: Session, day: date) -> DealRecordCheckpoint | None:
    return db.scalars(
        select(DealRecordCheckpoint).where(
            DealRecordCheckpoint.covers_until == covers_until(day)
        )
    ).first()


def create_checkpoint(db: Session, day: date) -> DealRecordCheckpoint:
    """The checkpoint for `day`, written once; later calls return it."""
    existing = checkpoint_for(db, day)
    if existing is not None:
        return existing
    leaves = [leaf(m, s) for m, s in leaves_at(db, covers_until(day))]
    row = DealRecordCheckpoint(
        covers_until=covers_until(day),
        leaf_count=len(leaves),
        merkle_root=merkle.root(leaves),
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        # Another run wrote it first. Its root is the same by construction.
        db.rollback()
        found = checkpoint_for(db, day)
        if found is None:
            raise
        return found
    return row


def token_signs(token: bytes, fingerprint: bytes) -> bool:
    """Whether a stored token still signs `fingerprint`, checked offline
    against the authorities' certificates; no call leaves the server."""
    try:
        timestamp_authority.verify(token, fingerprint, nonce=None)
    except TimestampFailed:
        return False
    return True


def matches_record(db: Session, checkpoint: DealRecordCheckpoint) -> bool:
    """Whether the record as it stands still gives the checkpoint's root,
    and every kept stamp still signs that root.

    The leaves are recomputed, never read from a copy. The stamps are checked
    too, because whoever could rewrite the record past its append-only guard
    could rewrite the stored root to match; only the signed stamps are out of
    our reach (RFC 9162 section 8.2: a monitor checks the signed tree head).
    False means history was rewritten or backdated; `run_daily` reports it.
    """
    leaves = [leaf(m, s) for m, s in leaves_at(db, checkpoint.covers_until)]
    if merkle.root(leaves) != checkpoint.merkle_root:
        return False
    tokens = db.scalars(
        select(DealRecordTimestamp.token).where(
            DealRecordTimestamp.checkpoint_id == checkpoint.id
        )
    ).all()
    return all(token_signs(token, checkpoint.merkle_root) for token in tokens)


def stamped_by(db: Session, checkpoint: DealRecordCheckpoint) -> set[str]:
    """The authorities whose stamp on `checkpoint` is kept."""
    return set(
        db.scalars(
            select(DealRecordTimestamp.authority).where(
                DealRecordTimestamp.checkpoint_id == checkpoint.id
            )
        ).all()
    )


def stamp_checkpoint(
    db: Session,
    checkpoint: DealRecordCheckpoint,
    authorities: Iterable[Authority],
    *,
    done: set[str] | None = None,
) -> list[str]:
    """Ask each authority that has not stamped it yet. Returns those that did.

    `done`, when the caller has just read it, saves reading it again.
    """
    if done is None:
        done = stamped_by(db, checkpoint)
    fresh: list[tuple[str, Stamp]] = []
    held: list[tuple[str, Stamp, ClockDisagrees]] = []
    for authority in authorities:
        if authority.name in done:
            continue
        try:
            stamp = authority.stamp(checkpoint.merkle_root)
        except ClockDisagrees as exc:
            held.append((authority.name, exc.stamp, exc))
            continue
        except TimestampFailed as exc:
            # Only the authority and the reason: there is nothing personal here.
            logger.warning(
                "checkpoint.stamp_failed authority=%s reason=%s", authority.name, exc
            )
            continue
        fresh.append((authority.name, stamp))
    # A stamp far from our clock is kept when another authority's signed time
    # agrees with it: two outside clocks agreeing outweigh ours, which plays no
    # part in what a verifier checks. Alone, or disagreeing with every other,
    # it is refused (D-217, option B).
    times = [stamp.signed_at for _, stamp in fresh] + [s.signed_at for _, s, _ in held]
    for name, stamp, refused in held:
        agreeing = sum(abs(t - stamp.signed_at) <= MAX_CLOCK_SKEW for t in times) - 1
        if agreeing:
            fresh.append((name, stamp))
        else:
            logger.warning(
                "checkpoint.stamp_failed authority=%s reason=%s", name, refused
            )
    if (
        held
        and len(fresh) >= 2
        and all(any(name == h for h, _, _ in held) for name, _ in fresh)
    ):
        logger.error("clock.ours_off authorities=%s", ",".join(name for name, _ in fresh))
    stamped = []
    for name, stamp in fresh:
        db.add(
            DealRecordTimestamp(
                checkpoint_id=checkpoint.id,
                authority=name,
                token=stamp.token,
                signed_at=stamp.signed_at,
            )
        )
        db.commit()
        stamped.append(name)
    return stamped


@dataclass(frozen=True)
class DailyRun:
    checkpoint_day: date
    leaf_count: int
    stamped: dict[date, list[str]]


def run_daily(
    db: Session,
    now: datetime,
    authorities: Sequence[Authority],
    *,
    budget: Deadline | None = None,
) -> DailyRun:
    """Today's checkpoint, and any missing stamps from the last few days.

    The checkpoint is always made; once `budget` is spent no further day is
    stamped (item 118, D-186), and the next day's run asks again. Today comes
    first, so a spent budget never costs today's stamp or its alert; then the
    window, oldest first, its last chance before the newer days.
    """
    today = india_date(now)
    checkpoint = create_checkpoint(db, today)
    stamped: dict[date, list[str]] = {}
    rewritten: list[date] = []
    # Days before the first checkpoint ever made never had one to miss.
    first = db.scalar(select(func.min(DealRecordCheckpoint.covers_until)))
    order = [0, *range(RESTAMP_DAYS, 0, -1)]
    for back in within_budget(order, budget, "deal_record.stamp"):
        day = today - timedelta(days=back)
        row = checkpoint if back == 0 else checkpoint_for(db, day)
        if row is None:
            # A day the run never reached (it failed, or was skipped): no
            # fingerprint exists for it, so nothing can ever be stamped.
            if first is not None and covers_until(day) > first:
                logger.error("checkpoint.missing day=%s", day.isoformat())
            continue
        if back > 0 and not matches_record(db, row):
            # Today's was computed a moment ago; the older ones are re-checked.
            rewritten.append(day)
        before = stamped_by(db, row)
        got = stamp_checkpoint(db, row, authorities, done=before)
        if got:
            stamped[day] = got
        if back in (0, RESTAMP_DAYS):
            _alert_on_gaps(day, before | set(got), authorities, last_chance=back > 0)
    if rewritten:
        # One backdated entry breaks every later checkpoint in the window:
        # reported once, naming the oldest day it shows in.
        logger.error(
            "checkpoint.mismatch day=%s days=%d",
            min(rewritten).isoformat(),
            len(rewritten),
        )
    return DailyRun(
        checkpoint_day=today, leaf_count=checkpoint.leaf_count, stamped=stamped
    )


def _alert_on_gaps(
    day: date,
    have: set[str],
    authorities: Sequence[Authority],
    *,
    last_chance: bool,
) -> None:
    """An error when a gap needs a person: today's checkpoint with no stamp
    at all, or the window's oldest still missing an authority for good."""
    missing = sorted(a.name for a in authorities if a.name not in have)
    if last_chance and missing:
        logger.error(
            "checkpoint.stamp_gap_permanent day=%s missing=%s",
            day.isoformat(),
            ",".join(missing),
        )
    elif not last_chance and not have:
        logger.error("checkpoint.unstamped day=%s", day.isoformat())


# --- a deal's proof ------------------------------------------------------------


@dataclass(frozen=True)
class Proof:
    checkpoint: DealRecordCheckpoint
    leaf_index: int
    seal: bytes
    audit_path: list[bytes]
    timestamps: list[DealRecordTimestamp]


class NotInCheckpoint(LookupError):
    """The deal had no entries before that checkpoint's cut-off."""


def latest_checkpoint_with(
    db: Session, memo_id: uuid.UUID
) -> DealRecordCheckpoint | None:
    """The newest checkpoint whose cut-off falls after the deal's first entry."""
    first = db.scalar(
        select(DealRecordEntry.recorded_at)
        .where(DealRecordEntry.deal_memo_id == memo_id)
        .order_by(DealRecordEntry.sequence)
        .limit(1)
    )
    if first is None:
        return None
    return db.scalars(
        select(DealRecordCheckpoint)
        .where(DealRecordCheckpoint.covers_until > first)
        .order_by(DealRecordCheckpoint.covers_until.desc())
        .limit(1)
    ).first()


def proof_for(db: Session, memo_id: uuid.UUID, checkpoint: DealRecordCheckpoint) -> Proof:
    """This deal's place in the checkpoint, and the path from it to the root.

    Recomputes the leaves and checks they still give the stored root, so a
    proof is never issued against a record that no longer matches.
    """
    rows = leaves_at(db, checkpoint.covers_until)
    ids = [m for m, _ in rows]
    if memo_id not in ids:
        raise NotInCheckpoint()
    leaves = [leaf(m, s) for m, s in rows]
    if merkle.root(leaves) != checkpoint.merkle_root:
        # Never expected: it means history was rewritten or backdated. The
        # log line names only the checkpoint, and the caller is told plainly.
        logger.error(
            "checkpoint.mismatch covers_until=%s", checkpoint.covers_until.isoformat()
        )
        raise RecordDoesNotMatchCheckpoint()
    index = ids.index(memo_id)
    timestamps = list(
        db.scalars(
            select(DealRecordTimestamp)
            .where(DealRecordTimestamp.checkpoint_id == checkpoint.id)
            .order_by(DealRecordTimestamp.authority)
        ).all()
    )
    return Proof(
        checkpoint=checkpoint,
        leaf_index=index,
        seal=rows[index][1],
        audit_path=merkle.audit_path(index, leaves),
        timestamps=timestamps,
    )
