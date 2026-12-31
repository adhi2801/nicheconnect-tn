"""Cleaning proof files before a brand sees them (D-065, decision 1).

A photo carries more than pixels: GPS location, the phone's make and serial
number, the time it was taken, sometimes a thumbnail of the uncropped
original. A proof photo is often taken at home. So every image is decoded and
encoded again from its pixels alone, and only that clean copy is kept.

What is checked, in order, and why:

1. **The bytes are the ones declared.** S3 enforced the fingerprint on
   upload; hashing again here means nothing rests on that alone.
2. **It is the image type declared**, read from the bytes, not trusted from
   the name. A file that only claims to be a PNG is refused.
3. **It is not absurdly large** in pixels, checked from the header before
   anything is decoded: a small file can declare an enormous image and
   exhaust memory (a "decompression bomb").

Then the image is turned the right way up (phones store rotation as
metadata, which is about to be removed), scaled to at most 4096 pixels on
its longest side (more than any screen shows; less memory, less storage),
and saved with nothing of its own but its pixels: words can still be hidden in
the pixels themselves, which no copy that keeps the picture can stop. A colour profile has room
for words, so a phone's wide colours are kept with a profile of ours instead
(`display_p3`). See-through parts are laid on white, or on grey when
all there is to see is white: what lies under them is
still in the file, so a part rubbed out before uploading would reach the brand,
and each screen would show them on a background of its own.

The order of writes makes a crash harmless: the clean copy is written under
a key fixed by the file's id, so a rerun overwrites it; the database and
the deal record change in one transaction; the original is deleted last,
and one left behind by a crash expires under the bucket's rule for
abandoned uploads.
"""

import hashlib
import io
import logging
import uuid
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deadline import Deadline
from app.core.job_runs import within_budget
from app.core.storage import FileStore
from app.modules.deal_memo import display_p3, proof_service
from app.modules.deal_memo import record_service as record
from app.modules.deal_memo.draft_models import ContentDraft
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.proof_models import MAX_PROOF_FILE_BYTES, ProofFile

logger = logging.getLogger(__name__)

Clock = Callable[[], datetime]

CLEAN_PREFIX = "proof-files/clean"
# 50 megapixels: above every phone photo but the rare 108 and 200 MP modes,
# which a creator does not need for proof. Checked before decoding.
MAX_PIXELS = 50_000_000
MAX_SIDE = 4096
JPEG_QUALITY = 90
WEBP_QUALITY = 90

# What the bytes say they are, against what the upload declared. MPO is the
# multi-picture JPEG some phones write; it is a JPEG to every viewer.
DETECTED_TYPES = {
    "JPEG": "image/jpeg",
    "MPO": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}
EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
# Pillow is told to try only these, so a file of any other kind (TIFF, BMP,
# GIF, PSD...) is never parsed at all, not parsed and then refused: Pillow's
# other decoders stay out of reach of anything a creator uploads (D-237).
# Pillow has no reader named MPO: its JPEG reader opens an MPO too.
PILLOW_FORMATS = ("JPEG", "PNG", "WEBP")

# The job runs every minute. A file still waiting after this long means
# checking has stopped, and until it runs again its creator is not paid (D-252).
STUCK_AFTER = timedelta(hours=1)

CLEANED = "cleaned"
REJECTED = "rejected"
SKIPPED = "skipped"
FAILED = "failed"


class Refused(Exception):
    """This file cannot be shown; `reason` is one of PROOF_FILE_REJECTIONS."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Cleaned:
    data: bytes
    sha256: str


def _plain(image: Image.Image) -> Image.Image:
    """The image as greys or as red, green and blue, see-through or not.

    A palette goes, unused colours and all: they have room for words too.
    Sixteen-bit greys are scaled to eight, which a plain conversion would clip.
    """
    if image.mode.startswith("I"):
        return image.point(lambda grey: grey * (1 / 257) + 0.5).convert("L")
    wanted = "RGBA" if image.has_transparency_data else _SOLID.get(image.mode, "RGB")
    return image if image.mode == wanted else image.convert(wanted)


# The solid pictures that are greys; every other becomes red, green and blue.
_SOLID = {"1": "L", "L": "L"}

# Above this a grey reads as white on white.
NEARLY_WHITE = 230
# White on this grey has the 4.5 to 1 contrast WCAG 2.2 asks of text.
BEHIND_WHITE = (118, 118, 118)


def _solid(image: Image.Image) -> Image.Image:
    """The image with nothing see-through left: laid on white, or on grey when
    all there is to see is white, which would vanish."""
    if image.mode != "RGBA":
        return image
    # How much of each grey is seen: what is see-through is not counted.
    seen = image.convert("L").histogram(image.getchannel("A").point(_mostly_solid))
    darker = sum(seen[:NEARLY_WHITE])
    vanishes = darker * 100 < sum(seen)
    behind = Image.new("RGBA", image.size, BEHIND_WHITE if vanishes else "white")
    behind.alpha_composite(image)
    return behind.convert("RGB")


def _mostly_solid(alpha: int) -> int:
    return 255 if alpha >= 128 else 0


def clean_image(data: bytes, content_type: str) -> Cleaned:
    """The same picture, right way up, solid, with nothing of the file's but pixels.

    Pure: bytes in, bytes out, so it is tested without a database or a store.
    """
    try:
        with warnings.catch_warnings():
            # Pillow only warns about a large image; here that is a refusal.
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=PILLOW_FORMATS) as opened:
                if DETECTED_TYPES.get(opened.format or "") != content_type:
                    raise Refused("not_an_image")
                width, height = opened.size
                if width * height > MAX_PIXELS:
                    raise Refused("too_many_pixels")
                if content_type == "image/jpeg":
                    # Decode a large JPEG at a reduced scale directly: far
                    # less memory than decoding in full and shrinking after.
                    opened.draft("RGB", (MAX_SIDE, MAX_SIDE))
                opened.load()
                wide = opened.mode != "CMYK" and display_p3.says_p3(
                    opened.info.get("icc_profile")
                )
                # In place, here and in `_plain`: each copy of 50 megapixels is
                # 200 MB more.
                ImageOps.exif_transpose(opened, in_place=True)
                image = _plain(opened)
    except Refused, MemoryError:
        # Short of memory says nothing about the file: it is tried again later.
        raise
    except Image.DecompressionBombError, Image.DecompressionBombWarning:
        raise Refused("too_many_pixels") from None
    except UnidentifiedImageError, OSError, ValueError, SyntaxError:
        # Not an image, truncated, or corrupt: Pillow raises any of these.
        raise Refused("not_an_image") from None
    except Exception:
        # Malformed metadata can make Pillow raise almost anything (a KeyError
        # or TypeError from EXIF, an EOFError). Such a file can never be shown,
        # so it is refused, never retried: retried, it would block the queue
        # and keep its draft unready (second review of item 27, 29 Oct 2026).
        raise Refused("not_an_image") from None

    image.thumbnail((MAX_SIDE, MAX_SIDE))
    image = _solid(image)
    # Start from nothing: whatever Pillow kept in `info` (EXIF, XMP, PNG
    # text, comments, the profile) is dropped.
    image.info = {}
    ours = {"icc_profile": display_p3.PROFILE}
    extras = ours if wide and image.mode == "RGB" else {}
    out = io.BytesIO()
    if content_type == "image/jpeg":
        image.save(out, "JPEG", quality=JPEG_QUALITY, optimize=True, **extras)
    elif content_type == "image/png":
        image.save(out, "PNG", optimize=True, **extras)
    else:
        image.save(out, "WEBP", quality=WEBP_QUALITY, **extras)
    cleaned = out.getvalue()
    return Cleaned(data=cleaned, sha256=hashlib.sha256(cleaned).hexdigest())


def clean_one(db: Session, store: FileStore, file_id: uuid.UUID, clock: Clock) -> str:
    """Clean one attached file, or refuse it. Commits; returns what happened.

    The time is read once the file is finished: the brand's days to look count
    from then (D-252), and a run may be long, or replayed after an outage.

    `SKIP LOCKED`: if another worker holds this file, it is theirs and this
    call does nothing. A file no longer `attached` has been dealt with.
    """
    file = db.scalars(
        select(ProofFile)
        .where(ProofFile.id == file_id, ProofFile.status == "attached")
        .with_for_update(skip_locked=True)
    ).first()
    if file is None:
        db.rollback()
        return SKIPPED

    try:
        if store.describe(file.storage_key) is None:
            raise Refused("missing")
        data = store.read(file.storage_key, max_bytes=MAX_PROOF_FILE_BYTES)
        if hashlib.sha256(data).hexdigest() != file.sha256:
            raise Refused("fingerprint_mismatch")
        cleaned = clean_image(data, file.content_type)
    except Refused as refusal:
        now = clock()
        file.status = REJECTED
        file.rejection_reason = refusal.reason
        file.updated_at = now
        _mark_draft_ready(db, file, now)
        if file.proof_id is not None:
            db.flush()
            proof_service.send_back_unopenable(db, file.deal_memo_id, file.proof_id, now)
        db.commit()
        # A file that will never be shown is not kept.
        if refusal.reason != "missing":
            store.delete(file.storage_key)
        return REJECTED

    clean_key = f"{CLEAN_PREFIX}/{file.id}.{EXTENSIONS[file.content_type]}"
    store.write(clean_key, cleaned.data, content_type=file.content_type)
    now = clock()
    file.status = CLEANED
    file.clean_key = clean_key
    file.clean_sha256 = cleaned.sha256
    file.clean_size_bytes = len(cleaned.data)
    file.cleaned_at = now
    file.updated_at = now
    memo = db.get(DealMemo, file.deal_memo_id)
    if memo is None:  # pragma: no cover - RESTRICT makes this impossible
        raise RuntimeError(f"proof file {file.id} has no deal memo")
    # A draft's image is sealed under its own kind, naming its draft, so the
    # record says which was shown before posting and which was proof.
    on_draft = file.draft_id is not None
    record.append(
        db,
        memo,
        kind="draft_file_cleaned" if on_draft else "proof_file_cleaned",
        actor_role="system",
        now=now,
        facts={
            "file_id": str(file.id),
            **(
                {"draft_id": str(file.draft_id)}
                if on_draft
                else {"proof_id": str(file.proof_id)}
            ),
            "content_type": file.content_type,
            # As uploaded, and as the brand will see it.
            "sha256": file.sha256,
            "clean_sha256": cleaned.sha256,
            "clean_size_bytes": len(cleaned.data),
        },
    )
    _mark_draft_ready(db, file, now)
    db.commit()
    store.delete(file.storage_key)
    return CLEANED


def _mark_draft_ready(db: Session, file: ProofFile, now: datetime) -> None:
    """Once a draft's last image is cleaned or refused, the brand can open what
    there is, and its clock starts (item 27, piece 2). Does not commit.

    The draft's row is locked first, so two of its images finished at the
    same moment are counted one after the other: each sees the other's
    outcome once it is committed, and the last one marks the draft.
    """
    if file.draft_id is None:
        return
    draft = db.scalars(
        select(ContentDraft).where(ContentDraft.id == file.draft_id).with_for_update()
    ).one()
    if draft.images_ready_at is not None:
        return
    waiting = db.scalar(
        select(func.count(ProofFile.id)).where(
            ProofFile.draft_id == draft.id,
            ProofFile.id != file.id,
            ProofFile.status == "attached",
        )
    )
    if not waiting:
        # Two servers' clocks can differ by a moment: never ready before shown.
        draft.images_ready_at = max(now, draft.created_at)
        draft.updated_at = max(now, draft.updated_at)


@dataclass(frozen=True)
class CleaningRun:
    cleaned: int
    rejected: int
    skipped: int
    failed: int = 0


def clean_attached(
    db: Session,
    store: FileStore,
    clock: Clock,
    *,
    limit: int = 20,
    budget: Deadline | None = None,
) -> CleaningRun:
    """Work through the queue, oldest first, each file in its own transaction.

    One bad file never stops the rest: it is refused on its own and the run
    goes on. Once `budget` is spent no further file is started (item 118,
    D-186); the rest stay queued for the next run.
    """
    queue = list(
        db.scalars(
            select(ProofFile.id)
            .where(ProofFile.status == "attached")
            .order_by(ProofFile.attached_at, ProofFile.id)
            .limit(limit)
        ).all()
    )
    db.rollback()
    outcomes = []
    for file_id in within_budget(queue, budget, "proof_files.clean"):
        try:
            outcomes.append(clean_one(db, store, file_id, clock))
        except Exception:
            # Storage unreachable, a database error: not the file's fault, so
            # it stays queued for the next run, and the rest are cleaned now.
            db.rollback()
            logger.exception("proof file %s: cleaning failed, retried next run", file_id)
            outcomes.append(FAILED)
    return CleaningRun(
        cleaned=outcomes.count(CLEANED),
        rejected=outcomes.count(REJECTED),
        skipped=outcomes.count(SKIPPED),
        failed=outcomes.count(FAILED),
    )


def warn_if_stuck(db: Session, now: datetime) -> bool:
    """Say so, loudly, when files have waited far longer than a run takes.

    Silence never approves a proof whose files are unchecked, so nobody on the
    deal can tell that the fault is ours. Asked by another job, once an hour:
    the cleaning job cannot report that it has stopped, and would say it every
    minute.
    """
    oldest = db.scalar(
        select(func.min(ProofFile.attached_at)).where(ProofFile.status == "attached")
    )
    if oldest is None or now - oldest <= STUCK_AFTER:
        return False
    logger.error(
        "proof_files.stuck oldest_waiting_minutes=%d",
        (now - oldest) // timedelta(minutes=1),
    )
    return True
