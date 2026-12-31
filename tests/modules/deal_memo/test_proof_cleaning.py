"""Cleaning proof files: no location or hidden data ever reaches a brand (D-065).

Two halves. `clean_image` is pure, so the privacy promise is tested directly
on real images carrying real metadata: GPS, camera details, PNG text, a
rotation. Then the whole path: upload, submit, clean, and what the store,
the table and the deal record hold afterwards.
"""

import ast
import hashlib
import io
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from PIL import Image, ImageCms
from sqlalchemy import select

from app.core import storage
from app.core.deadline import Deadline
from app.modules.deal_memo import display_p3
from app.modules.deal_memo import proof_cleaning_service as cleaning
from app.modules.deal_memo.proof_cleaning_service import Refused, clean_image
from app.modules.deal_memo.proof_models import ProofFile
from app.modules.deal_memo.record_models import DealRecordEntry
from scripts import security_scan
from tests.deal_flow import MEMOS_URL, User, accepted_memo, brand_user, creator_user

GPS_IFD = 0x8825
MAKE, MODEL, ORIENTATION = 0x010F, 0x0110, 0x0112
SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def photo(
    fmt: str = "JPEG",
    size: tuple[int, int] = (40, 20),
    *,
    gps: bool = True,
    orientation: int | None = None,
    icc: bytes | None = None,
    text: str | None = None,
) -> bytes:
    """A small image carrying the metadata a real phone photo carries."""
    image = Image.new("RGB", size, (200, 30, 30))
    exif = Image.Exif()
    exif[MAKE] = "PhoneCo"
    exif[MODEL] = "Model 9 serial 12345"
    if gps:
        # Madurai, to four decimal places: a street, not a city.
        exif[GPS_IFD] = {1: "N", 2: (9.0, 55.0, 24.0), 3: "E", 4: (78.0, 7.0, 12.0)}
    if orientation:
        exif[ORIENTATION] = orientation
    extras: dict = {"exif": exif.tobytes()}
    if icc:
        extras["icc_profile"] = icc
    if fmt == "PNG" and text:
        from PIL.PngImagePlugin import PngInfo

        info = PngInfo()
        info.add_text("Location", text)
        extras["pnginfo"] = info
    out = io.BytesIO()
    image.save(out, fmt, **extras)
    return out.getvalue()


def opened(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


# --- the privacy promise, on the images themselves ------------------------------------


@pytest.mark.parametrize(
    ("fmt", "content_type"),
    [("JPEG", "image/jpeg"), ("PNG", "image/png"), ("WEBP", "image/webp")],
)
def test_location_and_camera_details_are_removed(fmt, content_type):
    original = photo(fmt)
    assert opened(original).getexif().get_ifd(GPS_IFD)  # the test photo has GPS

    result = clean_image(original, content_type)

    clean = opened(result.data)
    assert not clean.getexif()  # no EXIF at all: no GPS, no make, no serial
    assert "exif" not in clean.info
    assert clean.format == fmt
    assert result.sha256 == hashlib.sha256(result.data).hexdigest()


def test_png_text_is_removed():
    original = photo("PNG", text="12 Temple Street, Madurai")
    assert "Location" in opened(original).info

    clean = opened(clean_image(original, "image/png").data)

    assert "Location" not in clean.info
    assert not getattr(clean, "text", {})


def test_a_rotated_photo_comes_out_the_right_way_up():
    """The rotation lives in the metadata that is about to be removed, so it
    must be applied to the pixels first, or the photo lands sideways."""
    original = photo(size=(40, 20), orientation=6)  # "rotate 90° to display"

    clean = opened(clean_image(original, "image/jpeg").data)

    assert clean.size == (20, 40)
    assert ORIENTATION not in clean.getexif()


HIDDEN = b"call me on 98765 43210"


@pytest.mark.parametrize(
    ("fmt", "content_type"),
    [("JPEG", "image/jpeg"), ("PNG", "image/png"), ("WEBP", "image/webp")],
)
@pytest.mark.parametrize("name", [b"", b"Display P3", "Display P3".encode("utf-16-be")])
def test_nothing_hidden_in_the_colour_profile_comes_through(fmt, content_type, name):
    profile = SRGB + name + HIDDEN

    data = clean_image(photo(fmt, icc=profile), content_type).data

    kept = opened(data).info.get("icc_profile")
    assert kept == (display_p3.PROFILE if name else None)
    assert HIDDEN not in data


def test_our_profile_shows_a_p3_photo_in_its_own_colours():
    """Read by the library browsers use: P3's red is redder than sRGB's can be,
    and each grey is the grey it was."""
    ours = ImageCms.ImageCmsProfile(io.BytesIO(display_p3.PROFILE))
    assert ImageCms.getProfileDescription(ours).strip() == "Display P3"
    to_srgb = ImageCms.buildTransform(ours, ImageCms.createProfile("sRGB"), "RGB", "RGB")

    def shown(colour):
        pixel = ImageCms.applyTransform(Image.new("RGB", (1, 1), colour), to_srgb)
        return pixel.getpixel((0, 0))

    for grey in (0, 64, 128, 255):
        assert all(abs(value - grey) <= 1 for value in shown((grey,) * 3))
    # (200, 80, 60) in P3 is (216, 71, 48) in sRGB, by the two sets of primaries.
    assert all(
        abs(a - b) <= 2 for a, b in zip(shown((200, 80, 60)), (216, 71, 48), strict=True)
    )


def see_through(mode: str) -> tuple[bytes, str]:
    """A picture whose left half is see-through, with red still lying under it."""
    out = io.BytesIO()
    if mode == "palette":
        image = Image.new("P", (40, 20), 1)
        image.putpalette([0, 0, 0, 255, 0, 0] + [0] * 762)
        image.paste(0, (20, 0, 40, 20))
        image.save(out, "PNG", transparency=1)
    elif mode == "one colour":
        image = Image.new("RGB", (40, 20), "red")
        image.paste("black", (20, 0, 40, 20))
        image.save(out, "PNG", transparency=(255, 0, 0))
    else:
        image = Image.new("RGBA", (40, 20), (255, 0, 0, 0))
        image.paste((0, 0, 0, 255), (20, 0, 40, 20))
        if mode == "webp":
            image.save(out, "WEBP", lossless=True, exact=True)
        else:
            image.save(out, "PNG")
    return out.getvalue(), "image/webp" if mode == "webp" else "image/png"


@pytest.mark.parametrize("mode", ["palette", "one colour", "png", "webp"])
def test_what_was_see_through_is_white_and_what_lay_under_it_is_gone(mode):
    data, content_type = see_through(mode)

    clean = opened(clean_image(data, content_type).data)

    assert not clean.has_transparency_data
    shown = clean.convert("RGB")
    assert min(shown.getpixel((5, 10))) >= 250
    assert max(shown.getpixel((35, 10))) <= 5


def test_words_in_a_palettes_unused_colours_do_not_come_through():
    words = (HIDDEN * 40)[:765]
    picture = Image.new("P", (40, 20), 0)
    picture.putpalette([255, 0, 0, *words])
    out = io.BytesIO()
    picture.save(out, "PNG", icc_profile=b"Display P3")
    assert HIDDEN in out.getvalue()

    data = clean_image(out.getvalue(), "image/png").data

    clean = opened(data)
    assert HIDDEN not in data
    assert (clean.mode, clean.getpixel((5, 5))) == ("RGB", (255, 0, 0))
    assert clean.info["icc_profile"] == display_p3.PROFILE


@pytest.mark.parametrize("see_through_grey", [None, 0])
def test_a_scan_in_sixteen_bit_greys_keeps_its_greys(see_through_grey):
    picture = Image.new("I;16", (4, 1))
    for x, grey in enumerate((257 * 10, 257 * 90, 257 * 170, 257 * 250)):
        picture.putpixel((x, 0), grey)
    extras = {} if see_through_grey is None else {"transparency": see_through_grey}
    out = io.BytesIO()
    picture.save(out, "PNG", **extras)

    clean = opened(clean_image(out.getvalue(), "image/png").data)

    assert clean.mode == "L"
    shown = [clean.getpixel((x, 0)) for x in range(4)]
    assert all(abs(a - b) <= 1 for a, b in zip(shown, (10, 90, 170, 250), strict=True))


@pytest.mark.parametrize("under", [(255, 255, 255, 0), (0, 0, 0, 0)])
def test_white_words_on_a_see_through_picture_can_still_be_read(under):
    picture = Image.new("RGBA", (40, 20), under)
    picture.paste((255, 255, 255, 255), (10, 5, 20, 15))
    out = io.BytesIO()
    picture.save(out, "PNG")

    clean = opened(clean_image(out.getvalue(), "image/png").data)

    assert clean.getpixel((15, 10)) == (255, 255, 255)
    assert clean.getpixel((35, 10)) == cleaning.BEHIND_WHITE


def test_a_picture_with_nothing_to_see_is_white():
    out = io.BytesIO()
    Image.new("RGBA", (4, 4), (255, 0, 0, 0)).save(out, "PNG")

    clean = opened(clean_image(out.getvalue(), "image/png").data)

    assert clean.getpixel((1, 1)) == (255, 255, 255)


@pytest.mark.parametrize("mode", ["1", "L", "LA", "P", "RGB", "RGBA", "I;16"])
def test_every_kind_of_png_comes_out_in_plain_greys_or_colours(mode):
    out = io.BytesIO()
    Image.new(mode, (40, 20)).save(out, "PNG")

    assert opened(clean_image(out.getvalue(), "image/png").data).mode in ("L", "RGB")


def test_a_grey_picture_is_not_given_a_profile_for_colours():
    out = io.BytesIO()
    Image.new("L", (40, 20), 90).save(out, "PNG", icc_profile=b"Display P3")

    clean = opened(clean_image(out.getvalue(), "image/png").data)

    assert clean.mode == "L"
    assert "icc_profile" not in clean.info


def test_a_server_short_of_memory_does_not_refuse_a_good_photo(monkeypatch):
    """A refusal deletes the original; this file only needs another try."""

    def short(image):
        raise MemoryError

    monkeypatch.setattr(cleaning, "_plain", short)
    with pytest.raises(MemoryError):
        clean_image(photo(), "image/jpeg")


def test_a_print_photo_loses_the_profile_that_no_longer_fits_it():
    """Turned from the four colours of print to three, it is not a print file."""
    out = io.BytesIO()
    printed = Image.new("CMYK", (40, 20), (0, 255, 255, 0))
    printed.save(out, "JPEG", icc_profile=b"prtrCMYK Display P3" + b"\0" * 200)

    clean = opened(clean_image(out.getvalue(), "image/jpeg").data)

    assert clean.mode == "RGB"
    assert "icc_profile" not in clean.info


def test_a_large_photo_is_scaled_to_4096_on_its_longest_side():
    clean = opened(clean_image(photo(size=(5000, 1000), gps=False), "image/jpeg").data)

    assert max(clean.size) == cleaning.MAX_SIDE


def test_a_small_screenshot_keeps_its_size():
    clean = opened(
        clean_image(photo("PNG", size=(1080, 2400), gps=False), "image/png").data
    )

    assert clean.size == (1080, 2400)


# --- what is refused ----------------------------------------------------------------------


def test_a_file_claiming_to_be_a_png_but_holding_a_jpeg_is_refused():
    with pytest.raises(Refused) as refused:
        clean_image(photo("JPEG"), "image/png")
    assert refused.value.reason == "not_an_image"


@pytest.mark.parametrize(
    "data",
    [b"%PDF-1.7 definitely not a picture", b"", photo("JPEG")[:200]],
    ids=["not-an-image", "empty", "truncated"],
)
def test_anything_that_is_not_a_whole_image_is_refused(data):
    with pytest.raises(Refused) as refused:
        clean_image(data, "image/jpeg")
    assert refused.value.reason == "not_an_image"


def test_a_multi_picture_jpeg_from_a_phone_is_still_cleaned():
    """MPO has no Pillow reader of its own; the JPEG reader must still open it (D-237)."""
    out = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(
        out, "MPO", save_all=True, append_images=[Image.new("RGB", (8, 8))]
    )
    with Image.open(io.BytesIO(out.getvalue())) as sent:
        assert sent.format == "MPO"

    cleaned = clean_image(out.getvalue(), "image/jpeg")

    with Image.open(io.BytesIO(cleaned.data)) as kept:
        assert kept.format == "JPEG"
        assert kept.size == (8, 8)


@pytest.mark.parametrize("fmt", ["TIFF", "BMP", "GIF"])
def test_a_file_of_another_kind_is_refused_without_pillow_ever_parsing_it(
    fmt, monkeypatch
):
    """Pillow is told the three kinds to try; no other decoder runs (D-237).

    A crafted TIFF can crash Pillow's ImageMath (CVE-2026-137940, no fix yet):
    a TIFF must never reach Pillow's TIFF reader, not be read and then refused.
    """
    out = io.BytesIO()
    Image.new("RGB", (8, 8)).save(out, fmt)
    Image.init()  # registers every decoder, so the spy below replaces a real one
    plugin = Image.OPEN[fmt][0]
    opened_by_pillow = []

    def spy(*args, **kwargs):
        opened_by_pillow.append(fmt)
        return plugin(*args, **kwargs)

    monkeypatch.setitem(Image.OPEN, fmt, (spy, Image.OPEN[fmt][1]))

    with pytest.raises(Refused) as refused:
        clean_image(out.getvalue(), "image/png")
    assert refused.value.reason == "not_an_image"
    assert opened_by_pillow == []


def test_no_app_code_uses_pillows_imagemath():
    """CVE-2026-137940 is reached only through ImageMath; D-237 accepts it because we never call it.

    This holds that reason: the day any file under app/ imports ImageMath, the
    acceptance in CI's audit is no longer true and this fails.
    """
    app_dir = Path(__file__).resolve().parents[3] / "app"
    users = []
    for path in sorted(app_dir.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("PIL"):
                names = {alias.name for alias in node.names}
                if "ImageMath" in names or node.module == "PIL.ImageMath":
                    users.append(path.name)
            elif isinstance(node, ast.Import) and any(
                alias.name == "PIL.ImageMath" for alias in node.names
            ):
                users.append(path.name)
    assert users == []


def test_the_audit_ignores_the_pillow_advisory_only_on_pillow_13_0_0():
    """pip-audit cannot pin an ignore to a version, so this test does (D-237).

    When Pillow moves off 13.0.0 (the fix, or another still-affected release),
    the ignore must be judged again and removed: this fails until it is.
    """
    root = Path(__file__).resolve().parents[3]
    pinned = re.search(
        r'"pillow==([^"]+)"', (root / "pyproject.toml").read_text(encoding="utf-8")
    )
    assert pinned is not None
    accepted = "CVE-2026-137940" in security_scan.ACCEPTED_PYTHON
    assert accepted == (pinned.group(1) == "13.0.0"), (
        "Pillow moved: remove CVE-2026-137940 from ACCEPTED_PYTHON (D-237)"
    )


def test_an_enormous_image_is_refused_before_it_is_decoded():
    """A small file can declare a huge picture; decoding it would exhaust memory."""
    out = io.BytesIO()
    Image.new("1", (8000, 7000)).save(out, "PNG")  # 56 MP, a few kilobytes
    assert len(out.getvalue()) < 100_000

    with pytest.raises(Refused) as refused:
        clean_image(out.getvalue(), "image/png")
    assert refused.value.reason == "too_many_pixels"


# --- the whole path: upload, submit, clean -------------------------------------------------


@pytest.fixture(autouse=True)
def empty_store() -> Iterator[None]:
    storage.memory_store().clear()
    yield
    storage.memory_store().clear()


@pytest.fixture
def deal(client, db, clock):
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    return brand, creator, accepted_memo(client, brand, creator)


def upload(
    client, clock, creator: User, memo_id: str, data: bytes, content_type: str
) -> str:
    form = client.post(
        f"{MEMOS_URL}/{memo_id}/proof/uploads",
        json={
            "content_type": content_type,
            "size_bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        },
        headers=creator.headers,
    ).json()
    storage.memory_store().receive(
        form["fields"]["key"], data, content_type=content_type, now=clock.now
    )
    return form["upload_id"]


def submitted(client, clock, creator, memo_id, *files: tuple[bytes, str]) -> list[str]:
    ids = [upload(client, clock, creator, memo_id, data, kind) for data, kind in files]
    response = client.post(
        f"{MEMOS_URL}/{memo_id}/proof",
        json={"format": "post", "file_ids": ids},
        headers=creator.headers,
    )
    assert response.status_code == 201, response.text
    return ids


def test_a_submitted_photo_is_cleaned_and_only_the_clean_copy_is_kept(
    client, db, clock, deal
):
    _, creator, memo_id = deal
    original = photo()
    [file_id] = submitted(client, clock, creator, memo_id, (original, "image/jpeg"))
    incoming_key = db.get(ProofFile, file_id).storage_key
    store = storage.memory_store()

    run = cleaning.clean_attached(db, store, lambda: clock.now)

    assert run == cleaning.CleaningRun(cleaned=1, rejected=0, skipped=0)
    row = db.get(ProofFile, file_id)
    db.refresh(row)
    assert row.status == "cleaned"
    assert row.clean_key == f"proof-files/clean/{file_id}.jpg"
    clean_bytes = store.read(row.clean_key, max_bytes=10_000_000)
    assert row.clean_sha256 == hashlib.sha256(clean_bytes).hexdigest()
    assert row.clean_size_bytes == len(clean_bytes)
    assert not opened(clean_bytes).getexif()
    # The original, GPS and all, is gone.
    assert store.describe(incoming_key) is None


def test_the_clean_copys_fingerprint_is_sealed_in_the_deal_record(
    client, db, clock, deal
):
    _, creator, memo_id = deal
    original = photo()
    [file_id] = submitted(client, clock, creator, memo_id, (original, "image/jpeg"))

    cleaning.clean_attached(db, storage.memory_store(), lambda: clock.now)

    entry = db.scalars(
        select(DealRecordEntry).where(
            DealRecordEntry.deal_memo_id == memo_id,
            DealRecordEntry.kind == "proof_file_cleaned",
        )
    ).one()
    row = db.get(ProofFile, file_id)
    assert entry.actor_role == "system"
    assert entry.facts["file_id"] == file_id
    assert entry.facts["sha256"] == hashlib.sha256(original).hexdigest()
    assert entry.facts["clean_sha256"] == row.clean_sha256
    # Sealed after the submission, in order.
    submission = db.scalars(
        select(DealRecordEntry).where(
            DealRecordEntry.deal_memo_id == memo_id,
            DealRecordEntry.kind == "proof_submitted",
        )
    ).one()
    assert entry.sequence > submission.sequence


def test_a_file_changed_in_storage_after_upload_is_refused_and_removed(
    client, db, clock, deal
):
    _, creator, memo_id = deal
    [file_id] = submitted(client, clock, creator, memo_id, (photo(), "image/jpeg"))
    key = db.get(ProofFile, file_id).storage_key
    store = storage.memory_store()
    store.write(key, photo(gps=False), content_type="image/jpeg")  # swapped bytes

    run = cleaning.clean_attached(db, store, lambda: clock.now)

    assert run.rejected == 1
    row = db.get(ProofFile, file_id)
    db.refresh(row)
    assert (row.status, row.rejection_reason) == ("rejected", "fingerprint_mismatch")
    assert store.describe(key) is None


def test_a_file_gone_from_storage_is_refused_as_missing(client, db, clock, deal):
    _, creator, memo_id = deal
    [file_id] = submitted(client, clock, creator, memo_id, (photo(), "image/jpeg"))
    storage.memory_store().delete(db.get(ProofFile, file_id).storage_key)

    cleaning.clean_attached(db, storage.memory_store(), lambda: clock.now)

    row = db.get(ProofFile, file_id)
    db.refresh(row)
    assert (row.status, row.rejection_reason) == ("rejected", "missing")


def test_a_non_image_is_refused_and_one_bad_file_never_stops_the_rest(
    client, db, clock, deal
):
    _, creator, memo_id = deal
    good, bad = submitted(
        client,
        clock,
        creator,
        memo_id,
        (photo("PNG"), "image/png"),
        (b"%PDF-1.7 pretending to be a png", "image/png"),
    )

    run = cleaning.clean_attached(db, storage.memory_store(), lambda: clock.now)

    assert run == cleaning.CleaningRun(cleaned=1, rejected=1, skipped=0)
    db.expire_all()
    assert db.get(ProofFile, good).status == "cleaned"
    assert db.get(ProofFile, bad).rejection_reason == "not_an_image"


def test_a_photo_the_server_had_no_memory_for_is_kept_and_cleaned_later(
    client, db, clock, deal, monkeypatch
):
    _, creator, memo_id = deal
    [file_id] = submitted(client, clock, creator, memo_id, (photo(), "image/jpeg"))
    store = storage.memory_store()
    original = db.get(ProofFile, file_id).storage_key

    def short(image):
        raise MemoryError

    with monkeypatch.context() as patched:
        patched.setattr(cleaning, "_plain", short)
        first = cleaning.clean_attached(db, store, lambda: clock.now)
    assert (first.failed, first.rejected) == (1, 0)
    assert store.describe(original) is not None

    assert cleaning.clean_attached(db, store, lambda: clock.now).cleaned == 1


def test_a_second_run_finds_nothing_to_do(client, db, clock, deal):
    _, creator, memo_id = deal
    submitted(client, clock, creator, memo_id, (photo(), "image/jpeg"))
    cleaning.clean_attached(db, storage.memory_store(), lambda: clock.now)

    again = cleaning.clean_attached(db, storage.memory_store(), lambda: clock.now)

    assert again == cleaning.CleaningRun(cleaned=0, rejected=0, skipped=0)


def test_a_file_no_longer_attached_is_skipped(client, db, clock, deal):
    _, creator, memo_id = deal
    [file_id] = submitted(client, clock, creator, memo_id, (photo(), "image/jpeg"))
    cleaning.clean_attached(db, storage.memory_store(), lambda: clock.now)

    assert (
        cleaning.clean_one(db, storage.memory_store(), file_id, lambda: clock.now)
        == "skipped"
    )


def test_pending_uploads_are_never_cleaned(client, db, clock, deal):
    """Only files on a submitted proof are queued; an unused upload is not ours to touch."""
    _, creator, memo_id = deal
    upload(client, clock, creator, memo_id, photo(), "image/jpeg")

    run = cleaning.clean_attached(db, storage.memory_store(), lambda: clock.now)

    assert run == cleaning.CleaningRun(cleaned=0, rejected=0, skipped=0)


def test_a_run_whose_budget_is_spent_cleans_nothing_and_leaves_it_queued(
    client, db, clock, deal
):
    """Item 118 (D-186): no file is started once the run's budget is spent."""
    _, creator, memo_id = deal
    [file_id] = submitted(client, clock, creator, memo_id, (photo(), "image/jpeg"))
    store = storage.memory_store()

    spent = cleaning.clean_attached(db, store, lambda: clock.now, budget=Deadline(0))

    assert spent == cleaning.CleaningRun(cleaned=0, rejected=0, skipped=0)
    assert db.get(ProofFile, file_id).status != "cleaned"
    # Still queued: the next run, with time to spare, cleans it.
    assert (
        cleaning.clean_attached(db, store, lambda: clock.now, budget=Deadline(45)).cleaned
        == 1
    )
