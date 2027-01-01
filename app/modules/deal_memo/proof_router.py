"""Proof endpoints: the creator shows the work, the brand reviews it (D-024, D-025)."""

import uuid
from collections.abc import Sequence
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator
from sqlalchemy.orm import Session

from app.core.errors import ResponseDocs, problem_doc
from app.core.idempotent_route import IdempotentRoute
from app.core.links import ContentLink
from app.core.literals import ensure_same_values
from app.core.rate_limit import per_account, rate_limit, shared_rate_limit
from app.core.storage import FileStore, get_file_store
from app.core.text_flags import FieldFlag, field_flags
from app.db.session import get_db
from app.modules.auth.dependencies import CurrentAccount, LimitedSince, get_now
from app.modules.campaigns.dependencies import CurrentCreatorProfile
from app.modules.deal_memo import (
    proof_file_service,
    proof_reading_service,
    proof_reuse,
    proof_rules,
    proof_service,
)
from app.modules.deal_memo.dependencies import (
    BrandMemo,
    CreatorMemo,
    DeliveryMemo,
    party_memo,
)
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.proof_models import (
    MAX_FILES_PER_PROOF,
    MAX_PROOF_FILE_BYTES,
    NOTE_MAX_LENGTH,
    PROOF_FILE_REJECTIONS,
    PROOF_FILE_STATUSES,
    PROOF_FILE_TYPES,
    PROOF_FORMATS,
    PROOF_STATUSES,
    URL_MAX_LENGTH,
    DeliverableProof,
)
from app.modules.deal_memo.proof_reading_models import (
    CREATOR_NOTE_MAX_LENGTH,
    READING_METRICS,
    ProofFileReading,
)

WRITE_LIMIT = "30 per minute"
READ_LIMIT = "60 per minute"
# Per person, not per address (D-065): a proof takes at most 10 files, so 30
# an hour covers three full attempts and stops anyone filling the bucket.
UPLOAD_LIMIT = "30 per hour"
# Counted once across proof and draft uploads (item 27, piece 2).
UPLOAD_SCOPE = "file-uploads"

router = APIRouter(
    prefix="/api/v1/deal-memos", tags=["proof"], route_class=IdempotentRoute
)

ProofFormat = Literal["post", "reel", "story", "video", "other"]
ProofStatus = Literal["submitted", "approved", "revision_requested"]

ensure_same_values("ProofFormat", ProofFormat, PROOF_FORMATS)
ensure_same_values("ProofStatus", ProofStatus, PROOF_STATUSES)
ProofFileType = Literal["image/jpeg", "image/png", "image/webp"]
ProofFileStatus = Literal["pending", "attached", "cleaned", "rejected"]
ensure_same_values("ProofFileType", ProofFileType, PROOF_FILE_TYPES)
ensure_same_values("ProofFileStatus", ProofFileStatus, PROOF_FILE_STATUSES)
ProofFileRejection = Literal[
    "fingerprint_mismatch", "not_an_image", "too_many_pixels", "missing"
]
ensure_same_values("ProofFileRejection", ProofFileRejection, PROOF_FILE_REJECTIONS)

MemoId = Annotated[uuid.UUID, Path(description="The memo's id")]
ProofId = Annotated[uuid.UUID, Path(description="The proof submission's id")]
FileId = Annotated[uuid.UUID, Path(description="The proof file's id")]
ReadingMetric = Literal[
    "views", "reach", "impressions", "likes", "comments", "saves", "shares"
]
ensure_same_values("ReadingMetric", ReadingMetric, READING_METRICS)

_COMMON_ERRORS: ResponseDocs = {
    401: problem_doc("No access token, or it is invalid or expired"),
    403: problem_doc("This account type cannot use this endpoint"),
    404: problem_doc("No such memo, or it is not yours"),
    429: problem_doc("Too many requests; see the Retry-After header"),
}


class ProofCreate(BaseModel):
    """What the creator submits: a link, files, or both (D-065).

    A link proves the post is live; files survive it being deleted and show
    reach and insights, which have no link.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    content_url: Annotated[
        ContentLink | None,
        Field(
            pattern=r"^https://.+",
            max_length=URL_MAX_LENGTH,
            description="Public link to the live post",
            examples=["https://www.instagram.com/reel/abc123/"],
        ),
    ] = None
    file_ids: Annotated[
        list[uuid.UUID],
        Field(
            max_length=MAX_FILES_PER_PROOF,
            description=(
                f"Up to {MAX_FILES_PER_PROOF} finished uploads from "
                "`POST /deal-memos/{memo_id}/proof/uploads`, in the order to show them"
            ),
        ),
    ] = []
    format: ProofFormat
    note: Annotated[str | None, Field(max_length=NOTE_MAX_LENGTH)] = None
    disclosure_confirmed: bool = False
    reuse_checked: Annotated[
        bool,
        Field(
            description=(
                "Send true after `proof_already_used`, once the creator has "
                "looked: the post or file is on another of their deals, and the "
                "brand is told that it is, never which"
            )
        ),
    ] = False

    @model_validator(mode="after")
    def some_evidence(self) -> ProofCreate:
        if not self.content_url and not self.file_ids:
            raise ValueError("give content_url, file_ids, or both")
        if len(set(self.file_ids)) != len(self.file_ids):
            raise ValueError("each file may appear once")
        return self


class ProofUploadCreate(BaseModel):
    """The file the creator is about to upload, described before it is sent."""

    model_config = ConfigDict(extra="forbid")

    content_type: ProofFileType
    size_bytes: Annotated[
        int,
        Field(ge=1, le=MAX_PROOF_FILE_BYTES, description="Exact size, in bytes"),
    ]
    sha256: Annotated[
        str,
        Field(
            pattern=r"^[0-9a-f]{64}$",
            description="SHA-256 of the file, lowercase hex. Storage refuses any other file",
            examples=["9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"],
        ),
    ]


class ProofUploadRead(BaseModel):
    """Where and how to upload: POST every one of `fields`, then the file, to `url`."""

    upload_id: uuid.UUID = Field(description="Give this in `file_ids` when submitting")
    url: str
    fields: dict[str, str] = Field(
        description="Send each as a form field, unchanged, before the file itself"
    )
    expires_at: datetime


class ProofFileSummary(BaseModel):
    """A file on a proof. `cleaned` is the only state a brand can open."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    content_type: ProofFileType
    size_bytes: int
    status: ProofFileStatus


class ProofFileView(BaseModel):
    """A file on a proof, and a link to open it once it has been cleaned."""

    id: uuid.UUID
    content_type: ProofFileType
    size_bytes: int = Field(description="The size of what the link opens")
    status: ProofFileStatus
    rejection_reason: ProofFileRejection | None = Field(
        description="Why a rejected file cannot be shown"
    )
    url: str | None = Field(
        description=(
            "Opens the cleaned image. Only cleaned files have one. It works for "
            "a few minutes and must not be stored: ask again for a fresh one"
        )
    )
    url_expires_at: datetime | None
    reading: ProofReadingView | None = Field(
        description="The numbers read from this screenshot, once read. Empty until then"
    )


class ProofReadingNumbers(BaseModel):
    views: int | None
    reach: int | None
    impressions: int | None
    likes: int | None
    comments: int | None
    saves: int | None
    shares: int | None


class ProofReadingChecks(BaseModel):
    """Plain rules against facts we hold. Empty means nothing to compare."""

    handle_matches: bool | None = Field(
        description="The handle on the screenshot is the creator's linked channel"
    )
    date_within_deal: bool | None = Field(
        description=(
            "The post date is on or after the day the memo was accepted, "
            "and not in the future"
        )
    )
    numbers_consistent: bool | None = Field(
        description=(
            "Likes, comments, saves, shares and reach are not above views, "
            "and, on Instagram, reach is not above impressions, allowing for the "
            "rounding of a count shown shortened (12.3K)"
        )
    )


class ProofReadingView(BaseModel):
    """What a proof screenshot said, read by AI and checked by us (D-070).

    **Read from a screenshot, never verified.** A screenshot can be edited;
    the checks say whether it agrees with what we hold, not that it is true.
    """

    source: Literal["read_from_screenshot"] = Field(
        description="Always this: the numbers come from the creator's screenshot"
    )
    status: Literal["read", "no_numbers"] = Field(
        description="`no_numbers`: not an insights screen, or one showing none"
    )
    platform: Literal["instagram", "youtube", "other"] | None
    handle: str | None
    post_date: date | None
    numbers: ProofReadingNumbers
    abbreviated: list[ReadingMetric] = Field(
        description="Shown abbreviated on screen (such as 12.5K), so not exact"
    )
    checks: ProofReadingChecks
    stated_followers: int | None = Field(
        description="What the creator said about this channel when it was read"
    )
    stated_average_views: int | None
    views_against_stated: float | None = Field(
        description=(
            "Views read (or reach, when views are not shown) over the creator's "
            "stated average views: 1.0 is what they claim, 9.0 nine times it"
        )
    )
    creator_marked_at: datetime | None = Field(
        description="When the creator said this reading is wrong; kept beside it"
    )
    creator_note: str | None
    read_at: datetime


class MisreadMark(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    note: Annotated[
        str,
        Field(
            min_length=5,
            max_length=CREATOR_NOTE_MAX_LENGTH,
            description="What is wrong, in the creator's words",
            examples=["Reach is 31,040, not 31,400."],
        ),
    ]


def reading_view(row: ProofFileReading | None) -> ProofReadingView | None:
    if row is None:
        return None
    return ProofReadingView.model_validate(
        {
            "source": "read_from_screenshot",
            "status": row.status,
            "platform": row.platform,
            "handle": row.handle,
            "post_date": row.post_date,
            "numbers": {metric: getattr(row, metric) for metric in READING_METRICS},
            "abbreviated": list(row.abbreviated),
            "checks": {
                "handle_matches": row.handle_matches,
                "date_within_deal": row.date_within_deal,
                "numbers_consistent": row.numbers_consistent,
            },
            "stated_followers": row.stated_followers,
            "stated_average_views": row.stated_average_views,
            "views_against_stated": proof_reading_service.views_against_stated(row),
            "creator_marked_at": row.creator_marked_at,
            "creator_note": row.creator_note,
            "read_at": row.read_at,
        }
    )


class RevisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    note: Annotated[
        str,
        Field(
            min_length=5,
            max_length=NOTE_MAX_LENGTH,
            examples=["The ad label is missing from the caption."],
        ),
    ]


class ProofRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    deal_memo_id: uuid.UUID
    content_url: str | None
    files: list[ProofFileSummary]
    format: ProofFormat
    note: str | None
    disclosure_confirmed: bool
    status: ProofStatus
    approved_at: datetime | None
    auto_approved: bool
    changes_can_be_asked: bool = Field(
        default=False,
        description=(
            "Whether the brand can still ask for changes: while it waits for "
            "review, and once the agreed window is over only one more time (D-252). "
            "False: it can approve, or let it be approved"
        ),
    )
    revision_note: str | None
    sent_back_unopened: bool = Field(
        default=False,
        description=(
            "Sent back by us, not the brand: every file in it was refused and it "
            "had no link, so nobody could open it. The creator sends it again; it "
            "uses up none of the brand's requests (D-252)"
        ),
    )
    used_on_another_deal: bool | None = Field(
        default=None,
        description=(
            "The creator had already given this post, or one of these files, as "
            "proof on another deal. Not wrong by itself: two brands can agree to "
            "share a post. Never says which deal. A cropped or re-saved copy is "
            "not noticed. Null on a limited sign-in when no deal it may see has the "
            "post: an older one might (D-267)"
        ),
    )
    content_removed_on: datetime | None
    created_at: datetime
    updated_at: datetime

    @computed_field(  # type: ignore[prop-decorator]  # pydantic documents this
        description=(
            "Warnings on the free text above, worked out on every read: a request "
            "for money from a creator, or contact details before a deal is agreed "
            "(item 60). Show each beside its field; never hide the text"
        )
    )
    @property
    def text_flags(self) -> list[FieldFlag]:
        # A revision note is the brand writing to the creator mid-deal.
        return field_flags(
            {"revision_note": self.revision_note}, money=True, contact=False
        )


def _reuse_said(
    proof: DeliverableProof, reused: set[uuid.UUID], limited_since: datetime | None
) -> bool | None:
    """Null, not False, to a sign-in that may not see every deal (AU1)."""
    if proof.id in reused:
        return True
    return False if limited_since is None else None


def _read(
    memo: DealMemo,
    proof: DeliverableProof,
    history: Sequence[DeliverableProof],
    now: datetime,
    *,
    limited_since: datetime | None,
    reused: set[uuid.UUID],
) -> ProofRead:
    can_ask = proof_rules.may_ask_for_changes(memo, proof, history, now)
    return ProofRead.model_validate(proof).model_copy(
        update={
            "changes_can_be_asked": can_ask,
            "used_on_another_deal": _reuse_said(proof, reused, limited_since),
            "sent_back_unopened": proof.status == "revision_requested"
            and proof.revision_note is None
            and proof_rules.cannot_be_opened(proof),
        }
    )


def _decided(
    db: Session,
    memo: DealMemo,
    proof: DeliverableProof,
    limited_since: datetime | None,
) -> ProofRead:
    """A proof the brand has just answered."""
    return ProofRead.model_validate(proof).model_copy(
        update={
            "used_on_another_deal": _reuse_said(
                proof, proof_reuse.used_before(db, memo, limited_since), limited_since
            )
        }
    )


@router.post(
    "/{memo_id}/proof/uploads",
    status_code=status.HTTP_201_CREATED,
    response_model=ProofUploadRead,
    summary="Start uploading a proof file",
    description=(
        "Describe a screenshot or photo (type, exact size, SHA-256) and get a "
        "signed form to upload it **straight to storage**, valid for 10 "
        "minutes. Storage refuses any file that does not match the "
        "description. Then give `upload_id` in `file_ids` when submitting proof."
        "\n\nJPEG, PNG or WebP, up to 10 MB. Only the creator, only on an "
        "accepted memo, at most 20 unfinished uploads per memo, 30 an hour per "
        "account, both counted with draft uploads. A proof upload joins only a "
        "proof. Every image is cleaned of location and hidden data before a "
        "brand can see it."
    ),
    responses={
        **_COMMON_ERRORS,
        409: problem_doc("The memo is not accepted, or too many uploads are unfinished"),
        422: problem_doc("The type, size or fingerprint is invalid"),
        503: problem_doc(
            "File uploads are not available right now, or storage did not answer "
            "(`storage_unavailable`); try again"
        ),
    },
)
@shared_rate_limit(UPLOAD_LIMIT, scope=UPLOAD_SCOPE, key=per_account)
def start_proof_upload(
    request: Request,
    body: ProofUploadCreate,
    memo: DeliveryMemo,
    creator: CurrentCreatorProfile,
    store: Annotated[FileStore, Depends(get_file_store)],
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> ProofUploadRead:
    requested = proof_file_service.request_upload(
        db,
        store,
        memo,
        creator.account_id,
        content_type=body.content_type,
        size_bytes=body.size_bytes,
        sha256=body.sha256,
        now=now,
    )
    return ProofUploadRead(
        upload_id=requested.file.id,
        url=requested.form.url,
        fields=requested.form.fields,
        expires_at=requested.form.expires_at,
    )


@router.post(
    "/{memo_id}/proof",
    status_code=status.HTTP_201_CREATED,
    response_model=ProofRead,
    summary="Submit proof of the work",
    description=(
        "The creator gives the public link to the live post, files uploaded "
        "through `POST .../proof/uploads`, or both. Each file's fingerprint is "
        "sealed into the deal record with the proof. Submitting also marks "
        "that work has started, which decides how a later cancellation counts. "
        "One submission waits for review at a time. A post or file the creator gave "
        "on another deal is asked about first (`proof_already_used`)."
    ),
    responses={
        **_COMMON_ERRORS,
        409: problem_doc(
            "The memo is not accepted, proof is already waiting, a file has not "
            "finished uploading, or the post or a file is on another of your deals"
        ),
        422: problem_doc(
            "A field is missing or invalid, there is neither a link nor a file, "
            "or a file is not one of your uploads for this deal"
        ),
        503: problem_doc(
            "File uploads are not available right now, or storage did not answer "
            "(`storage_unavailable`): nothing was submitted; try again"
        ),
    },
)
@rate_limit(WRITE_LIMIT)
def submit_proof(
    request: Request,
    response: Response,
    body: ProofCreate,
    memo: DeliveryMemo,
    creator: CurrentCreatorProfile,
    limited_since: LimitedSince,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> ProofRead:
    fields = body.model_dump(exclude={"file_ids", "reuse_checked"})
    if body.file_ids:
        # The store is asked for only when there are files, so a link-only
        # proof still works on a server whose uploads are unavailable.
        proof = proof_service.submit_proof(
            db,
            memo,
            fields,
            now,
            store=get_file_store(),
            file_ids=body.file_ids,
            uploader_account_id=creator.account_id,
            reuse_checked=body.reuse_checked,
            limited_since=limited_since,
        )
    else:
        proof = proof_service.submit_proof(
            db,
            memo,
            fields,
            now,
            reuse_checked=body.reuse_checked,
            limited_since=limited_since,
        )
    response.headers["Location"] = f"/api/v1/deal-memos/{memo.id}/proof/{proof.id}"
    history = proof_service.list_for_memo(db, memo, now)
    reused = proof_reuse.used_before(db, memo, limited_since)
    return _read(memo, proof, history, now, limited_since=limited_since, reused=reused)


@router.get(
    "/{memo_id}/proof",
    response_model=list[ProofRead],
    summary="List proof for a memo",
    description=(
        "Both sides see the same submissions, newest first. A submission whose "
        "approval window has passed is settled as automatically approved when read, "
        "never sooner than two whole days in Tamil Nadu after there was something "
        "in it to open (D-252)."
    ),
    responses=_COMMON_ERRORS,
)
@rate_limit(READ_LIMIT)
def list_proof(
    request: Request,
    memo_id: MemoId,
    account: CurrentAccount,
    limited_since: LimitedSince,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> list[ProofRead]:
    memo = party_memo(db, request, memo_id, account)
    history = proof_service.list_for_memo(db, memo, now)
    reused = proof_reuse.used_before(db, memo, limited_since)
    return [
        _read(memo, proof, history, now, limited_since=limited_since, reused=reused)
        for proof in history
    ]


@router.get(
    "/{memo_id}/proof/{proof_id}/files",
    response_model=list[ProofFileView],
    summary="Open the files on a proof",
    description=(
        "Every file on the proof, in the order the creator chose, each cleaned one with a link "
        "to open it, valid for 5 minutes. Only the brand and the creator on the "
        "deal can ask. A file still being cleaned has no link yet; it is usually "
        "ready within a minute. Only the cleaned copy is ever shown, to either "
        "side: the original, with its location data, is never served."
    ),
    responses={
        **_COMMON_ERRORS,
        404: problem_doc("No such memo or proof, or it is not yours"),
        503: problem_doc(
            "File uploads are not available right now, or storage did not answer "
            "(`storage_unavailable`); try again"
        ),
    },
)
@rate_limit(READ_LIMIT, key=per_account)
def view_proof_files(
    request: Request,
    response: Response,
    memo_id: MemoId,
    proof_id: ProofId,
    account: CurrentAccount,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> list[ProofFileView]:
    memo = party_memo(db, request, memo_id, account)
    proof = proof_service.get_for_memo(db, memo, proof_id, now)
    files = list(proof.files)
    readings = proof_reading_service.shown_readings(db, [file.id for file in files])
    # Asked for only when something can be opened, as when submitting.
    store = get_file_store() if proof_file_service.has_viewable(files) else None
    # Each link opens a private file on its own: never kept by a browser
    # or a proxy.
    response.headers["Cache-Control"] = "no-store"
    return [
        ProofFileView.model_validate(
            {
                "id": view.file.id,
                "content_type": view.file.content_type,
                "size_bytes": view.file.clean_size_bytes or view.file.size_bytes,
                "status": view.file.status,
                "rejection_reason": view.file.rejection_reason,
                "url": view.url,
                "url_expires_at": view.expires_at,
                "reading": reading_view(readings.get(view.file.id)),
            }
        )
        for view in proof_file_service.view_links(store, files, now)
    ]


@router.post(
    "/{memo_id}/proof/{proof_id}/files/{file_id}/reading/mark",
    response_model=ProofReadingView,
    summary="Say a reading is wrong",
    description=(
        "The creator marks the numbers read from their screenshot as misread, "
        "with a note. The note is kept beside the reading for both sides to see, "
        "never in place of it. Once per reading, and only on numbers that were read."
    ),
    responses={
        **_COMMON_ERRORS,
        404: problem_doc("No such memo or proof, or that file on it has not been read"),
        409: problem_doc("No numbers were read, or this reading is already marked"),
        422: problem_doc("The note is missing, too short or too long"),
    },
)
@rate_limit(WRITE_LIMIT)
def mark_reading_misread(
    request: Request,
    body: MisreadMark,
    proof_id: ProofId,
    file_id: FileId,
    memo: CreatorMemo,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> ProofReadingView:
    proof = proof_service.get_for_memo(db, memo, proof_id, now)
    row = proof_reading_service.mark_misread(db, proof, file_id, body.note, now)
    view = reading_view(row)
    if view is None:  # pragma: no cover - mark_misread always returns a row
        raise RuntimeError("a marked reading must exist")
    return view


@router.post(
    "/{memo_id}/proof/{proof_id}/approve",
    response_model=ProofRead,
    summary="Approve the proof",
    description=(
        "The brand accepts the work. Approval starts the payment clock: payment "
        "is due the agreed number of days after this moment (D-027)."
    ),
    responses={
        **_COMMON_ERRORS,
        409: problem_doc("This proof has already been reviewed, or the deal has ended"),
    },
)
@rate_limit(WRITE_LIMIT)
def approve_proof(
    request: Request,
    proof_id: ProofId,
    memo: BrandMemo,
    limited_since: LimitedSince,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> ProofRead:
    proof = proof_service.get_for_memo(db, memo, proof_id, now)
    return _decided(
        db, memo, proof_service.approve_proof(db, memo, proof, now), limited_since
    )


@router.post(
    "/{memo_id}/proof/{proof_id}/request-revision",
    response_model=ProofRead,
    summary="Ask the creator to fix the proof",
    description=(
        "Sends it back with a reason, so the creator can submit again. Only the "
        "first request restarts the approval window (D-025). Once the agreed "
        "window is over, changes can be asked for one more time (D-252)."
    ),
    responses={
        **_COMMON_ERRORS,
        409: problem_doc(
            "This proof has already been reviewed, the deal has ended, or the one "
            "request left after the agreed window is used"
        ),
        422: problem_doc("The note is missing or too short"),
    },
)
@rate_limit(WRITE_LIMIT)
def request_revision(
    request: Request,
    body: RevisionRequest,
    proof_id: ProofId,
    memo: BrandMemo,
    limited_since: LimitedSince,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> ProofRead:
    proof = proof_service.get_for_memo(db, memo, proof_id, now)
    return _decided(
        db,
        memo,
        proof_service.request_revision(db, memo, proof, body.note, now),
        limited_since,
    )
