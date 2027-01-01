"""What happens to every table when an account is deleted (item 6, D-122).

Every table the app has is in exactly one place below, and
tests/modules/me/test_account_deletion_registry.py fails when one is in
none, or two. So a new table cannot hold personal data that deletion
quietly forgets:

- ERASED: the account's rows are deleted, each by the module that owns it;
- EMPTIED: the row stays, because deals point at it, emptied of whatever
  identifies the person (`auth.erasure`);
- HELD: kept, because a law may require it, under a retention kind whose
  period is a setting left unset until the validation pack gives it
  (constraint 6). Unset means kept, as the law may require; deleting each
  kind once its period ends is a later item. Four kinds (the deal record,
  disputes, takedowns, the admin log) hold tables the monthly restore test
  counts on nobody deleting from (D-206 D1: the sealed tables and
  `takedown`, `app/db/copy_checks.py`'s NEVER_DELETED), so a purge of them
  must change D1 in the same change; tests/test_restore_check.py fails
  while one of their settings is read outside config, this file and the
  deletion page's router;
- NOT_PERSONAL: holds nothing about a person who uses the product. One
  table names one of our staff: `city_rate_report` keeps the account id of
  the admin who published each report, kept for ever with the published
  report, as the seal keeps the report itself; it holds nothing about anyone
  else.

The kinds and what they hold are also what the owner is shown before
asking (`GET /api/v1/me/deletion`), so nobody is told "everything goes".
"""

from dataclasses import dataclass

from app.core.config import Settings, settings

ERASED: frozenset[str] = frozenset(
    {
        # auth (auth.erasure)
        "auth_session",
        "account_return",
        "account_return_alert",
        "agent_token",
        "device_token",
        "push_subscription",
        "passkey",
        "passkey_challenge",
        "passkey_reset",
        "recovery_code",
        "step_up_challenge",
        "otp_challenge",
        "account_phone_change",
        "totp_factor",
        "account_attribution",
        "invite_code",
        # Teams (D-148): a person's memberships; an owner's team and invites.
        "brand_member",
        "brand_invite",
        # The hand-overs a person made (item 160).
        "brand_handover",
        "brand_handover_offer",
        # notifications
        "notification",
        "notification_delivery",
        "notification_preference",
        # safety
        "account_block",
        # payment_status
        "creator_upi",
        "creator_upi_change",
        # profiles
        "creator_channel",
        "creator_package",
        "brand_domain",
        "connected_account",
        "connection_attempt",
        # campaigns
        "campaign_alert",
        "campaign_brief_draft",
        # deal_memo (direct_offer_service.erase_for_creator): when each code
        # was asked at a creator's links (D-235), also those of offers kept
        # as deals.
        "direct_offer_code",
        # matching
        "creator_embedding",
        "creator_list",
        "creator_list_entry",
        # me
        "data_export",
    }
)

EMPTIED: frozenset[str] = frozenset({"account", "brand", "creator"})


@dataclass(frozen=True)
class KeptKind:
    """One kind of record kept after deletion, and the setting for how long."""

    kind: str
    tables: frozenset[str]
    setting: str
    what: str

    def kept_for_days(self, values: Settings = settings) -> int | None:
        """The period in days, or None: kept, as the law may require."""
        days: int | None = getattr(values, self.setting)
        return days


KEPT: tuple[KeptKind, ...] = (
    KeptKind(
        kind="deal_record",
        tables=frozenset(
            {
                "campaign",
                # The deliverables as a list (item 26), each the brief's or
                # the terms' own lines.
                "campaign_deliverable",
                "memo_deliverable",
                # Notes written on a deal (item 17), sealed onto its record.
                "deal_note",
                # A barter deal's shipment (item 68), sealed onto its record.
                "barter_shipment",
                # Each side's feedback on a finished deal (item 77), sealed.
                "deal_feedback",
                # Drafts shown before posting, and each answer (item 27).
                "content_draft",
                "application",
                # Counter-offers on a quote (item 44): the negotiation both
                # sides keep a record of.
                "quote_offer",
                "deal_memo",
                # Direct offers that became deals (D-189), their number and
                # name already erased; those that never did are erased.
                "direct_offer",
                "deliverable_proof",
                "deal_record_entry",
            }
        ),
        setting="retention_deal_record_days",
        what=(
            "Your deals as the other side agreed them: campaigns, "
            "applications and the offers on them, direct offers that became "
            "deals, memos, proof links and the "
            "sealed record of each. "
            "The other side keeps their own record of the deal, with you "
            "shown as someone who left."
        ),
    ),
    KeptKind(
        kind="payment_record",
        tables=frozenset(
            {"payment_status", "payment_reference_correction", "payment_sent_again"}
        ),
        setting="retention_payment_record_days",
        what=(
            "Whether and when each deal was paid, and how much: the record "
            "tax law may ask about. Never a UPI ID, which is erased."
        ),
    ),
    KeptKind(
        kind="dispute",
        tables=frozenset({"dispute", "dispute_event"}),
        setting="retention_dispute_days",
        what="Payment disputes about your deals, with both sides' accounts.",
    ),
    KeptKind(
        kind="proof_file",
        tables=frozenset({"proof_file", "proof_file_reading"}),
        setting="retention_proof_file_days",
        what=(
            "Screenshots sent as proof of work, and what was read from them; and "
            "images shown with drafts before posting, kept with their draft."
        ),
    ),
    KeptKind(
        kind="report",
        tables=frozenset({"report"}),
        setting="retention_report_days",
        what="Reports you made, or that were made about you, and how they ended.",
    ),
    KeptKind(
        kind="takedown",
        tables=frozenset({"takedown"}),
        setting="retention_takedown_days",
        what=(
            "Anything withheld on a legal order, kept at least 180 days as "
            "the IT Rules require."
        ),
    ),
    KeptKind(
        kind="admin_log",
        tables=frozenset({"admin_action"}),
        setting="retention_admin_log_days",
        what="Our staff's log of what they did, and when they looked at your account.",
    ),
)

HELD: frozenset[str] = frozenset().union(*(kind.tables for kind in KEPT))

NOT_PERSONAL: dict[str, str] = {
    "platform_deletion_request": "A deletion Meta asked for: its code, when, and a count",
    "campaign_alert_send": "Whether a campaign's alerts were sent, and to how many",
    "campaign_embedding": "Numbers worked out from a campaign's brief, not a person",
    "deal_record_checkpoint": "One fingerprint a day over every deal, and a count",
    "deal_record_timestamp": "Timestamp authorities' signatures over a checkpoint",
    "city_rate_report": (
        "A quarter's figures across many creators, naming none of them; each "
        "row names the admin who published it"
    ),
}
