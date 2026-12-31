"""One code sent twice at once is used once (AU1). Real committed connections."""

import threading
import time
import uuid
from datetime import timedelta

from sqlalchemy import delete, select

from app.db.session import SessionLocal
from app.modules.auth import recovery_codes, return_service, return_trust, service
from app.modules.auth.exceptions import (
    RecoveryCodeInvalid,
    RecoveryCodeNotNeeded,
    SessionNotFound,
)
from app.modules.auth.models.account import Account
from app.modules.auth.models.recovery_code import RecoveryCode
from app.modules.notifications.models import Notification
from tests.modules.conftest import CONCURRENCY_NOW
from tests.modules.me.test_vouch_concurrency import NEW, account_id  # noqa: F401

ALSO_NEW = uuid.uuid4()


def test_two_sign_ins_with_one_code_let_one_in(account_id, monkeypatch):  # noqa: F811
    with SessionLocal() as db:
        codes = recovery_codes.make_set(
            db, account_id, CONCURRENCY_NOW - timedelta(days=1)
        )
        found = return_service.open_return(db, account_id)
        assert found is not None
        account = db.get_one(Account, account_id)
        service.issue_session(
            db, account, ALSO_NEW, CONCURRENCY_NOW, untrusted_return_id=found.id
        )
        db.commit()
    settle = return_trust.settle

    def slowly(*args, **how):
        time.sleep(0.3)
        settle(*args, **how)

    monkeypatch.setattr(return_trust, "settle", slowly)
    barrier = threading.Barrier(2)
    results: list[object] = []

    def try_it(session_id) -> None:
        barrier.wait()
        with SessionLocal() as db:
            try:
                recovery_codes.confirm(
                    db, account_id, session_id, codes[0], CONCURRENCY_NOW
                )
                db.commit()
                results.append("in")
            except (SessionNotFound, RecoveryCodeInvalid, RecoveryCodeNotNeeded) as no:
                results.append(type(no).__name__)

    threads = [threading.Thread(target=try_it, args=(s,)) for s in (NEW, ALSO_NEW)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    try:
        # The other sign-in was ended by the first one's proof.
        assert sorted(map(str, results)) == ["SessionNotFound", "in"]
        with SessionLocal() as db:
            used = db.scalars(
                select(RecoveryCode.used_at).where(
                    RecoveryCode.account_id == account_id,
                    RecoveryCode.used_at.is_not(None),
                )
            ).all()
            assert used == [CONCURRENCY_NOW]
    finally:
        with SessionLocal() as db:
            for model in (RecoveryCode, Notification):
                db.execute(delete(model).where(model.account_id == account_id))
            db.commit()
