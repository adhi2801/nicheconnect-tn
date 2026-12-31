"""Measure endpoints against the budgets in backend.md section 6.

Budgets: p95 <= 300 ms for reads, <= 500 ms for writes, on seeded local data.
Run scripts/seed_dev_data.py first.

Writes are measured by taking whole deals through the API, from a new
campaign to a confirmed payment, inside one transaction that is rolled back
at the end. Nothing they write is kept, which matters because the deal
record cannot be deleted once written (D-057).

    python scripts/measure_performance.py
    python scripts/measure_performance.py --runs 100 --explain
    python scripts/measure_performance.py --purge-only --explain

The hourly job's purge of old login codes is measured last, on made-up codes
inside a transaction rolled back the same way (`measure_code_purge`).
"""

import argparse
import hashlib
import io
import pathlib
import random
import statistics
import sys
import time
import uuid

# Run as `python scripts/measure_performance.py` from the project root.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from collections import defaultdict
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import event, insert, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.rate_limit import limiter
from app.core.storage import get_file_store
from app.db.session import SessionLocal, engine, get_db
from app.main import app
from app.modules.auth import code_budget, second_factor, second_factor_secrets
from app.modules.auth import service as login
from app.modules.auth.dependencies import get_now
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_phone_change import (
    PHONE_CHANGE_WAIT,
    AccountPhoneChange,
)
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.creator import Creator
from app.modules.auth.models.otp_challenge import OTP_TTL, OtpChallenge
from app.modules.auth.models.totp_factor import TotpFactor
from app.modules.auth.sender import FakeOtpSender, get_otp_sender
from app.modules.auth.tokens import (
    TWO_FACTORS,
    create_access_token,
    decode_access_token,
    hash_otp_code,
)
from app.modules.campaigns.models import Campaign
from app.modules.deal_memo import proof_cleaning_service
from app.modules.insights import rate_report_rules, rate_report_service
from app.modules.insights.rate_report_models import CityRateReport
from app.modules.me import data_export_service, phone_change_service
from app.modules.payment_status.service import MAX_BULK_MARK_PAID

READ_BUDGET_MS = 300
WRITE_BUDGET_MS = 500
# A background job's run, not a request (the rate report's build, item 84).
JOB_BUDGET_MS = 30_000

# Queries behind the list endpoints, checked with EXPLAIN to confirm the
# indexes are used (database.md section 5).
EXPLAINED_QUERIES = {
    "discover open campaigns, newest first": """
        SELECT * FROM campaign WHERE status = 'open'
        ORDER BY created_at DESC, id DESC LIMIT 21
    """,
    "discover filtered by niche and city": """
        SELECT * FROM campaign
        WHERE status = 'open' AND niches @> ARRAY['food']::text[]
          AND cities @> ARRAY['Madurai']::text[]
        ORDER BY created_at DESC, id DESC LIMIT 21
    """,
    "applications for one campaign": """
        SELECT * FROM application WHERE campaign_id = :campaign_id
        ORDER BY created_at DESC, id DESC LIMIT 21
    """,
}


_BUDGET_CAPS = (
    "code_budget_per_hour",
    "code_budget_per_day",
    "code_budget_per_network_hour",
    "code_budget_per_block_hour",
)


def budget_lifted() -> tuple[str, dict[str, int]]:
    """The budget on codes (D-227) under a prefix of this run's own, with
    caps the run never reaches; what to restore after."""
    before = (code_budget.KEY_PREFIX, {n: getattr(settings, n) for n in _BUDGET_CAPS})
    code_budget.KEY_PREFIX = f"measure-code-budget:{uuid.uuid4().hex}"
    for name in _BUDGET_CAPS:
        setattr(settings, name, 100_000)  # within every cap's bound
    return before


def budget_restored(before: tuple[str, dict[str, int]]) -> None:
    """Put back the code budget's key prefix and caps the measurement changed."""
    code_budget.KEY_PREFIX, caps = before
    for name, value in caps.items():
        setattr(settings, name, value)


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = min(int(len(ordered) * fraction), len(ordered) - 1)
    return ordered[index]


def measure(
    client: TestClient,
    name: str,
    method: str,
    url: str,
    headers: dict,
    runs: int,
    budget: int,
    **kwargs,
) -> dict:
    limiter.reset()  # the limits are not what we are measuring
    timings: list[float] = []
    for _ in range(runs):
        limiter.reset()
        started = time.perf_counter()
        response = client.request(method, url, headers=headers, **kwargs)
        timings.append((time.perf_counter() - started) * 1000)
        if response.status_code >= 400:
            raise SystemExit(f"{name}: {response.status_code} {response.text[:200]}")
    return {
        "name": name,
        "p50": statistics.median(timings),
        "p95": percentile(timings, 0.95),
        "max": max(timings),
        "budget": budget,
    }


def summarise(name: str, timings: list[float], budget: int) -> dict:
    return {
        "name": name,
        "p50": statistics.median(timings),
        "p95": percentile(timings, 0.95),
        "max": max(timings),
        "budget": budget,
    }


# Kept low on purpose. Every request here runs in a savepoint of one
# transaction that is rolled back, and each bulk row adds a savepoint of its
# own, so the rounds pile hundreds of subtransactions into one transaction.
# Past 64, PostgreSQL's visibility checks slow down, and each round reads
# slower than the last: 292 ms rising to 477 ms over 20 rounds on
# 30 September. The same 20 rounds with every request committed, as in
# production, stayed flat at 269-341 ms. A slow bulk number here is worth
# re-checking with real commits before it is believed.
BULK_ROUNDS = 5
# The cities a real quarter's rate report lists (item 84, D-200).
REPORT_CITIES = 20
# The most a brand may send in one call: the worst case is the one that matters.
BULK_ROWS = MAX_BULK_MARK_PAID


def measure_writes(
    deals: int,
    brand_headers: dict,
    creator_headers: dict,
    creator_id: uuid.UUID,
    now: datetime,
) -> list[dict]:
    """Every write in a deal's life, timed, then rolled back.

    Three phases, all inside one transaction that is rolled back at the end:

    1. `deals` whole deals, from a new campaign to a confirmed payment, with
       a dispute opened, added to and closed on each payment on the way.
    1b. `deals` deals agreed with a draft review (item 27): two images uploaded
       for each of two drafts, each draft shown, listed, cleaned and its images
       opened; the first sent back, the second approved.
    1c. `deals` rounds of the other ways into a campaign, each taking the
       campaign's shared lock before its checks (audit C11, D-180): an
       invitation sent and accepted, and a figure offered on an application
       and accepted.
    2. `BULK_ROUNDS` bank bulk transfers of `BULK_ROWS` deals each, through
       the bulk mark-paid.
    3. `deals` rounds of rate card writes, by a creator made for the run:
       the seeded creators may already hold the ten-package limit.
    4. `deals` reports, by that same creator, each about a different
       campaign: a second report of the same thing only returns the first;
       then the admin's queue and its clocks, `deals` times each (item 51).
    5. Those campaigns withheld on an order, the takedown lists and discovery
       read with them in place, then each lifted (item 52).
    6. `deals` rounds of the second check (item 82): a code asked for and a
       UPI ID set with it, read back and its wait cancelled; the export
       asked for, built by the job and downloaded (D-111), and logging out
       everywhere, each with its own code.
    7. `deals` phone number changes (item 80), each with both codes, read
       and cancelled; then `deals` runs of the job, each making one change.
    """
    timings: dict[str, list[float]] = defaultdict(list)
    due_on = (now + timedelta(days=60)).date().isoformat()

    connection = engine.connect()
    outer = connection.begin()
    db = Session(bind=connection, join_transaction_mode="create_savepoint")
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)

    def write(
        name: str | None,
        url: str,
        headers: dict,
        body: dict | None = None,
        method: str = "POST",
    ) -> dict:
        """One request; timed under `name`, or untimed setup when None."""
        limiter.reset()  # the limits are not what we are measuring
        started = time.perf_counter()
        response = client.request(method, url, json=body, headers=headers)
        if name is not None:
            timings[name].append((time.perf_counter() - started) * 1000)
        if response.status_code >= 400:
            raise SystemExit(
                f"{name or url}: {response.status_code} {response.text[:200]}"
            )
        return response.json() if response.content else {}

    memos = "/api/v1/deal-memos"

    def approved_deal(timed: bool) -> str:
        """A deal taken to approved work, its payment now owed."""

        def name(label: str) -> str | None:
            return label if timed else None

        campaign = write(
            name("POST /campaigns"),
            "/api/v1/campaigns",
            brand_headers,
            {
                "title": "Pongal sweets launch",
                "description": "Three reels featuring our new sweet box.",
                "campaign_type": "paid",
                "budget_min_paise": 500_000,
                "budget_max_paise": 1_500_000,
                "cities": ["Madurai"],
                "niches": ["food"],
                "deliverables": "3 Instagram reels",
            },
        )["id"]
        write(
            name("POST /campaigns/{id}/publish"),
            f"/api/v1/campaigns/{campaign}/publish",
            brand_headers,
        )
        application = write(
            name("POST /campaigns/{id}/applications"),
            f"/api/v1/campaigns/{campaign}/applications",
            creator_headers,
            {"pitch": "I cover food in Madurai for local families, in Tamil."},
        )["id"]
        for action in ("shortlist", "accept"):
            write(
                name(f"POST /applications/{{id}}/{action}"),
                f"/api/v1/applications/{application}/{action}",
                brand_headers,
            )
        memo = write(
            name("POST /deal-memos/for-application/{id}"),
            f"{memos}/for-application/{application}",
            brand_headers,
            {
                "deliverables": "3 Instagram reels, 1 story set.",
                "fee_amount_paise": 800_000,
                "content_due_on": due_on,
            },
        )["id"]
        # An edit before sending: the memo locked and read again first (D-184).
        write(
            name("PATCH /deal-memos/{id}"),
            f"{memos}/{memo}",
            brand_headers,
            {"fee_amount_paise": 850_000},
            method="PATCH",
        )
        write(name("POST /deal-memos/{id}/send"), f"{memos}/{memo}/send", brand_headers)
        if timed:
            # The pre-deal check (item 133, D-182), read by each side at the
            # moment it is for: the memo sent, not yet answered. Timed here
            # because only these deals reach it, and each deal the run makes
            # lengthens both sides' history, so later reads carry more.
            for reader, headers in (
                ("creator", creator_headers),
                ("brand", brand_headers),
            ):
                limiter.reset()
                started = time.perf_counter()
                checked = client.get(f"{memos}/{memo}/check", headers=headers)
                timings[f"GET /deal-memos/{{id}}/check ({reader})"].append(
                    (time.perf_counter() - started) * 1000
                )
                if checked.status_code != 200:
                    raise SystemExit(f"check ({reader}): {checked.status_code}")
        write(
            name("POST /deal-memos/{id}/accept"),
            f"{memos}/{memo}/accept",
            creator_headers,
        )
        proof = write(
            name("POST /deal-memos/{id}/proof"),
            f"{memos}/{memo}/proof",
            creator_headers,
            {
                # A post of this deal's own, or the creator is asked (D-267).
                "content_url": f"https://www.instagram.com/reel/{memo}/",
                "format": "reel",
                "disclosure_confirmed": True,
            },
        )["id"]
        write(
            name("POST /deal-memos/{id}/proof/{id}/approve"),
            f"{memos}/{memo}/proof/{proof}/approve",
            brand_headers,
        )
        if timed:
            # A read, timed here because only these deals have agreed dates
            # (item 69); the seeded data has no accepted deal.
            limiter.reset()
            started = time.perf_counter()
            calendar = client.get(f"{memos}/{memo}/calendar.ics", headers=creator_headers)
            timings["GET /deal-memos/{id}/calendar.ics"].append(
                (time.perf_counter() - started) * 1000
            )
            if calendar.status_code != 200:
                raise SystemExit(f"calendar.ics: {calendar.status_code}")
        return str(memo)

    def reviewed_deal() -> str:
        """An accepted deal whose terms include a draft review; untimed setup."""
        campaign = write(
            None,
            "/api/v1/campaigns",
            brand_headers,
            {
                "title": "Pongal sweets launch",
                "description": "One reel featuring our new sweet box.",
                "campaign_type": "paid",
                "budget_min_paise": 500_000,
                "budget_max_paise": 1_500_000,
                "cities": ["Madurai"],
                "niches": ["food"],
                "deliverables": "1 Instagram reel",
            },
        )["id"]
        write(None, f"/api/v1/campaigns/{campaign}/publish", brand_headers)
        application = write(
            None,
            f"/api/v1/campaigns/{campaign}/applications",
            creator_headers,
            {"pitch": "I cover food in Madurai for local families, in Tamil."},
        )["id"]
        for action in ("shortlist", "accept"):
            write(None, f"/api/v1/applications/{application}/{action}", brand_headers)
        memo = write(
            None,
            f"{memos}/for-application/{application}",
            brand_headers,
            {
                "deliverables": "1 Instagram reel.",
                "fee_amount_paise": 800_000,
                "content_due_on": due_on,
                "draft_review": True,
            },
        )["id"]
        write(None, f"{memos}/{memo}/send", brand_headers)
        write(None, f"{memos}/{memo}/accept", creator_headers)
        return str(memo)

    try:
        # 1. Whole deals, with a dispute on each payment.
        for _ in range(deals):
            memo = approved_deal(timed=True)
            write(
                "POST /deal-memos/{id}/payment/mark-paid",
                f"{memos}/{memo}/payment/mark-paid",
                brand_headers,
                {"method": "upi", "reference": "412345678901"},
            )
            dispute = f"{memos}/{memo}/payment/dispute"
            write(
                "POST /deal-memos/{id}/payment/dispute",
                dispute,
                creator_headers,
                {"reason": "The reference does not match anything in my bank statement."},
            )
            write(
                "POST .../payment/dispute/entries",
                f"{dispute}/entries",
                brand_headers,
                {"note": "Attaching the bank's confirmation for that reference."},
            )
            write(
                "POST .../payment/dispute/close",
                f"{dispute}/close",
                creator_headers,
                {"outcome": "resolved_paid"},
            )
            write(
                "POST /deal-memos/{id}/payment/confirm",
                f"{memos}/{memo}/payment/confirm",
                creator_headers,
            )

        # 1b. Drafts with images (item 27): a deal agreed with a draft
        # review, two images uploaded through the store's form, the draft
        # shown with them, listed, cleaned and opened, sent back, shown
        # again and approved.
        image = io.BytesIO()
        Image.new("RGB", (1080, 1350), (180, 90, 40)).save(image, "PNG")
        still = image.getvalue()
        described = {
            "content_type": "image/png",
            "size_bytes": len(still),
            "sha256": hashlib.sha256(still).hexdigest(),
        }
        for _ in range(deals):
            memo = reviewed_deal()
            drafts = f"{memos}/{memo}/drafts"
            shown_ids: list[str] = []
            for _round in range(2):
                file_ids = []
                for _image in range(2):
                    form = write(
                        "POST /deal-memos/{id}/drafts/uploads",
                        f"{drafts}/uploads",
                        creator_headers,
                        described,
                    )
                    get_file_store().receive(  # type: ignore[attr-defined]
                        form["fields"]["key"], still, content_type="image/png", now=now
                    )
                    file_ids.append(form["upload_id"])
                draft = write(
                    "POST /deal-memos/{id}/drafts (2 images)",
                    drafts,
                    creator_headers,
                    {
                        "body": "Pongal at home, the Madurai way. #ad",
                        "file_ids": file_ids,
                    },
                )["id"]
                shown_ids.append(draft)
                write("GET /deal-memos/{id}/drafts", drafts, brand_headers, method="GET")
                cleaned = proof_cleaning_service.clean_attached(
                    db, get_file_store(), lambda now=now: now
                )
                if cleaned.failed:
                    raise SystemExit("a draft's image could not be cleaned")
                write(
                    "GET /deal-memos/{id}/drafts/{id}/files",
                    f"{drafts}/{draft}/files",
                    brand_headers,
                    method="GET",
                )
                if _round == 0:
                    write(
                        "POST /deal-memos/{id}/drafts/{id}/request-changes",
                        f"{drafts}/{draft}/request-changes",
                        brand_headers,
                        {"note": "Add the ad label to the first frame."},
                    )
            write(
                "POST /deal-memos/{id}/drafts/{id}/approve",
                f"{drafts}/{shown_ids[-1]}/approve",
                brand_headers,
            )

        # 1c. Invitations and counter-offers: the campaigns set up untimed.
        def open_campaign() -> str:
            campaign = write(
                None,
                "/api/v1/campaigns",
                brand_headers,
                {
                    "title": "Pongal sweets launch",
                    "description": "One reel featuring our new sweet box.",
                    "campaign_type": "paid",
                    "budget_min_paise": 500_000,
                    "budget_max_paise": 1_500_000,
                    "cities": ["Madurai"],
                    "niches": ["food"],
                    "deliverables": "1 Instagram reel",
                },
            )["id"]
            write(None, f"/api/v1/campaigns/{campaign}/publish", brand_headers)
            return str(campaign)

        for _ in range(deals):
            invitation = write(
                "POST /campaigns/{id}/invitations",
                f"/api/v1/campaigns/{open_campaign()}/invitations",
                brand_headers,
                {"creator_id": str(creator_id)},
            )["id"]
            write(
                "POST /applications/{id}/accept-invitation",
                f"/api/v1/applications/{invitation}/accept-invitation",
                creator_headers,
            )
            application = write(
                None,
                f"/api/v1/campaigns/{open_campaign()}/applications",
                creator_headers,
                {"pitch": "I cover food in Madurai for local families, in Tamil."},
            )["id"]
            offer = write(
                "POST /applications/{id}/offers",
                f"/api/v1/applications/{application}/offers",
                creator_headers,
                {"amount_paise": 900_000},
            )["id"]
            write(
                "POST /applications/{id}/offers/{id}/accept",
                f"/api/v1/applications/{application}/offers/{offer}/accept",
                brand_headers,
            )

        # 2. Bank bulk transfers: set up untimed, only the bulk call is timed.
        for _ in range(BULK_ROUNDS):
            owed = [approved_deal(timed=False) for _ in range(BULK_ROWS)]
            write(
                f"POST /brands/me/payments/mark-paid ({BULK_ROWS} rows)",
                "/api/v1/brands/me/payments/mark-paid",
                brand_headers,
                {
                    "payments": [
                        {
                            "memo_id": memo,
                            "method": "bank_transfer",
                            "reference": f"41234567{i:04d}",
                        }
                        for i, memo in enumerate(owed)
                    ]
                },
            )

        # 3. The rate card, by a creator made for this run.
        account = Account(phone="+919000099999", role="creator")
        db.add(account)
        db.flush()
        db.add(
            Creator(
                account_id=account.id,
                account_role="creator",
                display_name="Measure Creator",
                handle="measure.creator",
                city="Madurai",
                niches=["food"],
                languages=["en"],
            )
        )
        db.flush()
        token, _ = create_access_token(account.id, "creator", now)
        rate_card_headers = {"Authorization": f"Bearer {token}"}
        cards = "/api/v1/creators/me"
        for _ in range(deals):
            write(
                "PUT /creators/me/channels/{platform}",
                f"{cards}/channels/instagram",
                rate_card_headers,
                {
                    "profile_url": "https://instagram.com/measure.creator",
                    "followers": 24_000,
                    "average_views": 6_000,
                },
                method="PUT",
            )
            package = write(
                "POST /creators/me/packages",
                f"{cards}/packages",
                rate_card_headers,
                {
                    "platform": "instagram",
                    "format": "reel",
                    "title": "1 Instagram Reel",
                    "price_paise": 800_000,
                    "delivery_days": 5,
                    "position": 0,
                },
            )["id"]
            write(
                "PATCH /creators/me/packages/{id}",
                f"{cards}/packages/{package}",
                rate_card_headers,
                {"price_paise": 900_000},
                method="PATCH",
            )
            write(
                "DELETE /creators/me/packages/{id}",
                f"{cards}/packages/{package}",
                rate_card_headers,
                method="DELETE",
            )
            write(
                "POST /creators/me/rate-card/publish",
                f"{cards}/rate-card/publish",
                rate_card_headers,
            )
            write(
                "POST /creators/me/rate-card/unpublish",
                f"{cards}/rate-card/unpublish",
                rate_card_headers,
            )

        reported = db.scalars(select(Campaign.id).limit(deals)).all()
        for campaign_id in reported:
            write(
                "POST /reports",
                "/api/v1/reports",
                rate_card_headers,
                {
                    "subject_kind": "campaign",
                    "subject_id": str(campaign_id),
                    "category": "spam",
                    "note": "Measured, then rolled back.",
                },
            )

        # The admin's queue and its clocks (item 51), with those reports in it.
        admin = Account(phone="+919000099998", role="admin")
        db.add(admin)
        db.flush()
        admin_token, _ = create_access_token(admin.id, "admin", now, methods=TWO_FACTORS)
        admin_headers = {"Authorization": f"Bearer {admin_token}"}

        # The admins' login with two factors (item 101), once per report: a
        # fresh phone code each round, and the factor's last step cleared
        # between rounds, since this script's clock stands still and each
        # authenticator code works once.
        secret = bytes(range(20))
        factor = TotpFactor(
            account_id=admin.id,
            secret_ciphertext=second_factor_secrets.seal(secret, admin.id),
            enrolled_at=now,
        )
        db.add(factor)
        db.flush()
        for round_number, _ in enumerate(reported, start=1):
            factor.last_used_step = None
            db.add(
                OtpChallenge(
                    phone=admin.phone,
                    code_hash=hash_otp_code("135790"),
                    expires_at=now + timedelta(minutes=5),
                    created_at=now + timedelta(microseconds=round_number),
                    updated_at=now,
                )
            )
            db.flush()
            write(
                "POST /auth/admin/login",
                "/api/v1/auth/admin/login",
                {},
                {
                    "phone": admin.phone,
                    "code": "135790",
                    "authenticator_code": second_factor.code_at_step(
                        secret, second_factor.step_at(now)
                    ),
                },
            )
        for _ in reported:
            write(
                "GET /admin/reports (queue)",
                "/api/v1/admin/reports",
                admin_headers,
                method="GET",
            )
            write(
                "GET /admin/reports/clocks",
                "/api/v1/admin/reports/clocks",
                admin_headers,
                method="GET",
            )

        # A brand's domain (item 74): claimed, a check asked for, read back.
        # The check itself runs in the background job, never in a request.
        for round_number, _ in enumerate(reported, start=1):
            write(
                "POST /brands/me/domain",
                "/api/v1/brands/me/domain",
                brand_headers,
                {"domain": f"measured{round_number}.in"},
            )
            write(
                "POST /brands/me/domain/check",
                "/api/v1/brands/me/domain/check",
                brand_headers,
            )
            write(
                "GET /brands/me/domain",
                "/api/v1/brands/me/domain",
                brand_headers,
                method="GET",
            )

        # Takedowns (item 52): each reported campaign withheld on an order,
        # the lists read with them in place, discovery read past them, and
        # each lifted again.
        takedowns = []
        for campaign_id in reported:
            takedowns.append(
                write(
                    "POST /admin/takedowns",
                    "/api/v1/admin/takedowns",
                    admin_headers,
                    {
                        "subject_kind": "campaign",
                        "subject_id": str(campaign_id),
                        "basis": "court_order",
                        "issued_by": "High Court of Madras",
                        "order_reference": "WP 1012 of 2026",
                        "received_at": (now - timedelta(hours=1)).isoformat(),
                        "note": "Measured, then rolled back.",
                    },
                )
            )
        owner = db.scalar(
            select(Brand.account_id)
            .join(Campaign, Campaign.brand_id == Brand.id)
            .where(Campaign.id == reported[0])
        )
        owner_token, _ = create_access_token(owner, "brand", now)
        owner_headers = {"Authorization": f"Bearer {owner_token}"}
        for _ in takedowns:
            write(
                "GET /admin/takedowns",
                "/api/v1/admin/takedowns?active=true",
                admin_headers,
                method="GET",
            )
            write(
                "GET /me/takedowns",
                "/api/v1/me/takedowns",
                owner_headers,
                method="GET",
            )
            write(
                "GET /campaigns/discover (with takedowns)",
                "/api/v1/campaigns/discover",
                creator_headers,
                method="GET",
            )
        for takedown in takedowns:
            write(
                "POST /admin/takedowns/{id}/lift",
                f"/api/v1/admin/takedowns/{takedown['id']}/lift",
                admin_headers,
                {"note": "Measured, then rolled back."},
            )

        # The quarterly city rate report (item 84, D-200): built over every
        # seeded creator, agreed fees included (the heavier build), then
        # published, read as the public reads it, and withdrawn, `deals`
        # times; rolled back with the rest. The build is the job's work, not
        # a request, so it is held to the job's 30-second budget.
        for round_number in range(deals):
            quarter = f"{1000 + round_number}-Q1"
            started = time.perf_counter()
            report = rate_report_service.build_body(db, quarter, now, agreed_fees=True)
            # The seeded data lists few cities; a real quarter's report lists
            # about 20, so the stored body is filled out to REPORT_CITIES by
            # repeating the cities found, and the reads are timed on a body
            # that large. The build's time includes this small step.
            if not report.cities:
                raise SystemExit("rate report: no listed city in the seeded data")
            report.cities = [
                report.cities[i % len(report.cities)].model_copy(
                    update={"city": f"Measured city {i + 1}"}
                )
                for i in range(REPORT_CITIES)
            ]
            body = report.model_dump(mode="json")
            db.add(
                CityRateReport(
                    quarter=quarter,
                    method_version=1,
                    body=body,
                    body_sha256=rate_report_service.fingerprint(body),
                    built_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
            db.flush()
            timings["JOB build the rate report"].append(
                (time.perf_counter() - started) * 1000
            )
            # What an admin reads before publishing (D-201), logged.
            write(
                "GET /admin/rate-reports/{quarter}",
                f"/api/v1/admin/rate-reports/{quarter}",
                admin_headers,
                method="GET",
            )
            write(
                "POST /admin/rate-reports/{quarter}/publish",
                f"/api/v1/admin/rate-reports/{quarter}/publish",
                admin_headers,
            )
            write(
                "GET /rate-reports/{quarter}",
                f"/api/v1/rate-reports/{quarter}",
                {},
                method="GET",
            )
            write("GET /rate-reports", "/api/v1/rate-reports", {}, method="GET")
        for round_number in range(deals):
            write(
                "POST /admin/rate-reports/{quarter}/withdraw",
                f"/api/v1/admin/rate-reports/{1000 + round_number}-Q1/withdraw",
                admin_headers,
                {"reason": "Measured, then rolled back."},
            )
        # Each withdrawn quarter corrected under a newer method (D-201): the
        # rebuild is a request, its build over every seeded creator inside it.
        # The method version is raised for these requests only.
        method, rate_report_rules.METHOD_VERSION = rate_report_rules.METHOD_VERSION, 2
        try:
            for round_number in range(deals):
                write(
                    "POST /admin/rate-reports/{quarter}/rebuild",
                    f"/api/v1/admin/rate-reports/{1000 + round_number}-Q1/rebuild",
                    admin_headers,
                )
        finally:
            rate_report_rules.METHOD_VERSION = method

        # The second check (item 82). The phone's caps, like the limiter,
        # are not what is measured, so they are lifted for the run; the
        # code is read from a fake sender, as in the tests. The budget on
        # codes across every number (D-227) still runs its check on every
        # code, so its cost is in the timings, but under a key prefix of its
        # own and caps the run never reaches, so a run neither spends the
        # app's budget nor is stopped by it.
        sender = FakeOtpSender()
        app.dependency_overrides[get_otp_sender] = lambda: sender
        caps, login.OTP_SEND_LIMITS = login.OTP_SEND_LIMITS, ((timedelta(days=1), 10**6),)
        codes_budget_before = budget_lifted()
        notice, settings.upi_notice_version = settings.upi_notice_version, "measured"
        creator_id = decode_access_token(
            creator_headers["Authorization"].removeprefix("Bearer "), now
        ).account_id
        phone = db.get_one(Account, creator_id).phone

        def with_code(name: str, action: str, **fields: str) -> dict:
            write(
                name, "/api/v1/me/step-up", creator_headers, {"action": action, **fields}
            )
            return {**creator_headers, "Step-Up-Code": sender.last_code_for(phone) or ""}

        try:
            for round_number in range(deals):
                upi_id = f"measured{round_number}@okaxis"
                write(
                    "PUT /creators/me/upi (with its code)",
                    "/api/v1/creators/me/upi",
                    with_code("POST /me/step-up", "set_upi_id", upi_id=upi_id),
                    {"upi_id": upi_id, "consent": True, "notice_version": "measured"},
                    method="PUT",
                )
                write(
                    "GET /creators/me/upi",
                    "/api/v1/creators/me/upi",
                    creator_headers,
                    method="GET",
                )
                # Turn about, so each has the ID just set to take away.
                ending = "/upi" if round_number % 2 else "/upi/waiting"
                write(
                    f"DELETE /creators/me{ending}",
                    f"/api/v1/creators/me{ending}",
                    creator_headers,
                    method="DELETE",
                )
                # The export (D-111): asked for, built by the job, then
                # downloaded once, each step timed on its own.
                asked = write(
                    "POST /me/exports",
                    "/api/v1/me/exports",
                    creator_headers,
                )
                started = time.perf_counter()
                data_export_service.run_exports(
                    lambda: nullcontext(db), get_file_store(), now
                )
                timings["job: one data export built"].append(
                    (time.perf_counter() - started) * 1000
                )
                download_headers = with_code(
                    "POST /me/step-up", "download_export", export_id=asked["id"]
                )
                write(
                    "POST /me/exports/{id}/download (with its code)",
                    f"/api/v1/me/exports/{asked['id']}/download",
                    download_headers,
                )
                write(
                    "POST /auth/logout-all (with its code)",
                    "/api/v1/auth/logout-all",
                    with_code("POST /me/step-up", "log_out_everywhere"),
                )

            # Changing the phone number (item 80): both codes, the change, a
            # read and the cancel; then the job making one due change, on an
            # account made for it, timed as one whole run.
            for _ in range(deals):
                new_phone = f"+9197{uuid.uuid4().int % 10**8:08d}"
                current = with_code(
                    "POST /me/step-up", "change_phone", new_phone=new_phone
                )
                write(None, "/api/v1/auth/otp/request", {}, {"phone": new_phone})
                write(
                    "POST /me/phone-change (with both codes)",
                    "/api/v1/me/phone-change",
                    current,
                    {
                        "new_phone": new_phone,
                        "new_phone_code": sender.last_code_for(new_phone) or "",
                    },
                )
                write(
                    "GET /me/phone-change",
                    "/api/v1/me/phone-change",
                    creator_headers,
                    method="GET",
                )
                write(
                    "DELETE /me/phone-change",
                    "/api/v1/me/phone-change",
                    creator_headers,
                    method="DELETE",
                )
                # The same without the current number (D-110), then cancelled.
                lost_phone = f"+9197{uuid.uuid4().int % 10**8:08d}"
                write(None, "/api/v1/auth/otp/request", {}, {"phone": lost_phone})
                write(
                    "POST /me/phone-change/without-current-number",
                    "/api/v1/me/phone-change/without-current-number",
                    creator_headers,
                    {
                        "new_phone": lost_phone,
                        "new_phone_code": sender.last_code_for(lost_phone) or "",
                    },
                )
                write(None, "/api/v1/me/phone-change", creator_headers, method="DELETE")
            for _ in range(deals):
                moving = Account(
                    phone=f"+9196{uuid.uuid4().int % 10**8:08d}", role="creator"
                )
                db.add(moving)
                db.flush()
                db.add(
                    AccountPhoneChange(
                        role=moving.role,
                        proved_by="code",
                        account_id=moving.id,
                        new_phone=f"+9195{uuid.uuid4().int % 10**8:08d}",
                        requested_at=now - PHONE_CHANGE_WAIT,
                        takes_effect_at=now,
                    )
                )
                db.commit()
                started = time.perf_counter()
                run = phone_change_service.run_changes(lambda: nullcontext(db), now)
                timings["job: one phone change made"].append(
                    (time.perf_counter() - started) * 1000
                )
                if run.made != 1:
                    raise SystemExit(f"phone change job: {run}")
            # A login refreshed (D-174 to D-177): a real login through the
            # codes, then its token rotated `deals` times, each refresh
            # reading the login's limit and any change waiting on the account.
            refresh_phone = f"+9194{uuid.uuid4().int % 10**8:08d}"
            write(None, "/api/v1/auth/otp/request", {}, {"phone": refresh_phone})
            tokens = write(
                None,
                "/api/v1/auth/otp/verify",
                {},
                {
                    "phone": refresh_phone,
                    "code": sender.last_code_for(refresh_phone) or "",
                    "role": "creator",
                },
            )
            for _ in range(deals):
                tokens = write(
                    "POST /auth/refresh",
                    "/api/v1/auth/refresh",
                    {},
                    {"refresh_token": tokens["refresh_token"]},
                )
            # Deletion asked for with its code, then cancelled (D-122, D-177),
            # by the creator made for this run, who has no deal to hold it.
            for _ in range(deals):
                write(
                    "POST /me/step-up",
                    "/api/v1/me/step-up",
                    rate_card_headers,
                    {"action": "delete_account"},
                )
                write(
                    "POST /me/deletion (with its code)",
                    "/api/v1/me/deletion",
                    {
                        **rate_card_headers,
                        "Step-Up-Code": sender.last_code_for("+919000099999") or "",
                    },
                )
                write(
                    "DELETE /me/deletion",
                    "/api/v1/me/deletion",
                    rate_card_headers,
                    method="DELETE",
                )
            # A campaign changed, its row locked first (audit C10).
            draft = write(
                None,
                "/api/v1/campaigns",
                brand_headers,
                {
                    "title": "Diwali hampers",
                    "description": "Two reels on our hamper boxes.",
                    "campaign_type": "paid",
                    "budget_min_paise": 500_000,
                    "budget_max_paise": 1_500_000,
                    "cities": ["Madurai"],
                    "niches": ["food"],
                    "deliverables": "2 Instagram reels",
                },
            )["id"]
            for round_number in range(deals):
                write(
                    "PATCH /campaigns/{id}",
                    f"/api/v1/campaigns/{draft}",
                    brand_headers,
                    {"budget_max_paise": 1_500_000 + round_number},
                    method="PATCH",
                )
            measure_direct_offers(db, write, sender, deals, now)
        finally:
            login.OTP_SEND_LIMITS = caps
            budget_restored(codes_budget_before)
            settings.upi_notice_version = notice
            app.dependency_overrides.pop(get_otp_sender, None)
    finally:
        app.dependency_overrides.pop(get_db, None)
        db.close()
        outer.rollback()
        connection.close()

    def budget(name: str) -> int:
        if name.startswith("JOB "):
            return JOB_BUDGET_MS
        return READ_BUDGET_MS if name.startswith("GET ") else WRITE_BUDGET_MS

    return [summarise(name, values, budget(name)) for name, values in timings.items()]


def measure_direct_offers(
    db: Session, write, sender: FakeOtpSender, deals: int, now: datetime
) -> None:
    """Direct offers (D-189), `deals` rounds, rolled back with the rest.

    Each round: a seeded creator sends three offers to new numbers and reads
    its list and one offer; the first link is opened, its code asked for and
    the offer accepted, making a brand and a deal in one transaction; the
    second is withdrawn, the third stopped at its link. Then the hourly job,
    once. The switch is turned on, the link page's placeholder replaced by
    marked measuring text and a measuring name given for the code's template
    (the fake sender sends nothing), for this run only: nothing here is
    notice wording.
    """
    from app.modules.deal_memo import direct_offer_notices as notices
    from app.modules.deal_memo import direct_offer_service

    saved = (
        settings.direct_offers_enabled,
        notices.LINK_PAGE_NOTICE,
        settings.msg91_direct_offer_template,
    )
    settings.direct_offers_enabled = True
    notices.LINK_PAGE_NOTICE = "Measuring text, not a notice."
    settings.msg91_direct_offer_template = "measuring_only"
    try:
        # Ten offers a Tamil Nadu day per creator: three a round, so a
        # seeded creator for each three rounds.
        creators = list(db.scalars(select(Creator.account_id).limit(deals // 3 + 1)))
        offers = "/api/v1/direct-offers"
        link = "/api/v1/direct-offer-link"
        due_on = (now + timedelta(days=30)).date().isoformat()
        for round_number in range(deals):
            token, _ = create_access_token(creators[round_number // 3], "creator", now)
            headers = {"Authorization": f"Bearer {token}"}
            sent = []
            for _ in range(3):
                phone = f"+9193{uuid.uuid4().int % 10**8:08d}"
                body = write(
                    "POST /direct-offers",
                    offers,
                    headers,
                    {
                        "brand_name": "Measured Sweets",
                        "brand_phone": phone,
                        "deliverables": "2 Instagram reels, measured then rolled back",
                        "deliverable_items": [
                            {"platform": "instagram", "format": "reel", "quantity": 2}
                        ],
                        "fee_amount_paise": 900_000,
                        "content_due_on": due_on,
                    },
                )
                sent.append((body, phone))
            write("GET /direct-offers", offers, headers, method="GET")
            write(
                "GET /direct-offers/{id}",
                f"{offers}/{sent[0][0]['id']}",
                headers,
                method="GET",
            )
            (first, phone), (second, _), (third, _) = sent
            held = {"Offer-Token": first["link_token"]}
            write("GET /direct-offer-link", link, held, method="GET")
            write(
                "POST /auth/direct-offer-link/code",
                "/api/v1/auth/direct-offer-link/code",
                held,
            )
            write(
                "POST /auth/direct-offer-link/accept",
                "/api/v1/auth/direct-offer-link/accept",
                held,
                {
                    "brand_name": "Measured Sweets",
                    "email": f"measured-{uuid.uuid4().hex[:12]}@example.com",
                    "date_of_birth": "1990-04-14",
                    "code": sender.last_code_for(phone) or "",
                    "terms_sha256": first["terms_sha256"],
                },
            )
            write(
                "POST /direct-offers/{id}/withdraw",
                f"{offers}/{second['id']}/withdraw",
                headers,
            )
            write(
                "POST /direct-offer-link/stop",
                f"{link}/stop",
                {"Offer-Token": third["link_token"]},
            )
        started = time.perf_counter()
        direct_offer_service.expire_and_erase(db, now + timedelta(days=45))
        write_timing = (time.perf_counter() - started) * 1000
        print(f"  job: direct offers expired and erased, one run: {write_timing:.1f} ms")
    finally:
        (
            settings.direct_offers_enabled,
            notices.LINK_PAGE_NOTICE,
            settings.msg91_direct_offer_template,
        ) = saved


# The hourly job's purge of old login codes (D-207, "purge after 24 h"): it
# reads the whole `otp_challenge` table, which grows with every login, so it
# is measured at a size of its own, not on the seed's few codes.
PURGE_CODES = 50_000
# Numbers made up for the run with an account each, three codes apiece, aged
# 0 to 48 hours: the job never deletes them, but it reads past them.
HELD_NUMBERS = 2_000
HELD_CODES_PER_NUMBER = 3
UNHELD_CODES_PER_NUMBER = 4


def measure_code_purge(codes: int, runs: int, now: datetime, explain: bool) -> list[dict]:
    """The hourly direct-offer job's purge of old login codes (D-207), on
    `codes` made-up `otp_challenge` rows, timed, then rolled back.

    All inside one transaction rolled back at the end, so the database keeps
    no row it did not have. `HELD_NUMBERS` made-up numbers get an account
    each (a brand's, made for the run) and three codes apiece, aged 0 to 48
    hours, the first of them a direct offer's code (D-235), which the job
    deletes once 24 hours old whoever holds the number, and the other two
    login codes, which it never deletes; the rest of the codes go to new
    numbers no account holds, four each. Two cases, each inside a savepoint
    of its own: those unheld codes aged 0 to 48 hours (a backlog) or 0 to 25
    hours (near steady); then `ANALYZE`. Each of `runs` runs is timed with
    `time.perf_counter` inside a savepoint rolled back after it, so every
    run meets the same rows: the whole job (`expire_and_erase`), then the
    purge statement alone. The job's commit is a savepoint's release here,
    not a real commit. With `explain`, the purge statement's plan in the
    backlog case, `EXPLAIN (ANALYZE, BUFFERS)`, rolled back too.
    """
    from app.modules.deal_memo import direct_offer_service

    rng = random.Random(149)  # noqa: S311 - repeatable made-up ages, not security
    timings: dict[str, list[float]] = defaultdict(list)
    connection = engine.connect()
    outer = connection.begin()
    db = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        held = [f"+9165{n:08d}" for n in range(HELD_NUMBERS)]
        connection.execute(
            pg_insert(Account).on_conflict_do_nothing(),
            [{"phone": phone, "role": "brand"} for phone in held],
        )
        held_codes = min(codes, HELD_NUMBERS * HELD_CODES_PER_NUMBER)
        unheld_numbers = (codes - held_codes) // UNHELD_CODES_PER_NUMBER

        def code(phone: str, max_age: timedelta, purpose: str = "login") -> dict:
            made = now - max_age * rng.random()
            return {
                "phone": phone,
                "purpose": purpose,
                "code_hash": "0" * 64,
                "expires_at": made + OTP_TTL,
                "created_at": made,
                "updated_at": made,
            }

        for case, unheld_age in (("backlog", 48), ("near steady", 25)):
            made = connection.begin_nested()
            rows = [
                code(
                    held[n // HELD_CODES_PER_NUMBER],
                    timedelta(hours=48),
                    "direct_offer" if n % HELD_CODES_PER_NUMBER == 0 else "login",
                )
                for n in range(held_codes)
            ]
            rows += [
                code(f"+9196{n:08d}", timedelta(hours=unheld_age))
                for n in range(unheld_numbers)
                for _ in range(UNHELD_CODES_PER_NUMBER)
            ]
            connection.execute(insert(OtpChallenge), rows)
            connection.execute(text("ANALYZE otp_challenge"))
            past = connection.execute(
                text(
                    "SELECT count(*) FROM otp_challenge o WHERE o.created_at <= :cut"
                    " AND (o.purpose = 'direct_offer'"
                    " OR NOT EXISTS (SELECT 1 FROM account a WHERE a.phone = o.phone))"
                ),
                {"cut": now - login.CODES_COUNTED_FOR},
            ).scalar_one()
            total = connection.execute(
                text("SELECT count(*) FROM otp_challenge")
            ).scalar_one()
            expected = min(past, direct_offer_service.JOB_BATCH)
            print(
                f"  code purge, {case}: {total} codes, {past} past 24 hours (numbers "
                f"no account holds, and offer codes), {expected} deleted a run"
            )
            for _ in range(runs):
                run = connection.begin_nested()
                started = time.perf_counter()
                done = direct_offer_service.expire_and_erase(db, now)
                timings[f"JOB code purge, {case}: whole job"].append(
                    (time.perf_counter() - started) * 1000
                )
                run.rollback()
                if done.codes_deleted != expected:
                    raise SystemExit(
                        f"code purge: {done.codes_deleted} deleted, not {expected}"
                    )
                run = connection.begin_nested()
                started = time.perf_counter()
                deleted = login.forget_old_codes_of_unheld_numbers(
                    db, now, limit=direct_offer_service.JOB_BATCH
                )
                timings[f"JOB code purge, {case}: statement"].append(
                    (time.perf_counter() - started) * 1000
                )
                db.rollback()
                run.rollback()
                if deleted != expected:
                    raise SystemExit(f"code purge: {deleted} deleted, not {expected}")
            if explain and case == "backlog":
                print_purge_plan(connection, db, now, direct_offer_service.JOB_BATCH)
            made.rollback()
    finally:
        db.close()
        outer.rollback()
        connection.close()
    return [summarise(name, values, JOB_BUDGET_MS) for name, values in timings.items()]


def print_purge_plan(connection, db: Session, now: datetime, limit: int) -> None:
    """The purge statement exactly as the code sends it, captured from the
    driver, then run under `EXPLAIN (ANALYZE, BUFFERS)`; both rolled back."""
    sent: list[tuple[str, object]] = []

    def capture(conn, cursor, statement, parameters, context, executemany) -> None:
        if statement.lstrip().upper().startswith("DELETE FROM OTP_CHALLENGE"):
            sent.append((statement, parameters))

    run = connection.begin_nested()
    event.listen(connection, "before_cursor_execute", capture)
    try:
        login.forget_old_codes_of_unheld_numbers(db, now, limit=limit)
    finally:
        event.remove(connection, "before_cursor_execute", capture)
        db.rollback()
        run.rollback()
    statement, parameters = sent[0]
    print("\n  The purge statement, as sent:\n   ", " ".join(statement.split()))
    run = connection.begin_nested()
    try:
        plan = connection.exec_driver_sql(
            "EXPLAIN (ANALYZE, BUFFERS) " + statement, parameters
        ).scalars()
        for line in plan:
            print("   ", line)
    finally:
        run.rollback()


def print_results(results: list[dict]) -> int:
    """The table, one row a timing; how many are over their budget."""
    print(
        f"{'endpoint':42} {'p50 ms':>8} {'p95 ms':>8} {'max ms':>8} {'budget':>8}  verdict"
    )
    failures = 0
    for row in results:
        ok = row["p95"] <= row["budget"]
        failures += 0 if ok else 1
        print(
            f"{row['name']:42} {row['p50']:8.1f} {row['p95']:8.1f} {row['max']:8.1f} "
            f"{row['budget']:8d}  {'OK' if ok else 'OVER BUDGET'}"
        )
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=50)
    parser.add_argument("--explain", action="store_true", help="Also print query plans")
    parser.add_argument(
        "--deals",
        type=int,
        default=30,
        help="Whole deals to take through the writes, rolled back afterwards",
    )
    parser.add_argument(
        "--purge-codes",
        type=int,
        default=PURGE_CODES,
        help="Login codes made up for the hourly job's purge, rolled back (0 skips it)",
    )
    parser.add_argument(
        "--purge-runs", type=int, default=30, help="Timed runs of each purge case"
    )
    parser.add_argument(
        "--purge-only",
        action="store_true",
        help="Measure the code purge alone, skipping every route",
    )
    args = parser.parse_args()

    if settings.environment != "local":
        print(
            f"Refusing to run outside local (ENVIRONMENT={settings.environment}).",
            file=sys.stderr,
        )
        return 1

    if args.purge_only:
        purged = measure_code_purge(
            args.purge_codes, args.purge_runs, datetime.now(UTC), args.explain
        )
        print()
        return 1 if print_results(purged) else 0

    with SessionLocal() as db:
        # A brand that actually owns campaigns with applications.
        brand_id = db.execute(
            text(
                "SELECT c.brand_id FROM application a JOIN campaign c ON c.id = a.campaign_id "
                "GROUP BY c.brand_id ORDER BY count(*) DESC LIMIT 1"
            )
        ).scalar()
        brand = (
            db.get(Brand, brand_id)
            if brand_id
            else db.scalars(select(Brand).limit(1)).first()
        )
        creator = db.scalars(select(Creator).limit(1)).first()
        campaign = db.scalars(
            select(Campaign).where(Campaign.status == "open").limit(1)
        ).first()
        # The brand's own busiest campaign: the endpoint refuses other brands.
        busiest = db.execute(
            text(
                "SELECT a.campaign_id, count(*) AS n FROM application a "
                "JOIN campaign c ON c.id = a.campaign_id "
                "WHERE c.brand_id = :brand_id "
                "GROUP BY a.campaign_id ORDER BY n DESC LIMIT 1"
            ),
            {"brand_id": brand.id},
        ).first()
        # The largest media kit and public page: the most packages, published.
        fullest = db.execute(
            text(
                "SELECT c.id, c.handle FROM creator c "
                "LEFT JOIN creator_package p ON p.creator_id = c.id "
                "WHERE c.passport_published_at IS NOT NULL "
                "GROUP BY c.id ORDER BY count(p.id) DESC LIMIT 1"
            )
        ).first()
        counts = db.execute(
            text(
                "SELECT (SELECT count(*) FROM campaign), (SELECT count(*) FROM application),"
                " (SELECT count(*) FROM creator), (SELECT count(*) FROM creator_package)"
            )
        ).first()

    if brand is None or creator is None or campaign is None or fullest is None:
        print(
            "No sample data. Run: python scripts/seed_dev_data.py --reset",
            file=sys.stderr,
        )
        return 1

    # A fixed clock keeps tokens valid for the whole run.
    now = datetime.now(UTC)
    app.dependency_overrides[get_now] = lambda: now
    brand_token, _ = create_access_token(brand.account_id, "brand", now)
    # Logged in two months ago, as a seeded creator would be: changing a
    # phone number asks for a login a week old, or 30 days without the
    # current number (D-109, D-110).
    creator_token, _ = create_access_token(
        creator.account_id, "creator", now, authenticated_at=now - timedelta(days=60)
    )
    brand_headers = {"Authorization": f"Bearer {brand_token}"}
    creator_headers = {"Authorization": f"Bearer {creator_token}"}
    busiest_campaign_id = busiest[0] if busiest else campaign.id

    client = TestClient(app)
    results = [
        measure(
            client,
            "GET /campaigns/discover",
            "GET",
            "/api/v1/campaigns/discover",
            creator_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        measure(
            client,
            "GET /campaigns/discover?city&niche",
            "GET",
            "/api/v1/campaigns/discover?city=Madurai&niche=food",
            creator_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        # Matching both ways, ranked by meaning and exact words fused (D-167):
        # the keyword ranking runs inside the filter, on every row that passes.
        measure(
            client,
            "GET /campaigns/{id}/matches (busiest)",
            "GET",
            f"/api/v1/campaigns/{busiest_campaign_id}/matches",
            brand_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        measure(
            client,
            "GET /campaigns/discover/for-me",
            "GET",
            "/api/v1/campaigns/discover/for-me",
            creator_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        measure(
            client,
            "GET /campaigns (mine)",
            "GET",
            "/api/v1/campaigns",
            brand_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        measure(
            client,
            "GET /campaigns/{id}",
            "GET",
            f"/api/v1/campaigns/{campaign.id}",
            creator_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        # Each counts only campaigns still taking applications by the
        # Tamil Nadu date (audit C11, D-180).
        measure(
            client,
            "GET /cities/{city}/figures",
            "GET",
            "/api/v1/cities/Madurai/figures",
            {},
            args.runs,
            READ_BUDGET_MS,
        ),
        measure(
            client,
            "GET /me/attention (creator)",
            "GET",
            "/api/v1/me/attention",
            creator_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        measure(
            client,
            "GET /me/attention (brand)",
            "GET",
            "/api/v1/me/attention",
            brand_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        measure(
            client,
            "GET /campaigns/{id}/applications",
            "GET",
            f"/api/v1/campaigns/{busiest_campaign_id}/applications",
            brand_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        measure(
            client,
            "GET /applications/me",
            "GET",
            "/api/v1/applications/me",
            creator_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        measure(
            client,
            "GET /auth/me",
            "GET",
            "/api/v1/auth/me",
            creator_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        measure(
            client,
            "GET /creators/{id}/media-kit",
            "GET",
            f"/api/v1/creators/{fullest.id}/media-kit",
            brand_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        # Every record read by id answers through a block check (D-175, D-177).
        measure(
            client,
            "GET /creators/{id}/delivery-record",
            "GET",
            f"/api/v1/creators/{fullest.id}/delivery-record",
            brand_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        measure(
            client,
            "GET /creators/{id}/response-times",
            "GET",
            f"/api/v1/creators/{fullest.id}/response-times",
            brand_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        measure(
            client,
            "GET /creators/{id}/feedback",
            "GET",
            f"/api/v1/creators/{fullest.id}/feedback",
            brand_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        measure(
            client,
            "GET /brands/{id}/reliability",
            "GET",
            f"/api/v1/brands/{brand.id}/reliability",
            creator_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        measure(
            client,
            "GET /brands/{id}/response-times",
            "GET",
            f"/api/v1/brands/{brand.id}/response-times",
            creator_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        measure(
            client,
            "GET /brands/{id}/feedback",
            "GET",
            f"/api/v1/brands/{brand.id}/feedback",
            creator_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        measure(
            client,
            "GET /creators/by-handle/{handle}",
            "GET",
            f"/api/v1/creators/by-handle/{fullest.handle}",
            {},
            args.runs,
            READ_BUDGET_MS,
        ),
        measure(
            client,
            "GET /rate-guidance (niche and city)",
            "GET",
            "/api/v1/rate-guidance?platform=instagram&format=reel"
            "&followers=20000&niche=food&city=Madurai",
            brand_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        # A reporter's own reports and what became of each (item 102).
        measure(
            client,
            "GET /reports/mine",
            "GET",
            "/api/v1/reports/mine",
            brand_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
        # Creator search: the query a brand runs most. Each filter joins or
        # scans something different, so each shape is timed on its own.
        *(
            measure(
                client,
                name,
                "GET",
                f"/api/v1/creators{query}",
                brand_headers,
                args.runs,
                READ_BUDGET_MS,
            )
            for name, query in (
                ("GET /creators (search, no filter)", ""),
                ("GET /creators?niche&city", "?niche=food&city=Madurai"),
                (
                    "GET /creators?platform&followers",
                    "?platform=instagram&min_followers=10000&max_followers=100000",
                ),
                (
                    "GET /creators?max_price&format",
                    "?max_price_paise=1500000&format=reel",
                ),
                ("GET /creators?q (words)", "?q=food"),
            )
        ),
        # Plain words read as filters (item 64): one grouped query over every
        # findable creator's city, then the rules, which take no database.
        measure(
            client,
            "GET /creators/search-reading",
            "GET",
            "/api/v1/creators/search-reading?words="
            + quote(
                "Café creators in Coimbatore, 5k to 20k followers, "
                "under ₹15,000 a reel on Instagram, free on 14 December"
            ),
            brand_headers,
            args.runs,
            READ_BUDGET_MS,
        ),
    ]
    results += measure_writes(args.deals, brand_headers, creator_headers, creator.id, now)
    if args.purge_codes:
        results += measure_code_purge(
            args.purge_codes, args.purge_runs, now, args.explain
        )
    app.dependency_overrides.clear()
    limiter.reset()

    print(
        f"Rows: {counts[0]} campaigns, {counts[1]} applications, "
        f"{counts[2]} creators, {counts[3]} packages"
    )
    print(f"Runs per read: {args.runs}; whole deals for the writes: {args.deals}\n")
    failures = print_results(results)

    if args.explain:
        print("\nQuery plans:")
        with SessionLocal() as db:
            for name, sql in EXPLAINED_QUERIES.items():
                print(f"\n--- {name}")
                params = (
                    {"campaign_id": busiest_campaign_id} if ":campaign_id" in sql else {}
                )
                plan = (
                    db.execute(text(f"EXPLAIN (ANALYZE, BUFFERS) {sql}"), params)
                    .scalars()
                    .all()
                )
                for line in plan:
                    print("   ", line)

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
