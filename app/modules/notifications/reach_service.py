"""Can we reach this person outside the app? (E1, D-254)

Told plainly, so nobody learns that alerts were off from a deadline they
missed. "Can" is what the last try showed, never a promise: a push service
taking a message is not proof that a screen showed it, which is why there is
a test to press.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.modules.auth import push_service
from app.modules.auth.models.push_subscription import PushSubscription
from app.modules.notifications import service
from app.modules.notifications.delivery_models import NotificationDelivery
from app.modules.notifications.exceptions import NoAlertsToTest
from app.modules.notifications.models import Notification


@dataclass(frozen=True)
class BrowserReach:
    browser: PushSubscription
    # sent, failed or waiting (still being tried); None before the first.
    last_state: str | None
    last_at: datetime | None

    @property
    def working(self) -> bool:
        """Until a try fails, a browser that is on is taken to work."""
        return self.last_state != "failed"


@dataclass(frozen=True)
class Reach:
    switched_on: bool
    browsers: list[BrowserReach]

    @property
    def reachable(self) -> bool:
        return self.switched_on and any(b.working for b in self.browsers)


def reach_of(db: Session, account_id: uuid.UUID) -> Reach:
    """Each browser that is on, with what became of its last try. Two queries."""
    browsers = push_service.browsers_of(db, account_id)
    last = {
        subscription_id: (state, at)
        for subscription_id, state, at in db.execute(
            select(
                NotificationDelivery.subscription_id,
                NotificationDelivery.state,
                NotificationDelivery.updated_at,
            )
            .join(Notification, Notification.id == NotificationDelivery.notification_id)
            .where(
                NotificationDelivery.subscription_id.in_([b.id for b in browsers]),
                # A browser may have been someone else's: their tries are not
                # this person's to see, nor proof of anything.
                Notification.account_id == account_id,
                # Tried: held or dropped rows say nothing about reaching anyone.
                NotificationDelivery.tries > 0,
                NotificationDelivery.state != "dropped",
            )
            .distinct(NotificationDelivery.subscription_id)
            .order_by(
                NotificationDelivery.subscription_id,
                # One still being tried has failed so far: it never hides
                # how the last one that ended went.
                NotificationDelivery.state == "waiting",
                NotificationDelivery.updated_at.desc(),
                NotificationDelivery.id.desc(),
            )
        )
    }
    return Reach(
        switched_on=settings.web_push_signer() is not None,
        browsers=[BrowserReach(b, *last.get(b.id, (None, None))) for b in browsers],
    )


def send_test(db: Session, account_id: uuid.UUID, now: datetime) -> int:
    """Record a test notice; the sender takes it within a minute. Commits.
    Returns how many browsers it goes to.

    Sent as every alert is, so a test that arrives proves the real thing.
    Raises BrowserAlertsUnavailable while off, NoAlertsToTest with none on.
    """
    push_service.our_signer()
    browsers = push_service.browsers_of(db, account_id)
    if not browsers:
        raise NoAlertsToTest()
    service.record(db, account_id=account_id, notification_type="alert_test", now=now)
    db.commit()
    return len(browsers)
