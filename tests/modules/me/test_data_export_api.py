"""The data export, built in the background and downloaded once (D-111), through the API.

Asking with a code; the job building it and telling the owner; the one
download, with a code for that export, destroying the stored copy; an
unclaimed one destroyed after 24 hours; a failure; and nobody else's export
ever reachable. What the file holds is tests/modules/me/test_export_api.py.
"""

import json
import uuid
from contextlib import nullcontext
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.core.deadline import Deadline, DeadlinePassed
from app.core.rate_limit import limiter
from app.core.storage import get_file_store, memory_store
from app.modules.auth.models.step_up_challenge import StepUpChallenge
from app.modules.me import data_export_service, export_service
from app.modules.me.data_export_service import RECENT_EXPORTS
from app.modules.me.export_models import (
    EXPORT_KEPT_FOR,
    MAX_BUILD_ATTEMPTS,
    DataExport,
    object_key,
)
from app.modules.notifications.models import Notification
from tests.deal_flow import User, creator_user
from tests.step_up import (
    EXPORT_URL,
    STEP_UP_URL,
    ask_for_code,
    ask_for_export,
    build_exports,
    download_ready_export,
)


@pytest.fixture
def creator(db, clock) -> User:
    user = creator_user(db, clock)
    db.commit()
    return user


@pytest.fixture(autouse=True)
def empty_store():
    memory_store().clear()
    yield
    memory_store().clear()


def assert_problem(response, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    assert response.json()["code"] == code


def told(db, user: User, kind: str) -> list[Notification]:
    return list(
        db.scalars(
            select(Notification).where(
                Notification.account_id == user.account_id,
                Notification.notification_type == kind,
            )
        ).all()
    )


def read(client, user: User, export_id: str):
    return client.get(f"{EXPORT_URL}/{export_id}", headers=user.headers)


def stamp(moment) -> str:
    return moment.isoformat().replace("+00:00", "Z")


def ready_export(client, user: User) -> str:
    export_id = ask_for_export(client, user.headers)
    build_exports()
    return export_id


# --- asking ----------------------------------------------------------------------------


def test_asking_answers_at_once_and_the_export_is_prepared(client, clock, creator):
    response = client.post(EXPORT_URL, headers=creator.headers)

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "preparing"
    assert body["requested_at"] == stamp(clock.now)
    assert (body["ready_at"], body["expires_at"], body["size_bytes"]) == (
        None,
        None,
        None,
    )
    assert read(client, creator, body["id"]).json() == body


def test_asking_needs_no_code_and_spends_none(client, db, creator):
    """Asking releases nothing (D-112): the download is where a code is needed."""
    response = client.post(EXPORT_URL, headers=creator.headers)

    assert response.status_code == 202, response.text
    assert (
        db.scalars(
            select(StepUpChallenge).where(
                StepUpChallenge.account_id == creator.account_id
            )
        ).all()
        == []
    )


def test_someone_else_asking_in_your_session_still_alerts_you(client, db, creator):
    """A stolen session can only start a build, and the owner hears of it."""
    ask_for_export(client, creator.headers)

    build_exports()

    assert len(told(db, creator, "data_export_ready")) == 1


def test_one_is_prepared_at_a_time(client, creator):
    ask_for_export(client, creator.headers)

    refused = client.post(EXPORT_URL, headers=creator.headers)
    build_exports()
    accepted = client.post(EXPORT_URL, headers=creator.headers)

    assert_problem(refused, 409, "export_already_preparing")
    assert accepted.status_code == 202, accepted.text


def test_signed_out_nobody_may_ask_read_list_or_download(client, creator):
    export_id = ready_export(client, creator)

    assert client.post(EXPORT_URL).status_code == 401
    assert client.get(EXPORT_URL).status_code == 401
    assert client.get(f"{EXPORT_URL}/{export_id}").status_code == 401
    assert client.post(f"{EXPORT_URL}/{export_id}/download").status_code == 401


# --- the job ---------------------------------------------------------------------------


def test_the_job_builds_it_stores_it_and_tells_the_owner(client, db, clock, creator):
    export_id = ask_for_export(client, creator.headers)

    run = build_exports()

    assert (run.built, run.failed) == (1, 0)
    body = read(client, creator, export_id).json()
    assert body["status"] == "ready"
    assert body["expires_at"] == stamp(clock.now + EXPORT_KEPT_FOR)
    stored = memory_store().read(object_key_for(export_id), max_bytes=10**8)
    assert body["size_bytes"] == len(stored)
    assert json.loads(stored)["account_id"] == str(creator.account_id)
    [notice] = told(db, creator, "data_export_ready")
    assert notice.details == {
        "export_id": export_id,
        "expires_at": (clock.now + EXPORT_KEPT_FOR).isoformat(),
    }


def object_key_for(export_id: str) -> str:
    import uuid

    return object_key(uuid.UUID(export_id))


def test_running_the_job_again_builds_nothing_twice(client, db, creator):
    ask_for_export(client, creator.headers)

    first, second = build_exports(), build_exports()

    assert (first.built, second.built) == (1, 0)
    assert len(told(db, creator, "data_export_ready")) == 1


def broken(*args, **kwargs):
    raise RuntimeError("storage went away for a moment")


def test_a_failed_try_is_retried_next_run_and_can_still_succeed(
    client, db, creator, monkeypatch
):
    export_id = ask_for_export(client, creator.headers)

    monkeypatch.setattr(export_service, "build_export", broken)
    failed_once = build_exports()
    monkeypatch.undo()
    then = build_exports()

    assert (failed_once.retrying, failed_once.failed) == (1, 0)
    assert then.built == 1
    assert read(client, creator, export_id).json()["status"] == "ready"
    assert told(db, creator, "data_export_failed") == []


def test_after_its_last_try_it_fails_and_the_owner_is_told(
    client, db, creator, monkeypatch
):
    export_id = ask_for_export(client, creator.headers)
    monkeypatch.setattr(export_service, "build_export", broken)

    runs = [build_exports() for _ in range(MAX_BUILD_ATTEMPTS + 1)]

    assert [(run.retrying, run.failed) for run in runs] == [
        *[(1, 0)] * (MAX_BUILD_ATTEMPTS - 1),
        (0, 1),
        (0, 0),
    ]
    assert read(client, creator, export_id).json()["status"] == "failed"
    assert memory_store().keys() == set()
    assert told(db, creator, "data_export_ready") == []
    [notice] = told(db, creator, "data_export_failed")
    assert notice.details == {"export_id": export_id}
    monkeypatch.undo()
    assert client.post(EXPORT_URL, headers=creator.headers).status_code == 202


def test_a_try_is_never_counted_past_the_last(client, db, creator):
    """An overlapping run finding every try spent counts nothing, never a fourth."""
    import uuid

    export_id = ask_for_export(client, creator.headers)
    db.execute(
        update(DataExport)
        .where(DataExport.id == uuid.UUID(export_id))
        .values(attempts=MAX_BUILD_ATTEMPTS)
    )
    db.commit()

    outcome = data_export_service._count_failed_try(
        lambda: nullcontext(db), uuid.UUID(export_id), creator.clock.now
    )

    assert outcome == "settled"
    assert told(db, creator, "data_export_failed") == []


def test_a_file_over_the_size_cap_fails_and_is_never_stored(
    client, db, creator, monkeypatch
):
    export_id = ask_for_export(client, creator.headers)
    monkeypatch.setattr(data_export_service, "MAX_EXPORT_BYTES", 10)

    runs = [build_exports() for _ in range(MAX_BUILD_ATTEMPTS)]

    assert runs[-1].failed == 1
    assert read(client, creator, export_id).json()["status"] == "failed"
    assert memory_store().keys() == set()


def test_a_failed_export_cannot_be_downloaded(client, creator, monkeypatch):
    export_id = ask_for_export(client, creator.headers)
    monkeypatch.setattr(data_export_service, "MAX_EXPORT_BYTES", 10)
    for _ in range(MAX_BUILD_ATTEMPTS):
        build_exports()

    asked = client.post(
        STEP_UP_URL,
        json={"action": "download_export", "export_id": export_id},
        headers=creator.headers,
    )

    assert_problem(asked, 409, "export_failed")


# --- downloading -----------------------------------------------------------------------


def test_downloading_gives_the_file_once_and_destroys_it(client, db, creator):
    export_id = ready_export(client, creator)
    stored = memory_store().read(object_key_for(export_id), max_bytes=10**8)

    response = download_ready_export(client, creator.headers, export_id)

    assert response.status_code == 200, response.text
    assert response.content == stored
    assert response.headers["content-type"] == "application/json"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-disposition"].startswith("attachment;")
    assert memory_store().keys() == set()
    assert read(client, creator, export_id).json()["status"] == "downloaded"
    assert len(told(db, creator, "data_exported")) == 1


def test_a_second_download_is_refused_before_any_code_is_sent(client, creator):
    export_id = ready_export(client, creator)
    assert download_ready_export(client, creator.headers, export_id).status_code == 200

    asked = client.post(
        STEP_UP_URL,
        json={"action": "download_export", "export_id": export_id},
        headers=creator.headers,
    )

    assert_problem(asked, 409, "export_already_downloaded")


def test_a_download_needs_a_code_for_that_export(client, creator):
    export_id = ready_export(client, creator)
    for_another_change = ask_for_code(client, creator.headers, "log_out_everywhere")

    no_code = client.post(f"{EXPORT_URL}/{export_id}/download", headers=creator.headers)
    wrong_code = client.post(
        f"{EXPORT_URL}/{export_id}/download",
        headers={**creator.headers, "Step-Up-Code": for_another_change},
    )

    assert_problem(no_code, 401, "step_up_required")
    assert_problem(wrong_code, 400, "step_up_code_invalid")
    assert read(client, creator, export_id).json()["status"] == "ready"


def test_a_code_for_one_export_cannot_download_another(client, creator):
    first = ready_export(client, creator)
    limiter.reset()
    second = ready_export(client, creator)
    for_first = ask_for_code(client, creator.headers, "download_export", export_id=first)

    refused = client.post(
        f"{EXPORT_URL}/{second}/download",
        headers={**creator.headers, "Step-Up-Code": for_first},
    )
    accepted = client.post(
        f"{EXPORT_URL}/{first}/download",
        headers={**creator.headers, "Step-Up-Code": for_first},
    )

    assert_problem(refused, 400, "step_up_code_invalid")
    assert accepted.status_code == 200, accepted.text


def test_one_still_being_prepared_cannot_be_downloaded(client, creator):
    export_id = ask_for_export(client, creator.headers)

    asked = client.post(
        STEP_UP_URL,
        json={"action": "download_export", "export_id": export_id},
        headers=creator.headers,
    )

    assert_problem(asked, 409, "export_not_ready")


# --- the 24 hours ----------------------------------------------------------------------


def test_it_can_be_downloaded_until_its_last_second(client, clock, creator):
    export_id = ready_export(client, creator)
    clock.advance(EXPORT_KEPT_FOR - timedelta(seconds=1))

    assert download_ready_export(client, creator.headers, export_id).status_code == 200


def test_after_24_hours_it_is_destroyed_and_cannot_be_had(client, db, clock, creator):
    export_id = ready_export(client, creator)
    clock.advance(EXPORT_KEPT_FOR)

    run = build_exports()
    asked = client.post(
        STEP_UP_URL,
        json={"action": "download_export", "export_id": export_id},
        headers=creator.headers,
    )

    assert run.expired == 1
    assert memory_store().keys() == set()
    assert read(client, creator, export_id).json()["status"] == "expired"
    assert_problem(asked, 409, "export_expired")
    row = db.scalars(
        select(DataExport)
        .where(DataExport.account_id == creator.account_id)
        .execution_options(populate_existing=True)
    ).one()
    assert row.file_deleted_at == clock.now
    assert build_exports().expired == 0


# --- nobody else's ---------------------------------------------------------------------


def test_nobody_else_can_see_ask_for_or_download_it(client, db, clock, creator):
    export_id = ready_export(client, creator)
    someone = creator_user(db, clock)
    db.commit()

    seen = read(client, someone, export_id)
    asked = client.post(
        STEP_UP_URL,
        json={"action": "download_export", "export_id": export_id},
        headers=someone.headers,
    )
    taken = client.post(
        f"{EXPORT_URL}/{export_id}/download",
        headers={**someone.headers, "Step-Up-Code": "123456"},
    )

    assert_problem(seen, 404, "export_not_found")
    assert_problem(asked, 404, "export_not_found")
    assert_problem(taken, 404, "export_not_found")
    assert client.get(EXPORT_URL, headers=someone.headers).json()["items"] == []
    assert memory_store().keys() == {object_key_for(export_id)}


def test_the_list_holds_the_newest_five(client, clock, creator):
    made = []
    for _ in range(RECENT_EXPORTS + 1):
        # Past the phone's own cap on codes, and the limiter's (real time).
        clock.advance(timedelta(minutes=10))
        limiter.reset()
        made.append(ready_export(client, creator))

    items = client.get(EXPORT_URL, headers=creator.headers).json()["items"]

    assert [item["id"] for item in items] == list(reversed(made))[:RECENT_EXPORTS]


def test_the_file_lists_the_exports_asked_for(client, creator):
    export_id = ready_export(client, creator)

    body = download_ready_export(client, creator.headers, export_id).json()

    [row] = body["data"]["data_exports"]
    assert row["id"] == export_id
    assert set(row) == set(export_service.DATA_EXPORT_FIELDS)


# --- a run's budget (item 118, D-186) ------------------------------------------------


def test_a_run_whose_budget_is_spent_builds_nothing_and_leaves_it_asked(client, creator):
    export_id = ask_for_export(client, creator.headers)

    spent = build_exports(Deadline(0))

    assert spent.built == 0
    assert read(client, creator, export_id).json()["status"] != "ready"
    assert memory_store().keys() == set()
    # Still asked for: the next run, with time to spare, builds it.
    assert build_exports(Deadline(45)).built == 1


def test_a_run_whose_budget_is_spent_destroys_nothing_and_leaves_it_due(
    client, clock, creator
):
    export_id = ready_export(client, creator)
    clock.advance(EXPORT_KEPT_FOR)

    spent = build_exports(Deadline(0))

    assert spent.expired == 0
    assert memory_store().keys() == {object_key_for(export_id)}
    # Still due: the next run, with time to spare, destroys it.
    assert build_exports(Deadline(45)).expired == 1
    assert memory_store().keys() == set()


class _Seconds:
    """A monotonic clock for a run's budget, moved by hand."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class _Store:
    """The stand-in store, with a slow write or a destroy that fails for one key."""

    def __init__(self, *, write_takes=None, refuse_destroying=None) -> None:
        self._inner = memory_store()
        self._write_takes = write_takes
        self._refuse_destroying = refuse_destroying
        self.destroy_tries: list[str] = []

    def __getattr__(self, name: str):
        return getattr(self._inner, name)

    def write(self, key: str, data: bytes, *, content_type: str) -> None:
        if self._write_takes is not None:
            seconds, took = self._write_takes
            seconds.now += took
        self._inner.write(key, data, content_type=content_type)

    def destroy(self, key: str) -> None:
        self.destroy_tries.append(key)
        if key == self._refuse_destroying:
            raise DeadlinePassed("a storage call passed its limit")
        self._inner.destroy(key)


def test_expired_files_are_destroyed_before_builds_can_spend_the_budget(
    client, db, clock, creator
):
    """A build that takes the whole 45 s cannot put off a file's 24 hours."""
    expired_id = ready_export(client, creator)
    clock.advance(EXPORT_KEPT_FOR)
    other = creator_user(db, clock)
    db.commit()
    ask_for_export(client, other.headers)
    seconds = _Seconds()
    store = _Store(write_takes=(seconds, 46.0))

    run = data_export_service.run_exports(
        lambda: nullcontext(db), store, clock.now, budget=Deadline(45, seconds)
    )

    assert run.expired == 1
    assert run.built == 1
    assert object_key_for(expired_id) not in memory_store().keys()  # noqa: SIM118 - a method, not a dict


def test_a_file_storage_cannot_destroy_stays_due_and_the_rest_are_destroyed(
    client, db, clock, creator, caplog
):
    stuck_id = ready_export(client, creator)
    other = creator_user(db, clock)
    db.commit()
    gone_id = ready_export(client, other)
    clock.advance(EXPORT_KEPT_FOR)
    store = _Store(refuse_destroying=object_key_for(stuck_id))

    with caplog.at_level("WARNING"):
        run = data_export_service.run_exports(lambda: nullcontext(db), store, clock.now)

    assert run.expired == 1
    assert len(store.destroy_tries) == 2
    assert memory_store().keys() == {object_key_for(stuck_id)}
    assert db.get_one(DataExport, uuid.UUID(stuck_id)).file_deleted_at is None
    assert db.get_one(DataExport, uuid.UUID(gone_id)).file_deleted_at is not None
    [line] = [
        r.getMessage() for r in caplog.records if "destroy_failed" in r.getMessage()
    ]
    assert (
        line
        == f"data_export.destroy_failed export_id={stuck_id} error_type=DeadlinePassed"
    )
    # Still due: the next run, with storage well again, destroys it.
    assert build_exports().expired == 1
    assert memory_store().keys() == set()


# --- storage failing (the check of C20) ------------------------------------------------


@pytest.fixture
def storage_that(client):
    """The stand-in, with one of its calls made to fail or to do something first."""

    def swap(name: str, instead) -> None:
        real = getattr(memory_store(), name)

        class Store:
            def __getattr__(self, asked: str):
                if asked == name:
                    return lambda *args, **kwargs: instead(real, *args, **kwargs)
                return getattr(memory_store(), asked)

        client.app.dependency_overrides[get_file_store] = Store

    yield swap
    client.app.dependency_overrides.pop(get_file_store, None)


def too_slow(real, *args, **kwargs):
    raise DeadlinePassed("a storage call passed its limit")


@pytest.mark.parametrize("call", ["read", "destroy"])
def test_storage_not_answering_says_so_and_spends_nothing(
    client, creator, storage_that, call
):
    export_id = ready_export(client, creator)
    code = ask_for_code(client, creator.headers, "download_export", export_id=export_id)
    url = f"{EXPORT_URL}/{export_id}/download"
    headers = {**creator.headers, "Step-Up-Code": code}
    storage_that(call, too_slow)

    assert_problem(client.post(url, headers=headers), 503, "storage_unavailable")

    # Nothing was given and nothing was lost: the same code works a moment later.
    client.app.dependency_overrides.pop(get_file_store)
    assert read(client, creator, export_id).json()["status"] == "ready"
    assert client.post(url, headers=headers).status_code == 200


def test_a_file_already_gone_is_said_to_be_gone(client, db, creator):
    """Destroyed by a download whose answer, and our note of it, were lost."""
    export_id = ready_export(client, creator)
    memory_store().clear()

    first = download_ready_export(client, creator.headers, export_id)

    assert_problem(first, 409, "export_expired")
    db.rollback()  # kept, not only said
    assert read(client, creator, export_id).json()["status"] == "expired"
    assert db.get_one(DataExport, uuid.UUID(export_id)).file_deleted_at is not None
    assert client.post(EXPORT_URL, headers=creator.headers).status_code == 202


def test_a_file_destroyed_whose_answer_was_lost_can_be_asked_for_anew(
    client, creator, storage_that
):
    """The one case where trying again cannot give it: they are told what to do."""
    export_id = ready_export(client, creator)

    def then_lose_the_answer(real, key):
        real(key)
        too_slow(real)

    storage_that("destroy", then_lose_the_answer)
    url = f"{EXPORT_URL}/{export_id}/download"
    code = ask_for_code(client, creator.headers, "download_export", export_id=export_id)
    headers = {**creator.headers, "Step-Up-Code": code}
    assert_problem(client.post(url, headers=headers), 503, "storage_unavailable")
    client.app.dependency_overrides.pop(get_file_store)

    assert_problem(client.post(url, headers=headers), 409, "export_expired")
    assert client.post(EXPORT_URL, headers=creator.headers).status_code == 202


class Loses:
    """Storage that keeps a file and then loses the answer. `destroys` says
    whether it can also destroy one."""

    def __init__(self, destroys: bool = True) -> None:
        self.destroys = destroys

    def __getattr__(self, name: str):
        return getattr(memory_store(), name)

    def write(self, key: str, data: bytes, *, content_type: str) -> None:
        memory_store().write(key, data, content_type=content_type)
        raise DeadlinePassed("a storage call passed its limit")

    def destroy(self, key: str) -> None:
        if not self.destroys:
            raise DeadlinePassed("a storage call passed its limit")
        memory_store().destroy(key)


def runs(db, store, now, times: int = 1):
    for _ in range(times):
        run = data_export_service.run_exports(lambda: nullcontext(db), store, now)
    return run


def test_what_a_failed_export_left_is_destroyed_once_storage_is_back(
    client, db, clock, creator
):
    """And until then it stops nobody else's export."""
    export_id = ask_for_export(client, creator.headers)
    assert runs(db, Loses(destroys=False), clock.now, MAX_BUILD_ATTEMPTS).failed == 1
    assert len(memory_store().keys()) == 1
    other = creator_user(db, clock)
    ask_for_export(client, other.headers)

    class CannotDestroy(Loses):
        write = property(lambda self: memory_store().write)

    assert runs(db, CannotDestroy(destroys=False), clock.now).built == 1

    runs(db, memory_store(), clock.now)
    assert object_key_for(export_id) not in set(memory_store().keys())
    assert len(memory_store().keys()) == 1


def test_the_newest_leftover_is_destroyed_first(client, db, clock, creator):
    """A run with time for few reaches the one tried least."""
    newest_first = []
    for person in (creator, creator_user(db, clock)):
        export_id = ask_for_export(client, person.headers)
        newest_first.insert(0, object_key_for(export_id))
        runs(db, Loses(destroys=False), clock.now, MAX_BUILD_ATTEMPTS)
        clock.advance(timedelta(minutes=5))
    destroyed: list[str] = []

    class Records(Loses):
        def destroy(self, key: str) -> None:
            destroyed.append(key)

    runs(db, Records(), clock.now)

    assert destroyed == newest_first


def test_it_is_tried_for_an_hour_then_left_to_the_bucket(client, db, clock, creator):
    ask_for_export(client, creator.headers)
    runs(db, Loses(destroys=False), clock.now, MAX_BUILD_ATTEMPTS)

    runs(db, memory_store(), clock.now + timedelta(hours=1))
    assert len(memory_store().keys()) == 1


def test_deleting_an_account_destroys_what_a_failed_export_left(
    client, db, clock, creator
):
    ask_for_export(client, creator.headers)
    runs(db, Loses(destroys=False), clock.now, MAX_BUILD_ATTEMPTS)

    data_export_service.destroy_files_of(
        lambda: nullcontext(db),
        memory_store(),
        creator.account_id,
        clock.now + timedelta(days=1),
    )
    assert memory_store().keys() == set()


def test_a_build_that_fails_late_never_takes_the_file_another_made_ready(
    client, db, clock, creator
):
    export_id = ask_for_export(client, creator.headers)

    class ReadyMeanwhile(Loses):
        def write(self, key: str, data: bytes, *, content_type: str) -> None:
            runs(db, memory_store(), clock.now)
            raise DeadlinePassed("a storage call passed its limit")

    run = runs(db, ReadyMeanwhile(), clock.now)

    assert (run.built, run.failed) == (0, 0)
    assert download_ready_export(client, creator.headers, export_id).status_code == 200


def test_a_build_finished_after_another_run_gave_up_is_not_called_built(
    client, db, clock, creator
):
    ask_for_export(client, creator.headers)

    class FailedMeanwhile(Loses):
        def write(self, key: str, data: bytes, *, content_type: str) -> None:
            runs(db, Loses(), clock.now, MAX_BUILD_ATTEMPTS)
            memory_store().write(key, data, content_type=content_type)

    assert runs(db, FailedMeanwhile(), clock.now).built == 0
    assert memory_store().keys() == set()


def test_an_export_marked_failed_leaves_no_file_behind(client, db, clock, creator):
    """Storage kept the file and then lost the answer, each time."""
    export_id = ask_for_export(client, creator.headers)

    run = runs(db, Loses(), clock.now, MAX_BUILD_ATTEMPTS)

    assert run.failed == 1
    assert read(client, creator, export_id).json()["status"] == "failed"
    assert memory_store().keys() == set()
