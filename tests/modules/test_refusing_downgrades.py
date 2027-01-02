"""Every downgrade that would destroy unrecoverable data refuses while it exists.

database.md section 6: losing such data must be a deliberate act, never a
side effect of a rollback. Forty-five migrations refuse. Until 14 October 2026 each
refusal had been proven only by hand, in the session that wrote it
(database.md gap 6, item 98); a later edit to one could have let a rollback
drop a deal's record or a person's block without anyone noticing.

Each test writes the data a migration guards, inside the test's rolled-back
transaction, then runs that migration's real `downgrade()` on the same
connection and watches it refuse. Where the refusal counts rows, the count
must include the row written here, so a table that already held rows cannot
make the test pass by luck. The refusal comes before any schema change, and
the transaction is rolled back regardless, so nothing is ever dropped.
"""

import importlib.util
import uuid
from datetime import timedelta
from pathlib import Path
from types import ModuleType

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.admin.models.report import Report
from app.modules.deal_memo import record_service
from app.modules.deal_memo.models import DealMemo
from app.modules.disputes.models import Dispute
from app.modules.payment_status.correction_models import PaymentReferenceCorrection
from app.modules.payment_status.models import PaymentStatus
from app.modules.payment_status.sent_again_models import PaymentSentAgain
from tests.deal_flow import accepted_memo, brand_user, creator_user
from tests.factories import FIXED_NOW, build_brand, create_account, unique_test_phone

VERSIONS = Path(__file__).resolve().parents[2] / "alembic" / "versions"

# Every migration whose downgrade refuses, by revision. A test below fails if
# a migration starts or stops refusing without this list changing.
REFUSING = {
    "0942f3ef82c3": "admin accounts",
    "4a2f6982641f": "takedowns, and the admin log's entries about them",
    "2c3bf71783d2": "invitations",
    "429278d02ad2": "decline dates, change requests, first answers",
    "8c960d1db341": "how accounts arrived",
    "b3172a361a61": "proof readings on the deal record",
    "c45a9831e0c9": "proof files",
    "e39beab4e841": "creator UPI IDs",
    "e591b300cca7": "blocks",
    "f0ec9547afcc": "reports and suspensions for impersonation or intimate content",
    "f276d2c6ce1e": "cleaned proof files on the deal record",
    "90b4db0fd32a": "admins' authenticators, set up or waiting",
    "8a974ebde203": "brands' verified domains",
    "44fc99b873a7": "new UPI IDs waiting their 24 hours, each with its consent",
    "d18c285488f0": "new phone numbers waiting their 72 hours, each proven by two codes",
    "8bfc55b8e5fe": "new phone numbers waiting 7 days without the current number",
    "928b6af0172c": "data exports being prepared, or with a file still stored",
    "ceeda50f8c0b": "passkeys guarding people's accounts",
    "de322e936678": "notices telling people one of their sessions was ended",
    "82bb81b5eed4": "admins' clearances of look-alike brand names, and their log entries",
    "b7e026caa4a9": "accounts waiting to be deleted, or deleted, which lack a number",
    "8b6662af4839": "counter-offers on quotes, both sides' record of the negotiation",
    "3cab62503c56": "numbers holding both a brand and a creator account",
    "413468ae18cf": "memos sealed with their deliverables, and the deliverables themselves",
    "a9188046bec4": "deal notes, and their sealed record entries",
    "3c527a80ee4e": "brands' saved lists of creators",
    "d78ed34127dd": "creators' campaign alerts",
    "b7c240ab2d4b": "barter shipments, and their sealed record entries",
    "3734d5492968": "connected accounts, and the deletions Meta asked for",
    "a2a642dc46be": "feedback on finished deals, and their sealed record entries",
    "2de4ccbd813c": "assistants' tokens, working or not",
    "ca39bd0286c5": "sign-ins limited as possibly a new holder of the number",
    "e5b1c7d3a940": "recovery codes that still work",
    "b7e40c92d1f6": "phone changes waiting, and how each was proved",
    "bbddb2e7bb0d": "memos sealed with terms version 3, drafts, and their sealed entries",
    "2d1e67a96a45": "images on drafts, and their sealed cleanings",
    "6de6ca38de81": "brand team memberships and invites, live or ended",
    "7ac9c63d532e": "notices telling creators a brand changed hands",
    "c84a7e2d5b19": "published quarterly rate reports, and their admin log entries",
    "a4d2c8f70e13": "offers to hand a brand over, and that they were accepted",
    "3c9e5a71d0b8": "who handed a brand over, which keeps their debts with them",
    "7d1b6f0c2e94": "payments a creator says never arrived, and their sealed entries",
    "d7a3c5e9f012": "payment references corrected, and their sealed entries",
    "f6c1a9d4e257": "payments both sides have disputed",
    "a7d2c95e1b48": "two open reports by one person about one item",
    "5e9c1a7d30b4": "answers about less than agreed arriving, and their entries",
    "35180212908a": "direct offers, their hidden campaigns and applications, sealed entries",
    "b3f8a1c6d290": "brands' answers to payments that never came, and both came",
    "e7b2d9c4a610": "deals a brand cancelled while the creator was suspended",
}


def migration(revision: str) -> ModuleType:
    (path,) = VERSIONS.glob(f"{revision}_*.py")
    spec = importlib.util.spec_from_file_location(f"migration_{revision}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def refusal(db: Session, revision: str) -> str:
    """Run the migration's downgrade on the test's connection; return why it refused."""
    context = MigrationContext.configure(db.connection())
    with pytest.raises(RuntimeError) as refused, Operations.context(context):
        migration(revision).downgrade()
    return str(refused.value)


def count(db: Session, sql: str) -> int:
    return int(db.execute(text(sql)).scalar_one())


def test_the_list_is_every_refusing_downgrade():
    refusing = {
        path.name.split("_", 1)[0]
        for path in VERSIONS.glob("*.py")
        if "raise RuntimeError"
        in path.read_text(encoding="utf-8").split("def downgrade", 1)[-1]
    }

    assert refusing == set(REFUSING)


def test_admin_accounts(db):
    before = count(db, "SELECT count(*) FROM account WHERE role = 'admin'")
    create_account(db, "admin")
    db.flush()

    assert f"{before + 1} admin account(s) exist" in refusal(db, "0942f3ef82c3")


def test_invitations(client, db, clock):
    before = count(db, "SELECT count(*) FROM application WHERE origin = 'invited'")
    brand = brand_user(db, clock)
    creator = creator_user(db, clock)
    campaign_id = client.post(
        "/api/v1/campaigns",
        json={
            "title": "Pongal sweets launch",
            "description": "Three reels featuring our new sweet box.",
            "campaign_type": "paid",
            "budget_min_paise": 500_000,
            "budget_max_paise": 1_500_000,
            "cities": ["Madurai"],
            "niches": ["food"],
            "deliverables": "3 Instagram reels",
        },
        headers=brand.headers,
    ).json()["id"]
    client.post(f"/api/v1/campaigns/{campaign_id}/publish", headers=brand.headers)
    creator_id = db.execute(
        text("SELECT id FROM creator WHERE account_id = :a"), {"a": creator.account_id}
    ).scalar_one()
    invited = client.post(
        f"/api/v1/campaigns/{campaign_id}/invitations",
        json={"creator_id": str(creator_id)},
        headers=brand.headers,
    )
    assert invited.status_code == 201, invited.text

    assert f"{before + 1} invitation(s) exist" in refusal(db, "2c3bf71783d2")


def test_decline_dates_change_requests_and_first_answers(client, db, clock):
    before = count(
        db,
        "SELECT (SELECT count(*) FROM deal_memo WHERE declined_at IS NOT NULL"
        " OR change_request_message IS NOT NULL)"
        " + (SELECT count(*) FROM application WHERE first_answered_at IS NOT NULL)",
    )
    # An accepted deal: its application was answered once, so one row.
    accepted_memo(client, brand_user(db, clock), creator_user(db, clock))

    assert f"{before + 1} rows hold" in refusal(db, "429278d02ad2")


def test_how_accounts_arrived(db):
    before = count(db, "SELECT count(*) FROM account_attribution")
    account = create_account(db, "creator")
    db.execute(
        text("INSERT INTO account_attribution (account_id, source) VALUES (:a, 'other')"),
        {"a": account.id},
    )

    assert f"{before + 1} accounts have their arrival recorded" in refusal(
        db, "8c960d1db341"
    )


@pytest.mark.parametrize(
    ("revision", "kind"),
    [("b3172a361a61", "proof_results_read"), ("f276d2c6ce1e", "proof_file_cleaned")],
)
def test_entries_on_the_deal_record(client, db, clock, revision, kind):
    before = count(db, f"SELECT count(*) FROM deal_record_entry WHERE kind = '{kind}'")  # noqa: S608 - a fixed kind from the parameters above
    memo_id = accepted_memo(client, brand_user(db, clock), creator_user(db, clock))
    memo = db.get(DealMemo, uuid.UUID(memo_id))
    assert memo is not None
    record_service.append(db, memo, kind=kind, actor_role="system", now=clock.now)
    db.flush()

    assert f"{before + 1} {kind} record entries exist" in refusal(db, revision)


def test_proof_files(client, db, clock):
    creator = creator_user(db, clock)
    memo_id = accepted_memo(client, brand_user(db, clock), creator)
    db.execute(
        text(
            "INSERT INTO proof_file (deal_memo_id, uploader_account_id, storage_key,"
            " content_type, size_bytes, sha256)"
            " VALUES (:m, :a, 'proof-files/test', 'image/png', 1, repeat('a', 64))"
        ),
        {"m": memo_id, "a": creator.account_id},
    )

    assert "proof files exist" in refusal(db, "c45a9831e0c9")


def test_creator_upi_ids(db, clock):
    before = count(db, "SELECT count(*) FROM creator_upi")
    creator = creator_user(db, clock)
    db.execute(
        text(
            "INSERT INTO creator_upi (creator_id, upi_id, consented_at, notice_version)"
            " SELECT id, 'priya.reels@okaxis', now(), 'v1' FROM creator WHERE account_id = :a"
        ),
        {"a": creator.account_id},
    )

    assert f"{before + 1} creator UPI ID(s) exist" in refusal(db, "e39beab4e841")


def test_blocks(db):
    before = count(db, "SELECT count(*) FROM account_block")
    blocker, blocked = create_account(db, "brand"), create_account(db, "creator")
    db.execute(
        text(
            "INSERT INTO account_block (blocker_account_id, blocked_account_id) VALUES (:a, :b)"
        ),
        {"a": blocker.id, "b": blocked.id},
    )

    assert f"{before + 1} block(s) exist" in refusal(db, "e591b300cca7")


IMPERSONATION_OR_INTIMATE = (
    "SELECT (SELECT count(*) FROM report"
    " WHERE category IN ('impersonation', 'intimate_content'))"
    " + (SELECT count(*) FROM account"
    " WHERE suspension_reason IN ('impersonation', 'intimate_content'))"
)


def test_reports_for_impersonation_or_intimate_content(db):
    before = count(db, IMPERSONATION_OR_INTIMATE)
    reporter = create_account(db, "brand")
    db.execute(
        text(
            "INSERT INTO report (reporter_account_id, subject_kind, subject_id, category,"
            " status, created_at, due_at) VALUES (:a, 'creator', :s, 'impersonation',"
            " 'open', now(), now() + interval '2 hours')"
        ),
        {"a": reporter.id, "s": uuid.uuid4()},
    )

    assert f"{before + 1} reports or suspensions" in refusal(db, "f0ec9547afcc")


def test_suspensions_for_intimate_content(db):
    before = count(db, IMPERSONATION_OR_INTIMATE)
    account = create_account(db, "creator")
    db.execute(
        text(
            "UPDATE account SET suspended_at = now(), suspension_reason = 'intimate_content'"
            " WHERE id = :a"
        ),
        {"a": account.id},
    )

    assert f"{before + 1} reports or suspensions" in refusal(db, "f0ec9547afcc")


TAKEDOWNS = (
    "SELECT (SELECT count(*) FROM takedown) + (SELECT count(*) FROM admin_action"
    " WHERE action IN ('withhold', 'lift_withhold'))"
)


def test_takedowns(db):
    """The IT Rules ask us to keep what was withheld and its record (item 52)."""
    before = count(db, TAKEDOWNS)
    admin, owner = create_account(db, "admin"), create_account(db, "brand")
    db.execute(
        text(
            "INSERT INTO takedown (subject_kind, subject_id, owner_account_id, basis,"
            " issued_by, order_reference, received_at, due_at, withheld_at,"
            " withheld_by_account_id, preserved)"
            " VALUES ('brand', :s, :o, 'court_order', 'High Court of Madras',"
            " 'WP 1 of 2026', now() - interval '1 hour', now() + interval '2 hours',"
            " now(), :a, '{}')"
        ),
        {"s": uuid.uuid4(), "o": owner.id, "a": admin.id},
    )

    assert f"{before + 1} takedowns or admin log entries" in refusal(db, "4a2f6982641f")


def test_admin_log_entries_about_takedowns(db):
    """The log never loses an entry, so its new actions cannot be listed away."""
    before = count(db, TAKEDOWNS)
    admin = create_account(db, "admin")
    db.execute(
        text(
            "INSERT INTO admin_action (admin_account_id, action, note)"
            " VALUES (:a, 'lift_withhold', 'The order was set aside.')"
        ),
        {"a": admin.id},
    )

    assert f"{before + 1} takedowns or admin log entries" in refusal(db, "4a2f6982641f")


def test_admins_authenticators(db):
    before = count(db, "SELECT count(*) FROM totp_factor")
    admin = create_account(db, "admin")
    db.flush()
    db.execute(
        text(
            "INSERT INTO totp_factor (account_id, ticket_hash, ticket_expires_at)"
            " VALUES (:account_id, :ticket_hash, now() + interval '15 minutes')"
        ),
        {"account_id": admin.id, "ticket_hash": "0" * 64},
    )

    assert f"{before + 1} admin authenticators" in refusal(db, "90b4db0fd32a")


def test_brands_verified_domains(db):
    before = count(db, "SELECT count(*) FROM brand_domain WHERE status = 'verified'")
    brand = build_brand(db, email=f"domain-{uuid.uuid4().hex[:12]}@example.com")
    db.add(brand)
    db.flush()
    db.execute(
        text(
            "INSERT INTO brand_domain (brand_id, domain, token, status, claimed_at,"
            " token_expires_at, verified_at, last_checked_at, last_result,"
            " last_found_at)"
            " VALUES (:brand, :domain, repeat('a', 26), 'verified', now(),"
            " now() + interval '7 days', now(), now(), 'found', now())"
        ),
        {"brand": brand.id, "domain": f"d{uuid.uuid4().hex[:12]}.in"},
    )

    assert f"{before + 1} brands have a verified domain" in refusal(db, "8a974ebde203")


def test_new_upi_ids_waiting(db, clock):
    before = count(db, "SELECT count(*) FROM creator_upi_change")
    creator = creator_user(db, clock)
    db.execute(
        text(
            "INSERT INTO creator_upi_change "
            "(creator_id, upi_id, consented_at, notice_version, usable_at) "
            "SELECT id, 'priya.new@okaxis', now(), 'v1', now() + interval '24 hours' "
            "FROM creator WHERE account_id = :a"
        ),
        {"a": creator.account_id},
    )

    assert f"{before + 1} creators have a new UPI ID waiting" in refusal(
        db, "44fc99b873a7"
    )


def test_new_phone_numbers_waiting(db):
    before = count(db, "SELECT count(*) FROM account_phone_change")
    account = create_account(db, "brand")
    db.execute(
        text(
            "INSERT INTO account_phone_change "
            "(account_id, role, proved_by, new_phone, requested_at, takes_effect_at) "
            "VALUES (:a, 'brand', 'code', :p, now(), now() + interval '72 hours')"
        ),
        {"a": account.id, "p": unique_test_phone()},
    )

    assert f"{before + 1} accounts are waiting to move to a new phone number" in (
        refusal(db, "d18c285488f0")
    )


def test_new_phone_numbers_waiting_without_the_current_number(db):
    before = count(
        db, "SELECT count(*) FROM account_phone_change WHERE without_current_number"
    )
    account = create_account(db, "creator")
    db.execute(
        text(
            "INSERT INTO account_phone_change (account_id, role, proved_by, "
            "new_phone, requested_at, takes_effect_at, without_current_number) "
            "VALUES (:a, 'creator', 'login', :p, now(), now() + interval '7 days', true)"
        ),
        {"a": account.id, "p": unique_test_phone()},
    )

    assert f"{before + 1} accounts are waiting to move to a new phone number without" in (
        refusal(db, "8bfc55b8e5fe")
    )


def test_data_exports_with_a_file_still_stored(db):
    before = count(
        db,
        "SELECT count(*) FROM data_export WHERE failed_at IS NULL "
        "AND (ready_at IS NULL OR file_deleted_at IS NULL)",
    )
    account = create_account(db, "creator")
    db.execute(
        text("INSERT INTO data_export (account_id, requested_at) VALUES (:a, now())"),
        {"a": account.id},
    )

    assert f"{before + 1} data exports are being prepared or have a file" in refusal(
        db, "928b6af0172c"
    )


def test_passkeys(db):
    before = count(db, "SELECT count(*) FROM passkey")
    account = create_account(db, "creator")
    db.execute(
        text(
            "INSERT INTO passkey (account_id, credential_id, public_key, sign_count, "
            "aaguid, backup_eligible, backup_state, name) VALUES (:a, :c, :k, 0, "
            ":g, true, true, 'My phone')"
        ),
        {
            "a": account.id,
            "c": uuid.uuid4().bytes,
            "k": b"\xa1\x01\x02",
            "g": uuid.UUID(int=0),
        },
    )

    assert f"{before + 1} passkeys are on people's accounts" in refusal(
        db, "ceeda50f8c0b"
    )


def test_notices_that_a_session_was_ended(db):
    before = count(
        db, "SELECT count(*) FROM notification WHERE notification_type = 'session_ended'"
    )
    account = create_account(db, "creator")
    db.execute(
        text(
            "INSERT INTO notification (account_id, notification_type, details) "
            "VALUES (:a, 'session_ended', '{}')"
        ),
        {"a": account.id},
    )

    assert f"{before + 1} notices tell people that one of their sessions" in refusal(
        db, "de322e936678"
    )


def test_clearances_of_look_alike_names(db):
    before = count(db, "SELECT count(*) FROM brand WHERE name_cleared IS NOT NULL")
    brand = build_brand(db, email=f"r-{uuid.uuid4().hex[:10]}@example.com")
    db.add(brand)
    db.flush()
    db.execute(
        text(
            "UPDATE brand SET name_cleared = name, name_cleared_at = now() WHERE id = :b"
        ),
        {"b": brand.id},
    )

    assert f"{before + 1} brands hold an admin's clearance" in refusal(db, "82bb81b5eed4")


def test_log_entries_of_clearing_names(db):
    before = count(
        db,
        "SELECT count(*) FROM admin_action WHERE action IN"
        " ('clear_brand_name', 'withdraw_brand_name_clearance')",
    )
    admin = create_account(db, "admin")
    db.execute(
        text(
            "INSERT INTO admin_action (admin_account_id, action, note)"
            " VALUES (:a, 'clear_brand_name', 'checked')"
        ),
        {"a": admin.id},
    )

    assert f"{before + 1} admin log entries record clearing" in refusal(
        db, "82bb81b5eed4"
    )


def test_accounts_asked_to_be_deleted(db):
    before = count(
        db, "SELECT count(*) FROM account WHERE deletion_requested_at IS NOT NULL"
    )
    account = create_account(db, "creator")
    db.execute(
        text(
            "UPDATE account SET deletion_requested_at = now(),"
            " deletion_takes_effect_at = now() + interval '30 days' WHERE id = :a"
        ),
        {"a": account.id},
    )

    assert f"{before + 1} accounts have asked to be deleted" in refusal(
        db, "b7e026caa4a9"
    )


def test_counter_offers(client, db, clock):
    before = count(db, "SELECT count(*) FROM quote_offer")
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    campaign_id = client.post(
        "/api/v1/campaigns",
        json={
            "title": "Pongal sweets launch",
            "description": "Three reels featuring our new sweet box.",
            "campaign_type": "paid",
            "budget_min_paise": 500_000,
            "budget_max_paise": 1_500_000,
            "cities": ["Madurai"],
            "niches": ["food"],
            "deliverables": "3 Instagram reels",
        },
        headers=brand.headers,
    ).json()["id"]
    client.post(f"/api/v1/campaigns/{campaign_id}/publish", headers=brand.headers)
    application_id = client.post(
        f"/api/v1/campaigns/{campaign_id}/applications",
        json={"pitch": "I run a Madurai street-food page with 12,000 followers."},
        headers=creator.headers,
    ).json()["id"]
    offered = client.post(
        f"/api/v1/applications/{application_id}/offers",
        json={"amount_paise": 600_000},
        headers=brand.headers,
    )
    assert offered.status_code == 201, offered.text

    assert f"{before + 1} quote offers exist" in refusal(db, "8b6662af4839")


def test_numbers_holding_both_sides(db):
    before = count(
        db,
        "SELECT count(*) FROM (SELECT phone FROM account WHERE phone IS NOT NULL"
        " GROUP BY phone HAVING count(*) > 1) AS shared",
    )
    brand = create_account(db, "brand")
    create_account(db, "creator", phone=brand.phone)

    assert f"{before + 1} phone numbers hold both" in refusal(db, "3cab62503c56")


def test_memos_sealed_with_their_deliverables(client, db, clock):
    from tests.modules.deal_memo.test_memo_deliverables_api import (
        accepted_application,
        draft,
    )

    before = count(db, "SELECT count(*) FROM deal_memo WHERE terms_version = 2")
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    memo = draft(client, brand, accepted_application(client, brand, creator))
    # New memos are version 3 since item 27; this migration guards version 2.
    db.execute(
        text("UPDATE deal_memo SET terms_version = 2 WHERE id = :m"), {"m": memo["id"]}
    )

    assert f"{before + 1} memos carry terms version 2" in refusal(db, "413468ae18cf")


def test_deal_notes(client, db, clock):
    from tests.modules.deal_memo.test_deal_notes_api import sent_memo, write

    before = count(db, "SELECT count(*) FROM deal_note")
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    memo_id = sent_memo(client, brand, creator)
    assert write(client, brand, memo_id).status_code == 201

    assert f"{before + 1} deal notes" in refusal(db, "a9188046bec4")


def test_saved_creator_lists(client, db, clock):
    before = count(db, "SELECT count(*) FROM creator_list")
    brand = brand_user(db, clock)
    made = client.post(
        "/api/v1/creator-lists", json={"name": "Madurai food"}, headers=brand.headers
    )
    assert made.status_code == 201, made.text

    assert f"{before + 1} creator lists exist" in refusal(db, "3c527a80ee4e")


def test_campaign_alerts(client, db, clock):
    before = count(db, "SELECT count(*) FROM campaign_alert")
    creator = creator_user(db, clock)
    made = client.post(
        "/api/v1/me/campaign-alerts", json={"niche": "food"}, headers=creator.headers
    )
    assert made.status_code == 201, made.text

    assert f"{before + 1} campaign alerts exist" in refusal(db, "d78ed34127dd")


def test_barter_shipments(client, db, clock):
    from tests.modules.deal_memo.test_barter_shipment_api import barter_memo, shipped

    before = count(db, "SELECT count(*) FROM barter_shipment")
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    shipped(client, brand, barter_memo(client, brand, creator))

    assert f"{before + 1} barter shipments" in refusal(db, "b7c240ab2d4b")


def test_connected_accounts(db):
    before = count(db, "SELECT count(*) FROM platform_deletion_request")
    db.execute(
        text(
            "INSERT INTO platform_deletion_request (platform, confirmation_code, removed,"
            " received_at) VALUES ('instagram', :code, 0, now())"
        ),
        {"code": f"code{uuid.uuid4().hex[:20]}"},
    )

    assert f"{before + 1} platform deletion requests" in refusal(db, "3734d5492968")


def test_deal_feedback(client, db, clock):
    from tests.deal_flow import accepted_memo, finish_deal

    before = count(db, "SELECT count(*) FROM deal_feedback")
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    memo_id = accepted_memo(client, brand, creator)
    finish_deal(client, brand, creator, memo_id)
    given = client.post(
        f"/api/v1/deal-memos/{memo_id}/feedback",
        json={"brief": 5, "reliability": 5, "easy": 5},
        headers=brand.headers,
    )
    assert given.status_code == 201, given.text

    assert f"{before + 1} deal feedback answers" in refusal(db, "a2a642dc46be")


def test_agent_tokens(db, clock):
    from app.modules.auth import agent_tokens
    from app.modules.auth.models.account import Account

    before = count(db, "SELECT count(*) FROM agent_token")
    account = db.get_one(Account, creator_user(db, clock).account_id)
    agent_tokens.add(
        db, account, "Claude", ["deals:read"], clock.now + timedelta(days=30), clock.now
    )
    db.flush()

    assert f"{before + 1} assistant tokens exist" in refusal(db, "2de4ccbd813c")


def test_drafts_and_terms_version_three(client, db, clock):
    from tests.modules.deal_memo.test_memo_deliverables_api import (
        accepted_application,
        draft,
    )

    before = count(db, "SELECT count(*) FROM deal_memo WHERE terms_version = 3")
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    draft(client, brand, accepted_application(client, brand, creator))

    assert f"{before + 1} memos sealed with terms version 3" in refusal(
        db, "bbddb2e7bb0d"
    )


def test_images_on_drafts(client, db, clock):
    from app.modules.deal_memo.draft_models import ContentDraft

    before = count(db, "SELECT count(*) FROM proof_file WHERE draft_id IS NOT NULL")
    creator = creator_user(db, clock)
    memo_id = accepted_memo(client, brand_user(db, clock), creator, draft_review=True)
    draft = ContentDraft(deal_memo_id=uuid.UUID(memo_id), round=1, body="The caption.")
    db.add(draft)
    db.flush()
    db.execute(
        text(
            "INSERT INTO proof_file (deal_memo_id, uploader_account_id, storage_key,"
            " content_type, size_bytes, sha256, status, purpose, draft_id, position,"
            " attached_at) VALUES (:m, :a, 'proof-files/test', 'image/png', 1,"
            " repeat('a', 64), 'attached', 'draft', :d, 0, now())"
        ),
        {"m": memo_id, "a": creator.account_id, "d": draft.id},
    )

    assert f"{before + 1} files are on drafts" in refusal(db, "2d1e67a96a45")


def test_draft_image_cleanings_on_the_deal_record(client, db, clock):
    kind = "draft_file_cleaned"
    before = count(db, f"SELECT count(*) FROM deal_record_entry WHERE kind = '{kind}'")  # noqa: S608 - a fixed kind
    memo_id = accepted_memo(client, brand_user(db, clock), creator_user(db, clock))
    memo = db.get(DealMemo, uuid.UUID(memo_id))
    assert memo is not None
    record_service.append(db, memo, kind=kind, actor_role="system", now=clock.now)
    db.flush()

    assert f"{before + 1} draft file cleanings are sealed" in refusal(db, "2d1e67a96a45")


def test_uploads_waiting_for_a_draft(client, db, clock):
    """Without `purpose`, an upload made for a draft could become proof."""
    before = count(db, "SELECT count(*) FROM proof_file WHERE purpose = 'draft'")
    creator = creator_user(db, clock)
    memo_id = accepted_memo(client, brand_user(db, clock), creator, draft_review=True)
    db.execute(
        text(
            "INSERT INTO proof_file (deal_memo_id, uploader_account_id, storage_key,"
            " content_type, size_bytes, sha256, purpose)"
            " VALUES (:m, :a, 'proof-files/waiting', 'image/png', 1, repeat('a', 64),"
            " 'draft')"
        ),
        {"m": memo_id, "a": creator.account_id},
    )

    assert f"{before + 1} uploads were made for drafts" in refusal(db, "2d1e67a96a45")


def test_brand_teams(db, clock):
    from app.modules.auth.models.brand import Brand
    from app.modules.auth.models.brand_team import BrandMember

    owner, member = brand_user(db, clock), brand_user(db, clock)
    brand = db.query(Brand).filter_by(account_id=owner.account_id).one()
    before = count(db, "SELECT count(*) FROM brand_member")
    db.add(
        BrandMember(
            brand_id=brand.id,
            account_id=member.account_id,
            role="campaigns",
            first_name="Ravi",
            created_at=clock.now,
            updated_at=clock.now,
        )
    )
    db.flush()

    assert f"{before + 1} team memberships" in refusal(db, "6de6ca38de81")


def test_brand_handovers(db, clock):
    from app.modules.auth.models.brand import Brand
    from app.modules.auth.models.brand_team import BrandHandover

    owner = brand_user(db, clock)
    brand = db.query(Brand).filter_by(account_id=owner.account_id).one()
    before = count(db, "SELECT count(*) FROM brand_handover")
    db.add(
        BrandHandover(
            brand_id=brand.id,
            former_owner_account_id=owner.account_id,
            created_at=clock.now,
            updated_at=clock.now,
        )
    )
    db.flush()

    assert f"{before + 1} brand hand-overs" in refusal(db, "3c9e5a71d0b8")


def test_brand_handover_offers(db, clock):
    from app.modules.auth.models.brand import Brand
    from app.modules.auth.models.brand_team import BrandHandoverOffer, BrandMember

    owner, taker = brand_user(db, clock), brand_user(db, clock)
    brand = db.query(Brand).filter_by(account_id=owner.account_id).one()
    before = count(db, "SELECT count(*) FROM brand_handover_offer")
    times = {"created_at": clock.now, "updated_at": clock.now}
    member = BrandMember(
        brand_id=brand.id,
        account_id=taker.account_id,
        role="admin",
        first_name="Kavi",
        **times,
    )
    db.add(member)
    db.flush()
    db.add(
        BrandHandoverOffer(
            brand_id=brand.id,
            member_id=member.id,
            offered_by_account_id=owner.account_id,
            first_name="Adhi",
            expires_at=clock.now + timedelta(days=7),
            **times,
        )
    )
    db.flush()

    assert f"{before + 1} offers to hand" in refusal(db, "a4d2c8f70e13")


def test_brand_changed_hands_notices(db, clock):
    from app.modules.notifications.models import Notification

    creator = creator_user(db, clock)
    before = count(
        db,
        "SELECT count(*) FROM notification WHERE notification_type = 'brand_changed_hands'",
    )
    db.add(
        Notification(
            account_id=creator.account_id,
            notification_type="brand_changed_hands",
            details={"brand_name": "Acme"},
            created_at=clock.now,
            updated_at=clock.now,
        )
    )
    db.flush()

    assert f"{before + 1} creators were told" in refusal(db, "7ac9c63d532e")


def test_published_rate_reports(db):
    before = count(
        db, "SELECT count(*) FROM city_rate_report WHERE published_at IS NOT NULL"
    )
    admin = create_account(db, "admin")
    db.execute(
        text(
            "INSERT INTO city_rate_report (quarter, method_version, body, body_sha256,"
            " built_at, published_at, published_by_account_id)"
            " VALUES ('1001-Q1', 1, '{}'::jsonb, repeat('a', 64), now(), now(), :a)"
        ),
        {"a": admin.id},
    )

    assert f"{before + 1} quarterly rate reports are published" in refusal(
        db, "c84a7e2d5b19"
    )


@pytest.mark.parametrize(
    "action",
    [
        "publish_rate_report",
        "withdraw_rate_report",
        # An admin's read and a rebuild are in the log too (D-201): the
        # narrower list of actions could not hold them either.
        "view_rate_report",
        "rebuild_rate_report",
    ],
)
def test_log_entries_of_publishing_rate_reports(db, action):
    before = count(
        db,
        "SELECT count(*) FROM admin_action WHERE action IN"
        " ('publish_rate_report', 'withdraw_rate_report',"
        " 'view_rate_report', 'rebuild_rate_report')",
    )
    admin = create_account(db, "admin")
    db.execute(
        text(
            "INSERT INTO admin_action (admin_account_id, action, note)"
            " VALUES (:a, :action, 'checked')"
        ),
        {"a": admin.id, "action": action},
    )

    assert f"{before + 1} admin log entries record publishing" in refusal(
        db, "c84a7e2d5b19"
    )


DIRECT_OFFERS = "35180212908a"


def test_direct_offers(db, clock):
    from tests.modules.deal_memo.test_direct_offer_model import insert

    creator = creator_user(db, clock)
    creator_id = db.execute(
        text("SELECT id FROM creator WHERE account_id = :a"), {"a": creator.account_id}
    ).scalar_one()
    before = count(db, "SELECT count(*) FROM direct_offer")
    insert(db, creator_id)

    assert f"{before + 1} direct offers" in refusal(db, DIRECT_OFFERS)


def test_direct_campaigns_and_applications(db, clock):
    from app.modules.campaigns.models import Application
    from tests.factories import build_campaign

    creator = creator_user(db, clock)
    creator_id = db.execute(
        text("SELECT id FROM creator WHERE account_id = :a"), {"a": creator.account_id}
    ).scalar_one()
    campaigns = count(db, "SELECT count(*) FROM campaign WHERE campaign_type = 'direct'")
    applications = count(db, "SELECT count(*) FROM application WHERE origin = 'direct'")
    campaign = build_campaign(
        db,
        campaign_type="direct",
        status="closed",
        budget_min_paise=None,
        budget_max_paise=None,
    )
    db.add(campaign)
    db.flush()
    db.add(
        Application(
            campaign_id=campaign.id,
            creator_id=creator_id,
            origin="direct",
            status="accepted",
            status_changed_at=clock.now,
            created_at=clock.now,
            updated_at=clock.now,
        )
    )
    db.flush()

    refused = refusal(db, DIRECT_OFFERS)
    assert f"{campaigns + 1} direct campaigns" in refused
    assert f"{applications + 1} direct applications" in refused


@pytest.mark.parametrize("kind", ["direct_offer_proposed", "direct_offer_accepted"])
def test_sealed_direct_entries(client, db, clock, kind):
    before = count(
        db,
        "SELECT count(*) FROM deal_record_entry"
        " WHERE kind IN ('direct_offer_proposed', 'direct_offer_accepted')",
    )
    memo_id = accepted_memo(client, brand_user(db, clock), creator_user(db, clock))
    memo = db.get(DealMemo, uuid.UUID(memo_id))
    assert memo is not None
    record_service.append(db, memo, kind=kind, actor_role="system", now=clock.now)
    db.flush()

    assert f"{before + 1} sealed direct entries" in refusal(db, DIRECT_OFFERS)


def test_a_payment_the_creator_says_never_arrived(client, db, clock):
    answers = count(
        db, "SELECT count(*) FROM payment_status WHERE not_received_at IS NOT NULL"
    )
    sealed = count(
        db,
        "SELECT count(*) FROM deal_record_entry WHERE kind IN"
        " ('payment_not_received', 'payment_not_received_withdrawn')",
    )
    memo_id = accepted_memo(client, brand_user(db, clock), creator_user(db, clock))
    memo = db.get(DealMemo, uuid.UUID(memo_id))
    assert memo is not None
    db.add(
        PaymentStatus(
            deal_memo_id=memo.id,
            amount_paise=800_000,
            due_on=clock.now.date(),
            method="cash",
            reference="cash",
            marked_paid_at=clock.now,
            not_received_at=clock.now,
        )
    )
    record_service.append(
        db, memo, kind="payment_not_received", actor_role="creator", now=clock.now
    )
    db.flush()

    refused = refusal(db, "7d1b6f0c2e94")
    assert f"{answers + 1} payments a creator says never arrived" in refused
    assert f"{sealed + 1} sealed entries" in refused


@pytest.mark.parametrize("held", ["the creator's", "the brand's"])
def test_an_answer_about_less_arriving(client, db, clock, held):
    answers = count(
        db,
        "SELECT count(*) FROM payment_status"
        " WHERE received_less_at IS NOT NULL OR brand_answer IS NOT NULL",
    )
    sealed = count(
        db,
        "SELECT count(*) FROM deal_record_entry WHERE kind IN"
        " ('payment_received_less', 'payment_received_less_withdrawn',"
        " 'payment_less_answered', 'payment_confirmation_withdrawn')",
    )
    memo_id = accepted_memo(client, brand_user(db, clock), creator_user(db, clock))
    memo = db.get(DealMemo, uuid.UUID(memo_id))
    assert memo is not None
    payment = PaymentStatus(
        deal_memo_id=memo.id,
        amount_paise=800_000,
        due_on=clock.now.date(),
        method="cash",
        reference="cash",
        marked_paid_at=clock.now,
    )
    if held == "the creator's":
        payment.received_less_paise, payment.received_less_at = 700_000, clock.now
        kind, role = "payment_received_less", "creator"
    else:
        payment.brand_answer, payment.brand_answered_at = "paid_in_full", clock.now
        kind, role = "payment_less_answered", "brand"
    db.add(payment)
    record_service.append(db, memo, kind=kind, actor_role=role, now=clock.now)
    db.flush()

    refused = refusal(db, "5e9c1a7d30b4")
    assert f"{answers + 1} payments with an answer about less" in refused
    assert f"{sealed + 1} sealed" in refused


def test_sign_ins_that_may_be_a_strangers(db):
    account = create_account(db, "creator")
    db.flush()
    before = count(db, "SELECT count(*) FROM account_return WHERE closed_at IS NULL")
    db.execute(
        text(
            "INSERT INTO account_return (account_id, trigger, band, opened_at, "
            "last_code_login_before) VALUES (:account_id, "
            "'code_gap', 'stranger_possible', now(), now() - interval '100 days')"
        ),
        {"account_id": account.id},
    )

    assert f"{before + 1} open account return(s) or limited session(s) exist" in refusal(
        db, "ca39bd0286c5"
    )


def test_passkeys_a_reset_switched_off(db):
    """Without the column each would sign in again."""
    account = create_account(db, "creator")
    db.flush()
    before = count(db, "SELECT count(*) FROM passkey WHERE disabled_at IS NOT NULL")
    db.execute(
        text(
            "INSERT INTO passkey (account_id, credential_id, public_key, sign_count, "
            "aaguid, backup_eligible, backup_state, name, disabled_at) VALUES "
            "(:account_id, :key, 'k', 0, gen_random_uuid(), false, false, 'Phone', now())"
        ),
        {"account_id": account.id, "key": account.id.bytes},
    )

    assert f"{before + 1} passkey(s) a reset switched off" in refusal(db, "ca39bd0286c5")


def test_recovery_codes_that_still_work(db):
    """Without them their owner could be locked out."""
    account = create_account(db, "creator")
    db.flush()
    before = count(db, "SELECT count(*) FROM recovery_code WHERE used_at IS NULL")
    db.execute(
        text(
            "INSERT INTO recovery_code (account_id, code_hash) VALUES (:account_id, :code)"
        ),
        {"account_id": account.id, "code": "0f" * 32},
    )

    assert f"{before + 1} recovery code(s) still work" in refusal(db, "e5b1c7d3a940")


def test_phone_changes_still_waiting(db):
    """Without how each was proved, one could take the wrong account along."""
    account = create_account(db, "creator")
    before = count(db, "SELECT count(*) FROM account_phone_change")
    db.execute(
        text(
            "INSERT INTO account_phone_change (account_id, role, proved_by, new_phone, "
            "requested_at, takes_effect_at) VALUES (:account_id, 'creator', 'code', "
            "'+919812345670', now(), now() + interval '72 hours')"
        ),
        {"account_id": account.id},
    )

    assert f"{before + 1} phone change(s) still waiting" in refusal(db, "b7e40c92d1f6")


@pytest.mark.parametrize("held", ["a correction", "its sealed entry"])
def test_corrected_payment_references(client, db, clock, held):
    corrected = count(db, "SELECT count(*) FROM payment_reference_correction")
    sealed = count(
        db,
        "SELECT count(*) FROM deal_record_entry"
        " WHERE kind = 'payment_reference_corrected'",
    )
    memo_id = accepted_memo(client, brand_user(db, clock), creator_user(db, clock))
    memo = db.get(DealMemo, uuid.UUID(memo_id))
    assert memo is not None
    if held == "a correction":
        payment = PaymentStatus(
            deal_memo_id=memo.id, amount_paise=800_000, due_on=clock.now.date()
        )
        db.add(payment)
        db.flush()
        db.add(
            PaymentReferenceCorrection(
                payment_id=payment.id,
                number=1,
                part="payment",
                previous_method="cash",
                previous_reference="cash",
                corrected_at=clock.now,
            )
        )
        corrected += 1
    else:
        record_service.append(
            db,
            memo,
            kind="payment_reference_corrected",
            actor_role="brand",
            now=clock.now,
        )
        sealed += 1
    db.flush()

    refused = refusal(db, "d7a3c5e9f012")
    assert f"{corrected} corrected payment references, and {sealed} sealed" in refused


@pytest.mark.parametrize("held", ["an answer", "its sealed entry"])
def test_money_a_brand_sent_again(client, db, clock, held):
    answers = count(db, "SELECT count(*) FROM payment_sent_again")
    sealed = count(
        db,
        "SELECT count(*) FROM deal_record_entry WHERE kind IN ('payment_sent_again',"
        " 'payment_received_twice', 'payment_received_twice_withdrawn')",
    )
    memo_id = accepted_memo(client, brand_user(db, clock), creator_user(db, clock))
    memo = db.get(DealMemo, uuid.UUID(memo_id))
    assert memo is not None
    if held == "an answer":
        payment = PaymentStatus(
            deal_memo_id=memo.id, amount_paise=800_000, due_on=clock.now.date()
        )
        db.add(payment)
        db.flush()
        db.add(
            PaymentSentAgain(
                payment_id=payment.id,
                number=1,
                answer="bank_says_arrived",
                answered_at=clock.now,
            )
        )
        answers += 1
    else:
        record_service.append(
            db, memo, kind="payment_received_twice", actor_role="creator", now=clock.now
        )
        sealed += 1
    db.flush()

    refused = refusal(db, "b3f8a1c6d290")
    assert f"{answers} answers to a payment that never came, and {sealed}" in refused


def test_a_payment_both_sides_have_disputed(client, db, clock):
    before = count(
        db,
        "SELECT count(*) FROM (SELECT 1 FROM dispute"
        " GROUP BY payment_status_id HAVING count(*) > 1) AS two",
    )
    memo_id = accepted_memo(client, brand_user(db, clock), creator_user(db, clock))
    payment = PaymentStatus(
        deal_memo_id=uuid.UUID(memo_id), amount_paise=800_000, due_on=clock.now.date()
    )
    db.add(payment)
    db.flush()
    for side in ("brand", "creator"):
        db.add(
            Dispute(
                payment_status_id=payment.id,
                opened_by=side,
                reason="The work and the money do not match.",
                response_due_on=clock.now.date(),
            )
        )
    db.flush()

    assert f"{before + 1} payment(s) have a dispute from each side" in refusal(
        db, "f6c1a9d4e257"
    )


def test_two_kinds_of_open_report_about_one_item(db):
    reporter, subject = create_account(db, "creator"), uuid.uuid4()
    for category in ("non_payment", "intimate_content"):
        db.add(
            Report(
                reporter_account_id=reporter.id,
                subject_kind="brand",
                subject_id=subject,
                category=category,
                status="open",
                created_at=FIXED_NOW,
                due_at=FIXED_NOW + timedelta(hours=2),
            )
        )
    db.flush()

    assert "1 item(s) have two open reports by one person" in refusal(db, "a7d2c95e1b48")


def test_a_deal_cancelled_while_its_creator_was_suspended(client, db, clock):
    before = count(db, "SELECT count(*) FROM deal_memo WHERE cancelled_while_suspended")
    memo_id = accepted_memo(client, brand_user(db, clock), creator_user(db, clock))
    db.execute(
        text(
            "UPDATE deal_memo SET status = 'cancelled', cancelled_at = now(),"
            " cancellation_kind = 'cancelled_by_brand', cancelled_while_suspended = true"
            " WHERE id = :id"
        ),
        {"id": memo_id},
    )

    assert f"{before + 1} deal(s) were cancelled while" in refusal(db, "e7b2d9c4a610")


@pytest.mark.parametrize("ended", ["NULL", "'withdrawn_early'", "'cancelled_by_creator'"])
def test_only_a_brands_cancellation_can_say_so(client, db, clock, ended):
    memo_id = accepted_memo(client, brand_user(db, clock), creator_user(db, clock))
    status = "accepted" if ended == "NULL" else "cancelled"

    with pytest.raises(IntegrityError, match="suspended_only_if_brand_cancelled"):
        db.execute(
            text(
                f"UPDATE deal_memo SET status = '{status}', cancellation_kind = {ended},"  # noqa: S608
                " cancelled_while_suspended = true WHERE id = :id"
            ),
            {"id": memo_id},
        )
