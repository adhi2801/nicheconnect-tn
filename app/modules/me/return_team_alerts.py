"""Telling a brand's team that a member's sign-in is in question (AU1).

Someone new may be holding a team member's number, or the owner's. Their
sign-in reaches nothing of the brand's, but those who run it should hear, ask
the person another way, and remove them if it wasn't them. `auth` may not
reach `notifications` (backend.md section 1), so it leaves a row when it
limits a sign-in and this records the notices.

- **Told:** the owner and every live admin, never the person themselves. For
  an owner, the admins.
- **Settled first, nobody is told:** a return closed by a proof before its row
  was read was the person after all; one a later stranger replaced has a row of
  its own. One only ended, or left behind by a new number, proved nothing, so
  the team still hears.
- **Once each:** a row is taken, told and marked in one transaction, and a row
  another run holds is passed over.
"""

import uuid
from collections.abc import Callable, Collection
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, aliased

from app.core.deadline import Deadline
from app.core.job_runs import on_its_own
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import AccountReturn, AccountReturnAlert
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.brand_team import BrandMember
from app.modules.notifications import service as notifications

# The brand's owner, beside the admins' accounts.
Owner = aliased(Account)
Notice = tuple[uuid.UUID, dict[str, Any]]
# Open, or closed with nobody proving whose sign-in it was.
STILL_IN_QUESTION = (None, "ended", "moved")


@dataclass(frozen=True)
class TeamAlertRun:
    told: int = 0
    settled: int = 0


def tell_teams(
    open_session: Callable[[], AbstractContextManager[Session]],
    now: datetime,
    budget: Deadline | None = None,
) -> TeamAlertRun:
    """Every waiting row, oldest first, each in a transaction of its own."""
    outcomes = for_each(open_session, "team", _tell_team, now, budget)
    return TeamAlertRun(outcomes.count("told"), outcomes.count("settled"))


def _tell_team(
    db: Session, alert: AccountReturnAlert, found: AccountReturn, now: datetime
) -> str:
    if found.closed_by not in STILL_IN_QUESTION:
        db.delete(alert)
        db.commit()
        return "settled"
    notifications.record_many(
        db,
        notification_type="team_sign_in_unusual",
        now=now,
        to=_notices(db, found.account_id),
    )
    alert.sent_at = now
    alert.updated_at = now
    db.commit()
    return "told"


def for_each(
    open_session: Callable[[], AbstractContextManager[Session]],
    channel: str,
    tell: Callable[[Session, AccountReturnAlert, AccountReturn, datetime], str],
    now: datetime,
    budget: Deadline | None,
) -> list[str]:
    """What `tell` answered for every row waiting on a channel. One that fails is
    left for the next run, and passed over in this one."""
    outcomes: list[str] = []
    failed: list[uuid.UUID] = []
    while budget is None or not budget.expired():
        with open_session() as db:
            taken = take_one(db, channel, now, failed)
            if taken is None:
                break
            alert_id = taken[0].id
            outcome = on_its_own(
                f"{channel}_sign_in_alert", alert_id, partial(tell, db, *taken, now), None
            )
            if outcome is None:
                db.rollback()
                failed.append(alert_id)
            else:
                outcomes.append(outcome)
    return outcomes


def take_one(
    db: Session, channel: str, now: datetime, failed: Collection[uuid.UUID] = ()
) -> tuple[AccountReturnAlert, AccountReturn] | None:
    """The next row waiting on a channel, held from any other run, but for those
    that failed in this one."""
    waiting = (
        AccountReturnAlert.channel == channel,
        AccountReturnAlert.sent_at.is_(None),
        AccountReturnAlert.failed_at.is_(None),
        AccountReturnAlert.due_at <= now,
    )
    passed_over: list[uuid.UUID] = list(failed)
    while True:
        # The account first: a notice needs it, and deleting the account takes
        # it first and this row after. One statement locking both could take
        # the row, find the account busy, and keep the row all the same.
        alert_id = db.scalars(
            select(AccountReturnAlert.id)
            .join(AccountReturn, AccountReturn.id == AccountReturnAlert.return_id)
            .join(Account, Account.id == AccountReturn.account_id)
            .where(*waiting, AccountReturnAlert.id.not_in(passed_over))
            .order_by(AccountReturnAlert.due_at, AccountReturnAlert.id)
            .limit(1)
            .with_for_update(of=Account, key_share=True, skip_locked=True)
        ).first()
        if alert_id is None:
            return None
        alert = db.scalars(
            select(AccountReturnAlert)
            .where(AccountReturnAlert.id == alert_id, *waiting)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        ).first()
        if alert is not None:
            return alert, db.get_one(AccountReturn, alert.return_id)
        passed_over.append(alert_id)  # sent, or held, by another run


def _notices(db: Session, about: uuid.UUID) -> list[Notice]:
    """One for each person who runs a brand with `about`, for each brand."""
    theirs = db.execute(
        select(
            Brand,
            BrandMember.id,
            and_(Owner.suspended_at.is_(None), Owner.deleted_at.is_(None)),
        )
        .join(Owner, Owner.id == Brand.account_id)
        .outerjoin(
            BrandMember,
            and_(
                BrandMember.brand_id == Brand.id,
                BrandMember.account_id == about,
                BrandMember.removed_at.is_(None),
            ),
        )
        .where(or_(Brand.account_id == about, BrandMember.id.is_not(None)))
        .order_by(Brand.id)
    ).all()
    details: dict[uuid.UUID, dict[str, Any]] = {}
    hearing: list[tuple[uuid.UUID, uuid.UUID]] = []  # brand, account
    for brand, member_id, owner_stands in theirs:
        details[brand.id] = {
            "for_brand_id": str(brand.id),
            "for_brand_name": brand.name,
            "whose": "owner" if member_id is None else "member",
        }
        if member_id is not None:
            details[brand.id][notifications.UNUSUAL_MEMBER] = str(member_id)
            if owner_stands:
                hearing.append((brand.id, brand.account_id))
    admins = db.execute(
        select(BrandMember.brand_id, BrandMember.account_id)
        .join(Account, Account.id == BrandMember.account_id)
        .where(
            BrandMember.brand_id.in_(details),
            BrandMember.role == "admin",
            BrandMember.removed_at.is_(None),
            BrandMember.account_id != about,
            # A suspended or departed member acts for nobody, so hears nothing.
            Account.suspended_at.is_(None),
            Account.deleted_at.is_(None),
        )
        .order_by(BrandMember.brand_id, BrandMember.id)
    ).all()
    hearing += [(brand_id, account_id) for brand_id, account_id in admins]
    return [(account_id, details[brand_id]) for brand_id, account_id in hearing]
