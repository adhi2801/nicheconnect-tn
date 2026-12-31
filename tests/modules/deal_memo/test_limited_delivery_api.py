"""Handing in work from a limited session, on an older deal too (AU1).

The one thing a limited sign-in may do on a deal begun before its return, so
an owner on a new phone still delivers in time. The answer holds what was just
sent and nothing else of the deal; everything else on it stays not found.
"""

import uuid
from datetime import timedelta

import pytest

from app.core import storage
from app.modules.auth.models.account_return import HOLDS_LIFT_AFTER
from app.modules.auth.models.auth_session import AuthSession
from app.modules.deal_memo.draft_models import ContentDraft
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.proof_models import DeliverableProof
from tests.deal_flow import LINK, MEMOS_URL, accepted_memo, link_for
from tests.limited_sessions import limited_headers
from tests.modules.deal_memo.test_draft_files_api import describe, png
from tests.modules.deal_memo.test_limited_deals_api import BEGAN, OLD, told
from tests.modules.deal_memo.test_older_deals_api import DEALS, URL, Pair
from tests.query_counts import count_queries

BADGE = "counterparty_sign_in_unconfirmed"
PROOF = {"content_url": LINK, "format": "reel", "disclosure_confirmed": True}
DRAFT = {"body": "Pongal at home, the Madurai way. #ad", "note": "First cut."}
UPLOAD = describe(png())
BODIES = {
    "proof": PROOF,
    "proof/uploads": UPLOAD,
    "drafts": DRAFT,
    "drafts/uploads": UPLOAD,
}
# What the owner and the brand wrote before: never in any answer here.
SECRET = "the owner's own past words"


@pytest.fixture(autouse=True)
def empty_store():
    storage.memory_store().clear()
    yield
    storage.memory_store().clear()


@pytest.fixture
def pair(db, clock) -> Pair:
    return Pair(db, clock)


def in_review(db, memo_id: str, *earlier: str) -> str:
    """The deal, agreed with a draft review and these drafts already shown."""
    memo = db.get_one(DealMemo, uuid.UUID(memo_id))
    memo.draft_review = True
    memo.extra_terms = SECRET
    for number, status in enumerate(earlier, start=1):
        shown = memo.created_at + timedelta(days=number)
        db.add(
            ContentDraft(
                deal_memo_id=memo.id,
                round=number,
                body=SECRET,
                note=SECRET,
                status=status,
                changes_note=SECRET if status == "changes_requested" else None,
                approved_at=shown if status == "approved" else None,
                answered_at=None if status == "submitted" else shown,
                images_ready_at=shown,
                created_at=shown,
                updated_at=shown,
            )
        )
    db.commit()
    return memo_id


def sent_back(db, pair: Pair, **rows) -> str:
    """An older deal whose first proof the brand asked to have fixed."""
    memo_id = pair.deal(**rows)
    db.add(
        DeliverableProof(
            deal_memo_id=uuid.UUID(memo_id),
            content_url=LINK,
            format="reel",
            note=SECRET,
            status="revision_requested",
            revision_note=SECRET,
            created_at=pair.opened - timedelta(days=3),
        )
    )
    db.commit()
    return memo_id


def post(client, headers, memo_id, path, body=None):
    return client.post(
        f"{MEMOS_URL}/{memo_id}/{path}", json=body or BODIES[path], headers=headers
    )


def uploaded(client, clock, headers, memo_id, path) -> str:
    """A file sent the whole way: the form asked for, then the file through it."""
    answer = post(client, headers, memo_id, path)
    assert answer.status_code == 201, answer.text
    form = answer.json()
    assert set(form) == {"upload_id", "url", "fields", "expires_at"}
    storage.memory_store().receive(
        form["fields"]["key"], png(), content_type="image/png", now=clock.now
    )
    return form["upload_id"]


# --- what is handed in, and what is answered ------------------------------------------------


def test_proof_reaches_the_brand_and_answers_only_with_itself(client, db, clock, pair):
    memo_id = sent_back(db, pair)
    limited = pair.limited(pair.creator)
    file_id = uploaded(client, clock, limited, memo_id, "proof/uploads")

    answer = post(client, limited, memo_id, "proof", PROOF | {"file_ids": [file_id]})

    assert answer.status_code == 201, answer.text
    now = clock.now.isoformat().replace("+00:00", "Z")
    found = answer.json()
    assert found == PROOF | {
        "id": found["id"],
        "deal_memo_id": memo_id,
        "files": [
            {
                "id": file_id,
                "content_type": "image/png",
                "size_bytes": UPLOAD["size_bytes"],
                "status": "attached",
            }
        ],
        "note": None,
        "status": "submitted",
        "approved_at": None,
        "auto_approved": False,
        "revision_note": None,
        "content_removed_on": None,
        "created_at": now,
        "updated_at": now,
        "text_flags": [],
        "changes_can_be_asked": True,
        "sent_back_unopened": False,
        # Null: an older deal this sign-in is not shown might have it (D-267).
        "used_on_another_deal": None,
    }
    url = f"{MEMOS_URL}/{memo_id}"
    brand = pair.brand.headers
    seen = client.get(f"{url}/proof", headers=brand).json()
    assert seen[0]["id"] == found["id"] and len(seen) == 2
    assert client.get(url, headers=brand).json()[BADGE] is True


def test_a_draft_answers_without_its_number_or_the_day_to_answer(client, db, clock, pair):
    memo_id = in_review(db, pair.deal(), "changes_requested", "changes_requested")
    limited = pair.limited(pair.creator)
    file_id = uploaded(client, clock, limited, memo_id, "drafts/uploads")

    answer = post(client, limited, memo_id, "drafts", DRAFT | {"file_ids": [file_id]})

    assert answer.status_code == 201, answer.text
    found = answer.json()
    assert SECRET not in answer.text
    assert (found["round"], found["answer_by"]) == (None, None)
    assert found["body"] == DRAFT["body"] and found["note"] == DRAFT["note"]
    assert [file["id"] for file in found["files"]] == [file_id]
    url = f"{MEMOS_URL}/{memo_id}"
    newest = client.get(f"{url}/drafts", headers=pair.brand.headers).json()[0]
    assert (newest["id"], newest["round"]) == (found["id"], 3)
    assert client.get(url, headers=pair.brand.headers).json()[BADGE] is True


def test_a_draft_of_words_alone_does_not_say_the_day_to_answer(client, db, clock, pair):
    """No image to wait for, so the brand's time has begun and there is a day."""
    memo_id = in_review(db, pair.deal(), "changes_requested")

    found = post(client, pair.limited(pair.creator), memo_id, "drafts").json()

    newest = client.get(f"{MEMOS_URL}/{memo_id}/drafts", headers=pair.brand.headers)
    assert newest.json()[0]["answer_by"] is not None
    assert (found["round"], found["answer_by"]) == (None, None)


def test_a_new_deals_draft_and_the_owners_own_say_all_of_it(client, db, clock, pair):
    older = in_review(db, pair.deal(), "changes_requested")
    since = in_review(db, pair.deal(before=-timedelta(hours=1)))
    limited = pair.limited(pair.creator)

    new = post(client, limited, since, "drafts").json()
    owners = post(client, pair.creator.headers, older, "drafts").json()

    assert new["round"] == 1 and new["answer_by"] is not None
    assert owners["round"] == 2 and owners["answer_by"] is not None


def test_what_was_sent_cannot_be_read_back_nor_anything_else(client, db, pair):
    memo_id = sent_back(db, pair)
    limited = pair.limited(pair.creator)
    proof_id = post(client, limited, memo_id, "proof").json()["id"]
    url = f"{MEMOS_URL}/{memo_id}"

    for path in (
        "",
        "/proof",
        f"/proof/{proof_id}/files",
        "/drafts",
        "/notes",
        "/record",
    ):
        answer = client.get(f"{url}{path}", headers=limited)
        assert answer.status_code == 404, path
        assert answer.json()["code"] == "memo_not_found", path
    # Its card, as before the work was sent, and no word on who signed in.
    (card,) = client.get(URL, headers=limited).json()["items"]
    assert (card["id"], card["stage"]) == (memo_id, "in_progress")
    assert BADGE not in card


def test_a_deal_with_a_draft_review_still_asks_for_the_draft_first(client, db, pair):
    memo_id = in_review(db, pair.deal(), "changes_requested")
    limited = pair.limited(pair.creator)

    refused = post(client, limited, memo_id, "proof")

    assert (refused.status_code, refused.json()["code"]) == (409, "draft_not_approved")
    assert SECRET not in refused.text


# --- which deals ----------------------------------------------------------------------------


@pytest.mark.parametrize("path", BODIES)
def test_an_older_deal_whose_work_is_not_due_is_not_found(client, db, pair, path):
    """Not agreed yet, with the brand to answer, at payment, or ended: each
    reads as a deal that never was, by any of the four ways."""
    due = {"agreed", "barter"}
    made = {n: pair.deal(**rows) for n, (rows, _) in DEALS.items() if n not in due}
    made["draft_waiting"] = in_review(db, pair.deal(), "submitted")
    waiting = db.query(ContentDraft).one()
    waiting.created_at = waiting.images_ready_at = pair.clock.now
    db.commit()
    limited = pair.limited(pair.creator)
    never_was = told(post(client, limited, uuid.uuid4(), path))
    assert never_was[0] == 404

    for name, memo_id in made.items():
        assert told(post(client, limited, memo_id, path)) == never_was, name


@pytest.mark.parametrize("name", ["agreed", "barter", "sent_back"])
def test_an_older_deal_whose_work_is_due_takes_it(client, db, pair, name):
    memo_id = sent_back(db, pair) if name == "sent_back" else pair.deal(**DEALS[name][0])

    assert post(client, pair.limited(pair.creator), memo_id, "proof").status_code == 201


def test_a_draft_already_approved_leaves_the_proof_to_send(client, db, pair):
    memo_id = in_review(db, pair.deal(), "approved")

    answer = post(client, pair.limited(pair.creator), memo_id, "proof")

    assert answer.status_code == 201, answer.text
    assert SECRET not in answer.text


def test_an_older_deal_is_told_from_a_new_one_as_every_read_does(
    client, db, clock, unlimited, pair
):
    """By when its memo was made or its terms sent, whichever came first."""
    opened = clock.now
    memos = {}
    for name, (made, sent) in BEGAN.items():
        memo_id = accepted_memo(client, pair.brand, pair.creator, draft_review=True)
        memo = db.get_one(DealMemo, uuid.UUID(memo_id))
        memo.created_at, memo.sent_at = opened + made, opened + sent
        memos[name] = memo_id
    db.commit()
    clock.advance(timedelta(hours=2))
    limited = limited_headers(db, pair.creator.account_id, opened=opened, now=clock.now)

    for name, memo_id in memos.items():
        answer = post(client, limited, memo_id, "drafts")
        assert answer.status_code == 201, (name, answer.text)
        assert (answer.json()["round"] is None) == (name in OLD), name


# --- who ------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", BODIES)
def test_only_the_creator_on_the_deal_hands_it_in(client, db, clock, pair, path):
    memo_id = in_review(db, pair.deal())
    stranger = Pair(db, clock)

    assert post(client, {}, memo_id, path).status_code == 401
    assert post(client, pair.limited(pair.brand), memo_id, path).status_code == 403
    theirs = post(client, stranger.limited(stranger.creator), memo_id, path)
    assert (theirs.status_code, theirs.json()["code"]) == (404, "memo_not_found")


@pytest.mark.parametrize("path", BODIES)
def test_a_bad_body_is_refused_and_so_is_an_ended_session(client, db, clock, pair, path):
    memo_id = in_review(db, pair.deal())
    limited = pair.limited(pair.creator)

    assert post(client, limited, memo_id, path, {"no": "such"}).status_code == 422
    db.query(AuthSession).filter_by(account_id=pair.creator.account_id).update(
        {"revoked_at": clock.now}
    )
    db.commit()
    assert post(client, limited, memo_id, path).status_code == 401


def test_waiting_30_days_changes_nothing_here(client, db, clock, pair):
    due, over = pair.deal(), pair.deal(**DEALS["cancelled"][0])
    clock.advance(HOLDS_LIFT_AFTER)
    limited = limited_headers(
        db,
        pair.creator.account_id,
        opened=pair.opened,
        now=clock.now,
        band="stranger_unlawful",
    )

    assert post(client, limited, over, "proof").status_code == 404
    assert post(client, limited, due, "proof").status_code == 201


def test_the_owners_own_delivery_is_as_it_was(client, db, pair):
    """No older deal is kept from it, and no query is spent on returns."""
    memo_id, waiting = pair.deal(), pair.deal(**DEALS["waiting"][0])
    owner = pair.creator.headers
    # The waiting deal has PROOF's post, which its owner would be asked about.
    own = PROOF | {"content_url": link_for(memo_id)}

    with count_queries() as statements:
        assert post(client, owner, memo_id, "proof", own).status_code == 201
    assert not [s for s in statements if "account_return" in s]
    # Told why, where a limited session is told nothing.
    refused = post(client, owner, waiting, "proof")
    assert (refused.status_code, refused.json()["code"]) == (
        409,
        "proof_already_decided",
    )
