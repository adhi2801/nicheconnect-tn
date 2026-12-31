"""The same post or file given as proof on more than one of a creator's deals
(item 169, D-267).

One reel sent to two brands is one piece of work paid for twice, and neither
brand could see it. The creator is asked to check before it is sent, and the
brand is told. It is never refused for good: two brands can have agreed to
share a post, and a monthly insights screenshot can honestly serve two deals.

The brand learns only that there is another deal, never whose or which. The
deal that had the post first is not marked, even when its brand asked for a
change and the post came back later. Nothing is stored, so what a brand reads
stays right when the other deal changes, and when two were sent at the same
moment and neither could see the other.

What it cannot see: a file cropped or saved again, a post uploaded twice, a
link in a form we do not know, and the same post given by two creators.
"""

import re
import uuid
from collections import defaultdict
from collections.abc import Collection
from datetime import datetime
from typing import NamedTuple
from urllib.parse import parse_qsl, unquote, urlsplit

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.modules.campaigns.models import Application
from app.modules.deal_memo.deal_seal import deal_began_since
from app.modules.deal_memo.exceptions import ProofAlreadyUsed
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.proof_models import DeliverableProof, ProofFile

# One site under several names.
_SITES = {
    "instagram.com": "instagram",
    "youtube.com": "youtube",
    "youtu.be": "youtu.be",
    "facebook.com": "facebook",
    "fb.watch": "fb.watch",
    "x.com": "x",
    "twitter.com": "x",
    "linkedin.com": "linkedin",
    "threads.net": "threads",
    "threads.com": "threads",
    "sharechat.com": "sharechat",
    "snapchat.com": "snapchat",
}
# How each site's path names one post: the groups are its name. X goes by the
# number alone, whoever's name is in the link (bram.us, 22 November 2017).
_POST = {
    "instagram": re.compile(
        r"^(?:(?:[^/]+/)?(?:p|reels?|tv)/(?!audio(?:/|$))"
        r"|stories/(?!highlights/)[^/]+/)([^/]+)"
    ),
    "youtube": re.compile(
        # A playlist and a channel's live page, each as long as a video's name.
        r"^(?:shorts|live|embed|v)/(?!videoseries|live_stream)([\w-]{11})(?:/|$)"
    ),
    "youtu.be": re.compile(r"^([\w-]{11})(?:/|$)"),
    "facebook": re.compile(
        r"(?:^|/)(?:(?:reel|videos)/(?:[^/]+/)?(\d+)$"
        r"|(?:posts|permalink)/(?:[^/]+/)?(\w+)$|(share/(?:[a-z]/)?\w+)$)"
    ),
    "fb.watch": re.compile(r"^(?:[a-z]/)?([^/]{2,})$"),
    "x": re.compile(r"(?:^|/)status(?:es)?/(\d+)"),
    # LinkedIn numbers one post more than once, so the kind is part of the name.
    # Its numbers are long; "market-share-50" is a title.
    "linkedin": re.compile(r"((?:activity|ugcPost|share)[-:]\d{15,})|^(pulse/[^/]+)"),
    "threads": re.compile(r"(?:^|/)(?:post|t)/([^/]+)"),
    "sharechat": re.compile(r"^(?:post|video)/([^/]+)$"),
    "snapchat": re.compile(r"(?:^|/)spotlight/([^/]+)"),
}


def same_post(url: str) -> str | None:
    """The one post a link names, however it was copied: equal for two links to
    the same post. None when it names no post, or in no way we know: two of
    those are never called the same, since that would accuse somebody."""
    parts = urlsplit(url)
    host = (parts.hostname or "").rstrip(".")
    site = next(
        (name for known, name in _SITES.items() if f".{host}".endswith(f".{known}")), None
    )
    if site is None:
        return None
    path = unquote(parts.path).strip("/")
    query = dict(parse_qsl(parts.query))
    post = None
    if site in {"youtube", "youtu.be", "facebook"} and path == "watch":
        post = query.get("v")
    elif site == "facebook" and path in {"permalink.php", "story.php"}:
        post = query.get("story_fbid")
    elif found := _POST[site].search(path):
        post = next(name for name in found.groups() if name is not None)
    if not post:
        return None
    if site == "linkedin":
        post = post.replace(":", "-")
    return f"{site.replace('youtu.be', 'youtube')}/{post}"


class _Given(NamedTuple):
    """One proof, as far as a reuse goes: which deal's, when it came, whether it
    stands as work done, and what it shows: its post, and each file somebody
    could open."""

    deal_id: uuid.UUID
    came: tuple[datetime, uuid.UUID]
    stands: bool
    marks: set[str]


def _given_by_creator(
    db: Session, memo: DealMemo, limited_since: datetime | None
) -> list[_Given]:
    """Every proof this creator gave, on this deal and the others. Two queries, of
    only the columns compared: a busy creator has hundreds. A limited sign-in is
    asked and told nothing that rests on a deal begun before it (AU1)."""
    creator = (
        select(Application.creator_id)
        .where(Application.id == memo.application_id)
        .scalar_subquery()
    )
    seen = (
        Application.creator_id == creator,
        or_(DealMemo.id == memo.id, deal_began_since(limited_since)),
    )
    proofs = db.execute(
        select(
            DealMemo.id,
            DealMemo.status,
            DeliverableProof.id,
            DeliverableProof.created_at,
            DeliverableProof.status,
            DeliverableProof.content_url,
        )
        .join(DealMemo, DealMemo.id == DeliverableProof.deal_memo_id)
        .join(Application, Application.id == DealMemo.application_id)
        .where(*seen)
    ).all()
    files: dict[uuid.UUID | None, set[str]] = defaultdict(set)
    for proof_id, sha256 in db.execute(
        select(ProofFile.proof_id, ProofFile.sha256)
        .join(DeliverableProof, DeliverableProof.id == ProofFile.proof_id)
        .join(DealMemo, DealMemo.id == DeliverableProof.deal_memo_id)
        .join(Application, Application.id == DealMemo.application_id)
        .where(ProofFile.status != "rejected", *seen)
    ):
        files[proof_id].add(sha256)
    return [
        _Given(
            deal_id,
            (created_at, proof_id),
            # Not one sent back, nor one left on a deal that ended before the
            # brand approved it.
            status == "approved" or (status == "submitted" and deal != "cancelled"),
            files[proof_id] | _post_of(url),
        )
        for deal_id, deal, proof_id, created_at, status, url in proofs
    ]


def _post_of(url: str | None) -> set[str]:
    post = None if url is None else same_post(url)
    return set() if post is None else {post}


def refuse_unchecked(
    db: Session,
    memo: DealMemo,
    *,
    content_url: str | None,
    file_ids: Collection[uuid.UUID],
    limited_since: datetime | None,
) -> None:
    """Raise ProofAlreadyUsed when the post or a file is on another of the
    creator's deals. Only uploads for this deal are looked at: any other id is
    refused later, as an unknown file."""
    mine = _post_of(content_url)
    if file_ids:
        mine |= set(
            db.scalars(
                select(ProofFile.sha256).where(
                    ProofFile.id.in_(file_ids), ProofFile.deal_memo_id == memo.id
                )
            )
        )
    if any(
        other.stands and other.deal_id != memo.id and mine & other.marks
        for other in _given_by_creator(db, memo, limited_since)
    ):
        raise ProofAlreadyUsed(
            "You gave this post or file as proof on another deal. If this brand "
            "agreed to that, send it again with `reuse_checked`: the brand is told "
            "it was used on another deal, not which."
        )


def used_before(
    db: Session, memo: DealMemo, limited_since: datetime | None
) -> set[uuid.UUID]:
    """Which of this deal's proofs share a post or a file with another of the
    creator's deals that had it first, and where it still stands. Two queries,
    however many proofs."""
    given = _given_by_creator(db, memo, limited_since)
    # When each deal first had each mark, sent back since or not: a brand that
    # asks for a new caption still had the post first.
    first: dict[tuple[uuid.UUID, str], tuple[datetime, uuid.UUID]] = {}
    for proof in given:
        for mark in proof.marks:
            key = (proof.deal_id, mark)
            first[key] = min(first.get(key, proof.came), proof.came)
    # And which of the deals where it still stands had it first.
    earliest: dict[str, tuple[datetime, uuid.UUID]] = {}
    for proof in given:
        if proof.stands:
            for mark in proof.marks:
                came = first[proof.deal_id, mark]
                earliest[mark] = min(earliest.get(mark, came), came)
    return {
        proof.came[1]
        for proof in given
        if proof.deal_id == memo.id
        and any(
            mark in earliest and earliest[mark] < first[memo.id, mark]
            for mark in proof.marks
        )
    }
