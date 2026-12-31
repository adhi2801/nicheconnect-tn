"""The same post or file given as proof on two of a creator's deals (item 169, D-267)."""

import uuid
from datetime import timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy import event, func, select, update

from app.core import storage
from app.core.links import CONTENT_HOSTS
from app.modules.deal_memo import proof_cleaning_service as cleaning
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.proof_models import DeliverableProof, ProofFile
from app.modules.deal_memo.proof_reuse import same_post
from app.modules.deal_memo.record_models import DealRecordEntry
from tests.deal_flow import MEMOS_URL, accepted_memo, brand_user, creator_user
from tests.limited_sessions import limited_headers
from tests.modules.deal_memo.test_proof_files_api import (
    PNG,
    assert_problem,
    empty_store,  # noqa: F401 - the autouse fixture, for the files here too
    submit,
    uploaded,
)
from tests.query_counts import queries_for

REEL = "https://www.instagram.com/reel/C8abcDEF/"
OTHER_REEL = "https://www.instagram.com/reel/C9xyzXYZ/"


@pytest.fixture
def creator(db, clock):
    return creator_user(db, clock)


@pytest.fixture
def deals(client, db, clock, creator):
    """Two brands' deals with one creator: (brand, memo) each."""
    pairs = []
    for _ in range(2):
        brand = brand_user(db, clock)
        pairs.append((brand, accepted_memo(client, brand, creator)))
    return pairs


@pytest.fixture
def send(client, clock, creator):
    """Send a proof that must be taken, a minute after whatever came before."""

    def post(memo_id: str, by=creator, **body) -> dict:
        clock.advance(timedelta(minutes=1))
        response = submit(client, by, memo_id, **body)
        assert response.status_code == 201, response.text
        return response.json()

    return post


def began(db, memo_id: str, at) -> None:
    db.execute(
        update(DealMemo)
        .where(DealMemo.id == uuid.UUID(memo_id))
        .values(created_at=at, sent_at=at)
    )


def seen(client, user, memo_id) -> list[bool]:
    listed = client.get(f"{MEMOS_URL}/{memo_id}/proof", headers=user.headers)
    assert listed.status_code == 200, listed.text
    return [proof["used_on_another_deal"] for proof in listed.json()]


def test_a_reused_post_is_asked_about_then_sent_and_the_brand_told(
    client, send, creator, deals
):
    (first_brand, first), (second_brand, second) = deals
    assert send(first, content_url=REEL) | {"used_on_another_deal": False} == sent_again(
        client, first_brand, first
    )

    copied = REEL.replace("www.", "").rstrip("/") + "?igsh=MzRlODBiNWFlZA=="
    asked = submit(client, creator, second, content_url=copied)
    assert_problem(asked, 409, "proof_already_used")
    assert first not in asked.text
    assert seen(client, second_brand, second) == []

    body = send(second, content_url=copied, reuse_checked=True)

    assert body["used_on_another_deal"] is True
    assert "reuse_checked" not in body
    assert seen(client, second_brand, second) == seen(client, creator, second) == [True]
    # The brand that got it first reads nothing about it.
    assert seen(client, first_brand, first) == [False]


def sent_again(client, user, memo_id) -> dict:
    return client.get(f"{MEMOS_URL}/{memo_id}/proof", headers=user.headers).json()[0]


def test_a_reused_file_is_noticed_whatever_link_it_comes_with(
    client, send, clock, creator, deals
):
    (_, first), (brand, second) = deals
    one = uploaded(client, clock, creator, first)
    send(first, file_ids=[one], content_url=REEL)
    again = uploaded(client, clock, creator, second)
    body = {"file_ids": [again], "content_url": OTHER_REEL}

    assert_problem(submit(client, creator, second, **body), 409, "proof_already_used")
    send(second, **body, reuse_checked=True)

    assert seen(client, brand, second) == [True]


def test_another_post_and_another_file_are_not_asked_about(
    client, send, clock, creator, deals
):
    (_, first), (brand, second) = deals
    one = uploaded(client, clock, creator, first)
    send(first, file_ids=[one], content_url=REEL)
    other = uploaded(client, clock, creator, second, PNG + b"2")

    send(second, file_ids=[other], content_url=OTHER_REEL)

    assert seen(client, brand, second) == [False]


def test_the_same_deal_sent_again_is_not_a_reuse(client, send, creator, deals):
    brand, memo = deals[0]
    proof = send(memo, content_url=REEL)
    back = client.post(
        f"{MEMOS_URL}/{memo}/proof/{proof['id']}/request-revision",
        json={"note": "Add the ad label, please."},
        headers=brand.headers,
    )
    assert back.status_code == 200, back.text

    send(memo, content_url=REEL)

    assert seen(client, brand, memo) == [False, False]


def test_more_work_on_a_deal_whose_first_proof_was_approved_is_not_a_reuse(
    client, send, deals
):
    brand, memo = deals[0]
    proof = send(memo, content_url=REEL)
    approved = client.post(
        f"{MEMOS_URL}/{memo}/proof/{proof['id']}/approve", headers=brand.headers
    )
    assert approved.status_code == 200, approved.text

    assert send(memo, content_url=REEL)["used_on_another_deal"] is False


def test_a_file_nobody_could_open_is_not_counted(client, db, clock, send, creator, deals):
    """The cleaner refuses these bytes, so the first brand never saw them."""
    (_, first), (brand, second) = deals
    send(
        first,
        file_ids=[uploaded(client, clock, creator, first)],
        content_url=REEL,
    )
    run = cleaning.clean_attached(db, storage.memory_store(), lambda: clock.now)
    assert run.rejected == 1

    send(second, file_ids=[uploaded(client, clock, creator, second)])

    assert seen(client, brand, second) == [False]


def test_an_upload_for_another_deal_is_unknown_here(client, clock, send, creator, deals):
    (_, first), (_, second) = deals
    send(first, file_ids=[uploaded(client, clock, creator, first)])
    for_the_first = uploaded(client, clock, creator, first)

    answer = submit(client, creator, second, file_ids=[for_the_first])

    assert answer.status_code == 422, answer.text


@pytest.mark.parametrize("ending", ["sent back", "cancelled"])
def test_a_post_the_other_brand_never_accepted_may_be_used_freely(
    client, send, creator, deals, ending
):
    (first_brand, first), (brand, second) = deals
    proof = send(first, content_url=REEL)
    if ending == "sent back":
        url, body = f"proof/{proof['id']}/request-revision", {"note": "Not this one."}
    else:
        # Only the creator may end a deal while a proof waits.
        url, body, first_brand = "withdraw", {"reason": "other"}, creator
    ended = client.post(
        f"{MEMOS_URL}/{first}/{url}", json=body, headers=first_brand.headers
    )
    assert ended.status_code == 200, ended.text

    send(second, content_url=REEL)

    assert seen(client, brand, second) == [False]


@pytest.mark.parametrize("answer", ["approve", "request-revision"])
def test_the_brands_answer_says_it_too(client, send, creator, deals, answer):
    (_, first), (brand, second) = deals
    send(first, content_url=REEL)
    proof = send(second, content_url=REEL, reuse_checked=True)

    answered = client.post(
        f"{MEMOS_URL}/{second}/proof/{proof['id']}/{answer}",
        json=None if answer == "approve" else {"note": "Please post one for us."},
        headers=brand.headers,
    )

    assert answered.status_code == 200, answered.text
    assert answered.json()["used_on_another_deal"] is True


def test_another_creators_proof_is_never_compared(
    client, send, db, clock, creator, deals
):
    """Telling them would tell a stranger's deal exists."""
    other = creator_user(db, clock)
    brand = brand_user(db, clock)
    memo = accepted_memo(client, brand, other)
    send(deals[0][1], content_url=REEL)

    send(memo, other, content_url=REEL)

    assert seen(client, brand, memo) == [False]


def test_a_limited_sign_in_is_neither_asked_nor_told_of_an_older_deal(
    client, db, clock, send, creator, deals
):
    """Being asked would say what the account's owner posted before (AU1). The
    brand, who may have been sent a borrowed post, is still told."""
    (_, older), (brand, newer) = deals
    send(older, content_url=REEL)
    began(db, older, clock.now)
    clock.advance(timedelta(hours=1))
    began(db, newer, clock.now)
    limited = limited_headers(
        db, creator.account_id, opened=clock.now - timedelta(minutes=1), now=clock.now
    )
    body = {"content_url": REEL, "format": "reel", "disclosure_confirmed": True}

    answer = client.post(f"{MEMOS_URL}/{newer}/proof", json=body, headers=limited)
    listed = client.get(f"{MEMOS_URL}/{newer}/proof", headers=limited)

    assert answer.status_code == 201, answer.text
    # Null, not False: it may be on a deal this sign-in is not shown.
    assert answer.json()["used_on_another_deal"] is None
    assert [proof["used_on_another_deal"] for proof in listed.json()] == [None]
    assert seen(client, brand, newer) == seen(client, creator, newer) == [True]


def test_a_limited_brand_is_not_told_there_is_none(client, db, clock, send, deals):
    (_, older), (brand, newer) = deals
    send(older, content_url=REEL)
    began(db, older, clock.now)
    clock.advance(timedelta(hours=1))
    began(db, newer, clock.now)
    send(newer, content_url=REEL, reuse_checked=True)
    limited = limited_headers(
        db, brand.account_id, opened=clock.now - timedelta(minutes=30), now=clock.now
    )

    listed = client.get(f"{MEMOS_URL}/{newer}/proof", headers=limited)

    assert [proof["used_on_another_deal"] for proof in listed.json()] == [None]
    assert seen(client, brand, newer) == [True]


def answer_proof(client, brand, memo_id, proof, action) -> None:
    note = None if action == "approve" else {"note": "Add the ad label, please."}
    answered = client.post(
        f"{MEMOS_URL}/{memo_id}/proof/{proof['id']}/{action}",
        json=note,
        headers=brand.headers,
    )
    assert answered.status_code == 200, answered.text


def test_a_brand_that_asks_for_a_change_still_had_the_post_first(client, send, deals):
    """The post comes back later than the other brand's: that brand is the
    marked one all the same."""
    (first_brand, first), (brand, second) = deals
    proof = send(first, content_url=REEL)
    send(second, content_url=REEL, reuse_checked=True)
    answer_proof(client, first_brand, first, proof, "request-revision")
    # The first deal holds no work now, so nothing is said.
    assert seen(client, brand, second) == [False]

    send(first, content_url=REEL, reuse_checked=True)

    assert seen(client, first_brand, first) == [False, False]
    assert seen(client, brand, second) == [True]


def test_a_brand_sent_the_post_between_two_tries_is_told_once_it_is_back(
    client, send, deals
):
    (first_brand, first), (brand, second) = deals
    answer_proof(
        client, first_brand, first, send(first, content_url=REEL), "request-revision"
    )
    answer_proof(client, brand, second, send(second, content_url=REEL), "approve")

    send(first, content_url=REEL, reuse_checked=True)

    assert seen(client, first_brand, first) == [False, False]
    assert seen(client, brand, second) == [True]


def test_work_a_brand_accepted_counts_though_the_deal_was_cancelled_later(
    client, creator, send, deals
):
    (first_brand, first), (_, second) = deals
    answer_proof(client, first_brand, first, send(first, content_url=REEL), "approve")
    ended = client.post(
        f"{MEMOS_URL}/{first}/withdraw", json={"reason": "other"}, headers=creator.headers
    )
    assert ended.status_code == 200, ended.text

    asked = submit(client, creator, second, content_url=REEL)

    assert_problem(asked, 409, "proof_already_used")


def test_of_two_sent_at_the_same_moment_one_is_marked(client, db, send, deals):
    (first_brand, first), (brand, second) = deals
    send(first, content_url=REEL)
    send(second, content_url=REEL, reuse_checked=True)
    db.execute(update(DeliverableProof).values(created_at=func.now()))

    marked = seen(client, first_brand, first) + seen(client, brand, second)

    assert sorted(marked) == [False, True]


def test_a_file_of_its_own_nobody_could_open_marks_nothing(
    client, db, clock, send, creator, deals
):
    (_, first), (brand, second) = deals
    send(first, file_ids=[uploaded(client, clock, creator, first)])
    send(
        second,
        file_ids=[uploaded(client, clock, creator, second)],
        content_url=OTHER_REEL,
        reuse_checked=True,
    )
    assert seen(client, brand, second) == [True]
    db.execute(
        update(ProofFile)
        .where(ProofFile.deal_memo_id == uuid.UUID(second))
        .values(status="rejected", rejection_reason="not_an_image")
    )

    assert seen(client, brand, second) == [False]


def test_being_asked_leaves_the_deal_as_it_was_and_the_upload_to_use(
    client, db, clock, send, creator, deals
):
    (_, first), (_, second) = deals
    send(first, content_url=REEL)
    upload = uploaded(client, clock, creator, second)
    body = {"content_url": REEL, "file_ids": [upload]}

    let_go = []
    event.listen(db, "after_soft_rollback", lambda *_: let_go.append(True))

    assert_problem(submit(client, creator, second, **body), 409, "proof_already_used")

    # The deal's row was locked to ask, and nobody waits on it.
    assert let_go
    assert send(second, **body, reuse_checked=True)["files"][0]["id"] == upload


def test_a_yes_nobody_asked_for_says_nothing(client, db, send, deals):
    """An app that always sends it must not mark an honest creator, in the
    answer or in the sealed record, which a limited sign-in also reads."""
    brand, memo = deals[0]
    send(memo, content_url=REEL, reuse_checked=True)

    facts = db.scalars(
        select(DealRecordEntry.facts).where(
            DealRecordEntry.deal_memo_id == uuid.UUID(memo),
            DealRecordEntry.kind == "proof_submitted",
        )
    ).one()

    assert seen(client, brand, memo) == [False]
    assert not [name for name in facts if "reuse" in name]


def test_somebody_elses_upload_id_says_nothing_of_the_file(
    client, send, db, clock, creator, deals
):
    """Asked with another's upload, the answer is the usual one for an unknown file."""
    first = deals[0][1]
    send(first, file_ids=[uploaded(client, clock, creator, first)])
    other = creator_user(db, clock)
    theirs = accepted_memo(client, brand_user(db, clock), other)
    upload = uploaded(client, clock, other, theirs)

    answer = submit(client, creator, deals[1][1], file_ids=[upload])

    assert answer.status_code == 422, answer.text
    assert answer.json()["code"] != "proof_already_used"


def test_it_costs_the_same_however_many_deals_or_proofs(
    client, send, db, clock, creator, deals
):
    (brand, memo), _ = deals
    send(memo, content_url=REEL)
    url = f"{MEMOS_URL}/{memo}/proof"
    before = queries_for(client, url, brand.headers)
    for number in range(3):
        another = accepted_memo(client, brand_user(db, clock), creator)
        send(another, content_url=f"https://x.com/meena/status/{number}")

    # One more reads the files of the others, when there are any.
    assert queries_for(client, url, brand.headers) <= before + 1


YOUTUBE = "dQw4w9WgXcQ"
SAME = [
    (
        "https://www.instagram.com/reel/C8a/",
        "https://instagram.com/p/C8a?igsh=x&utm_source=y",
        "https://www.instagram.com/meena.cooks/reel/C8a/",
        "https://m.instagram.com./reels/C8a",
        "https://www.instagram.com/p/C8%61/?img_index=2",
    ),
    (
        f"https://youtu.be/{YOUTUBE}?si=abc",
        f"https://www.youtube.com/watch?v={YOUTUBE}&t=10s",
        f"https://m.youtube.com/shorts/{YOUTUBE}",
        f"https://music.youtube.com/watch?v={YOUTUBE}",
        f"https://youtube.com/live/{YOUTUBE}?feature=share",
        f"https://youtu.be/watch?v={YOUTUBE}",
    ),
    (
        "https://x.com/meena/status/12?s=20&t=ab",
        "https://twitter.com/Meena/status/12",
        "https://x.com/i/web/status/12",
        "https://x.com/meena/status/12/photo/1?z=1",
    ),
    (
        "https://www.threads.net/@m/post/A1",
        "https://threads.com/@m/post/A1/?xmt=1",
        "https://www.threads.net/t/A1",
    ),
    (
        "https://www.facebook.com/permalink.php?story_fbid=1&id=2&mibextid=z",
        "https://m.facebook.com/story.php?id=2&story_fbid=1",
        "https://web.facebook.com/meena/posts/1?__cft__=x",
    ),
    (
        "https://www.facebook.com/reel/77",
        "https://facebook.com/meena/videos/77/",
        "https://facebook.com/meena/videos/pongal-sweets/77/",
        "https://www.facebook.com/watch/?v=77&ref=sharing",
    ),
    (
        "https://www.linkedin.com/posts/meena_market-share-50-activity-7123456789012345678-Ab",
        "https://in.linkedin.com/feed/update/urn:li:activity:7123456789012345678/",
    ),
    ("https://sharechat.com/post/k1?referrer=a", "https://sharechat.com/post/k1"),
    ("https://snapchat.com/spotlight/W7", "https://www.snapchat.com/spotlight/W7?s=1"),
    ("https://fb.watch/a1/", "https://fb.watch/a1?mibextid=z", "https://fb.watch/v/a1"),
]
DIFFERENT = [
    ("https://instagram.com/p/C8a", "https://instagram.com/p/C8A"),
    ("https://instagram.com/stories/meena/1", "https://instagram.com/stories/meena/2"),
    ("https://youtu.be/dQw4w9WgXcQ", "https://youtu.be/dQw4w9WgXcR"),
    (
        "https://youtu.be/watch?v=dQw4w9WgXcQ",
        "https://youtu.be/watch?v=dQw4w9WgXcR",
    ),
    ("https://facebook.com/watch?v=1", "https://facebook.com/watch?v=2"),
    ("https://fb.watch/v/1AbCd/", "https://fb.watch/v/2XyZw/"),
    ("https://facebook.com/m/posts/1", "https://facebook.com/m/posts/2"),
    ("https://x.com/a/status/1", "https://x.com/a/status/2"),
    (
        "https://linkedin.com/posts/m_market-share-50-activity-7123456789012345678-a",
        "https://linkedin.com/posts/m_market-share-50-activity-7123456789012345679-a",
    ),
]
NO_POST = [
    "https://instagram.com/meena/",
    "https://instagram.com/meena/reels/",
    "https://instagram.com/reels/audio/1",
    "https://instagram.com/stories/highlights/17",
    "https://youtube.com/embed/videoseries?list=A",
    "https://instagram.com/explore/tags/reel/recent",
    "https://sharechat.com/video/trending/a",
    "https://fb.watch/v/",
    "https://youtube.com/embed/live_stream?channel=A",
    "https://youtube.com/@meena",
    "https://youtube.com/watch",
    "https://facebook.com/meena",
    "https://linkedin.com/in/meena-share-50",
    "https://x.com/meena",
    "https://elsewhere.example/p/C8a",
]


@pytest.mark.parametrize("links", SAME)
def test_one_post_is_one_however_its_link_was_copied(links):
    named = {same_post(link) for link in links}
    assert len(named) == 1
    assert None not in named


@pytest.mark.parametrize(("one", "other"), DIFFERENT)
def test_two_posts_are_two(one, other):
    assert None not in (same_post(one), same_post(other))
    assert same_post(one) != same_post(other)


@pytest.mark.parametrize("link", NO_POST)
def test_a_page_that_is_no_one_post_is_never_called_the_same(link):
    assert same_post(link) is None


@given(st.sampled_from(CONTENT_HOSTS), st.text(max_size=60), st.text(max_size=40))
def test_no_link_breaks_it(host, path, query):
    same_post(f"https://{host}/{path}?{query}")
