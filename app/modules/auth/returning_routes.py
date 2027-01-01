"""What an untrusted session may do and see, route by route (AU1).

A phone number that changes hands can sign a stranger into the owner's
account. AU1 starts such a sign-in untrusted, and this table is the contract
for what that session meets on every route the app serves: one class for each
write and each authenticated read, kept as plain data so a change to it is a
visible decision in review, never a line buried in a handler.

`return_service.ensure_route_open` reads this table on every request by a
limited session, and refuses the classes whose own filter is not built yet.
Each entry is a method and the route's path template, read from the route
that matched, as `auth.brand_acts` keys its routes, so no id in a path can
make one route pass for another.

`tests/modules/auth/test_returning_routes.py` proves the table and the app
agree: every authenticated route is listed, every entry is a real route,
every public write is listed as not guarded, nothing reads the bearer token
outside the one check, and the totals per class are pinned.
"""

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final

Route = tuple[str, str]


class ReturnClass(StrEnum):
    """How a route treats an untrusted session (AU1 sections 5.3 and 5.4)."""

    # Writes.
    ALLOWED = "allowed"
    # Allowed; the other side of the deal sees that the sign-in is unconfirmed
    # (`deal_memo.deal_badge`).
    ALLOWED_BADGE = "allowed+badge"
    # Allowed, but reaches only what a return-era session created.
    SCOPED = "scoped"
    # Refused until trusted; lifts at day 30 only in band stranger_unlawful,
    # and only when no live pre-return session is unacknowledged.
    HELD = "held"
    # Refused until trusted, never lifted by time. Also a read that is refused.
    PROOF_ONLY = "proof_only"
    # Admin routes: an admin never enters a return (D-105).
    EXEMPT = "exempt"
    # Not guarded: no signed-in account.
    PUBLIC = "public"
    # A sign-in: decides the new session's trust.
    TRIGGER = "trigger"
    # Token refresh: the trust is carried through rotation.
    CARRY = "carry"
    # Reads.
    # Objects whose parent began before the return are hidden.
    SEALED = "sealed"
    # An open deal begun before the return shows only its one card.
    MINIMAL = "minimal"
    # Public by design: answered as to anyone.
    OPEN = "open"


R = ReturnClass

WRITE_CLASSES: Final[frozenset[ReturnClass]] = frozenset(
    {
        R.ALLOWED,
        R.ALLOWED_BADGE,
        R.SCOPED,
        R.HELD,
        R.PROOF_ONLY,
        R.EXEMPT,
        R.PUBLIC,
        R.TRIGGER,
        R.CARRY,
    }
)
READ_CLASSES: Final[frozenset[ReturnClass]] = frozenset(
    {R.SEALED, R.MINIMAL, R.OPEN, R.EXEMPT, R.PROOF_ONLY, R.SCOPED}
)
# Writes no account signs in for: they are not guarded by a session's trust.
UNGUARDED: Final[frozenset[ReturnClass]] = frozenset({R.PUBLIC, R.TRIGGER, R.CARRY})

# Every write route the app serves (AU1 appendix A and the two
# proofs, 140 routes).
WRITE_ROUTES: Final[Mapping[Route, ReturnClass]] = MappingProxyType(
    {
        ("POST", "/api/v1/admin/accounts/{account_id}/restore"): R.EXEMPT,
        ("POST", "/api/v1/admin/accounts/{account_id}/suspend"): R.EXEMPT,
        ("POST", "/api/v1/admin/brands/{brand_id}/name-clearance"): R.EXEMPT,
        ("POST", "/api/v1/admin/brands/{brand_id}/name-clearance/withdraw"): R.EXEMPT,
        ("POST", "/api/v1/admin/rate-reports/{quarter}/publish"): R.EXEMPT,
        ("POST", "/api/v1/admin/rate-reports/{quarter}/rebuild"): R.EXEMPT,
        ("POST", "/api/v1/admin/rate-reports/{quarter}/withdraw"): R.EXEMPT,
        ("POST", "/api/v1/admin/reports/{report_id}/resolve"): R.EXEMPT,
        ("POST", "/api/v1/admin/takedowns"): R.EXEMPT,
        ("POST", "/api/v1/admin/takedowns/{takedown_id}/lift"): R.EXEMPT,
        ("POST", "/api/v1/applications/{application_id}/accept"): R.HELD,
        ("POST", "/api/v1/applications/{application_id}/accept-invitation"): R.HELD,
        ("POST", "/api/v1/applications/{application_id}/decline-invitation"): R.HELD,
        ("POST", "/api/v1/applications/{application_id}/offers"): R.HELD,
        ("DELETE", "/api/v1/applications/{application_id}/offers/{offer_id}"): R.HELD,
        (
            "POST",
            "/api/v1/applications/{application_id}/offers/{offer_id}/accept",
        ): R.HELD,
        (
            "POST",
            "/api/v1/applications/{application_id}/offers/{offer_id}/decline",
        ): R.HELD,
        ("POST", "/api/v1/applications/{application_id}/reject"): R.HELD,
        ("POST", "/api/v1/applications/{application_id}/shortlist"): R.HELD,
        ("POST", "/api/v1/applications/{application_id}/withdraw"): R.HELD,
        ("POST", "/api/v1/applications/{application_id}/withdraw-invitation"): R.HELD,
        ("POST", "/api/v1/auth/admin/login"): R.PUBLIC,
        ("POST", "/api/v1/auth/admin/second-factor"): R.PUBLIC,
        ("POST", "/api/v1/auth/direct-offer-link/accept"): R.TRIGGER,
        ("POST", "/api/v1/auth/direct-offer-link/code"): R.PUBLIC,
        ("POST", "/api/v1/auth/logout"): R.PUBLIC,
        ("POST", "/api/v1/auth/logout-all"): R.SCOPED,
        ("POST", "/api/v1/auth/otp/request"): R.PUBLIC,
        ("POST", "/api/v1/auth/otp/verify"): R.TRIGGER,
        ("POST", "/api/v1/auth/passkey-reset"): R.TRIGGER,
        ("POST", "/api/v1/auth/passkey/login"): R.TRIGGER,
        ("POST", "/api/v1/auth/passkey/options"): R.PUBLIC,
        ("POST", "/api/v1/auth/returns/lock"): R.PUBLIC,
        ("POST", "/api/v1/auth/refresh"): R.CARRY,
        ("PATCH", "/api/v1/brands/me"): R.HELD,
        ("POST", "/api/v1/brands/me"): R.HELD,
        ("DELETE", "/api/v1/brands/me/domain"): R.PROOF_ONLY,
        ("POST", "/api/v1/brands/me/domain"): R.PROOF_ONLY,
        ("POST", "/api/v1/brands/me/domain/check"): R.PROOF_ONLY,
        ("POST", "/api/v1/brands/me/payments/mark-paid"): R.PROOF_ONLY,
        ("POST", "/api/v1/brands/me/team/invites"): R.PROOF_ONLY,
        ("DELETE", "/api/v1/brands/me/team/invites/{invite_id}"): R.PROOF_ONLY,
        ("DELETE", "/api/v1/brands/me/team/members/{member_id}"): R.PROOF_ONLY,
        ("PATCH", "/api/v1/brands/me/team/members/{member_id}"): R.PROOF_ONLY,
        ("DELETE", "/api/v1/brands/me/team/ownership"): R.PROOF_ONLY,
        ("POST", "/api/v1/brands/me/team/ownership"): R.PROOF_ONLY,
        ("POST", "/api/v1/brief-drafts"): R.HELD,
        ("POST", "/api/v1/campaigns"): R.HELD,
        ("PATCH", "/api/v1/campaigns/{campaign_id}"): R.HELD,
        ("POST", "/api/v1/campaigns/{campaign_id}/applications"): R.HELD,
        ("POST", "/api/v1/campaigns/{campaign_id}/cancel"): R.HELD,
        ("POST", "/api/v1/campaigns/{campaign_id}/close"): R.HELD,
        ("POST", "/api/v1/campaigns/{campaign_id}/invitations"): R.HELD,
        ("POST", "/api/v1/campaigns/{campaign_id}/publish"): R.HELD,
        ("POST", "/api/v1/creator-lists"): R.HELD,
        ("DELETE", "/api/v1/creator-lists/{list_id}"): R.HELD,
        ("PATCH", "/api/v1/creator-lists/{list_id}"): R.HELD,
        ("DELETE", "/api/v1/creator-lists/{list_id}/creators/{creator_id}"): R.HELD,
        ("PUT", "/api/v1/creator-lists/{list_id}/creators/{creator_id}"): R.HELD,
        ("PATCH", "/api/v1/creators/me"): R.HELD,
        ("POST", "/api/v1/creators/me"): R.HELD,
        ("PUT", "/api/v1/creators/me/availability"): R.HELD,
        ("DELETE", "/api/v1/creators/me/channels/{platform}"): R.HELD,
        ("PUT", "/api/v1/creators/me/channels/{platform}"): R.HELD,
        ("DELETE", "/api/v1/creators/me/connections/{platform}"): R.PROOF_ONLY,
        ("POST", "/api/v1/creators/me/connections/{platform}/complete"): R.PROOF_ONLY,
        ("POST", "/api/v1/creators/me/connections/{platform}/start"): R.PROOF_ONLY,
        ("POST", "/api/v1/creators/me/packages"): R.HELD,
        ("DELETE", "/api/v1/creators/me/packages/{package_id}"): R.HELD,
        ("PATCH", "/api/v1/creators/me/packages/{package_id}"): R.HELD,
        ("POST", "/api/v1/creators/me/passport/publish"): R.PROOF_ONLY,
        ("POST", "/api/v1/creators/me/passport/unpublish"): R.HELD,
        ("POST", "/api/v1/creators/me/rate-card/publish"): R.PROOF_ONLY,
        ("POST", "/api/v1/creators/me/rate-card/unpublish"): R.HELD,
        ("DELETE", "/api/v1/creators/me/upi"): R.PROOF_ONLY,
        ("PUT", "/api/v1/creators/me/upi"): R.PROOF_ONLY,
        ("DELETE", "/api/v1/creators/me/upi/waiting"): R.PROOF_ONLY,
        ("POST", "/api/v1/deal-memos/for-application/{application_id}"): R.HELD,
        ("PATCH", "/api/v1/deal-memos/{memo_id}"): R.HELD,
        ("POST", "/api/v1/deal-memos/{memo_id}/accept"): R.PROOF_ONLY,
        ("POST", "/api/v1/deal-memos/{memo_id}/cancel"): R.HELD,
        ("POST", "/api/v1/deal-memos/{memo_id}/decline"): R.HELD,
        ("POST", "/api/v1/deal-memos/{memo_id}/drafts"): R.ALLOWED_BADGE,
        ("POST", "/api/v1/deal-memos/{memo_id}/drafts/uploads"): R.ALLOWED_BADGE,
        ("POST", "/api/v1/deal-memos/{memo_id}/drafts/{draft_id}/approve"): R.HELD,
        (
            "POST",
            "/api/v1/deal-memos/{memo_id}/drafts/{draft_id}/request-changes",
        ): R.HELD,
        ("POST", "/api/v1/deal-memos/{memo_id}/feedback"): R.HELD,
        ("POST", "/api/v1/deal-memos/{memo_id}/notes"): R.HELD,
        ("POST", "/api/v1/deal-memos/{memo_id}/payment/confirm"): R.PROOF_ONLY,
        ("DELETE", "/api/v1/deal-memos/{memo_id}/payment/not-received"): R.PROOF_ONLY,
        ("POST", "/api/v1/deal-memos/{memo_id}/payment/not-received"): R.PROOF_ONLY,
        ("DELETE", "/api/v1/deal-memos/{memo_id}/payment/confirm"): R.PROOF_ONLY,
        ("POST", "/api/v1/deal-memos/{memo_id}/payment/sent-again"): R.PROOF_ONLY,
        ("POST", "/api/v1/deal-memos/{memo_id}/payment/bank-says-arrived"): R.PROOF_ONLY,
        ("POST", "/api/v1/deal-memos/{memo_id}/payment/received-twice"): R.PROOF_ONLY,
        ("DELETE", "/api/v1/deal-memos/{memo_id}/payment/received-twice"): R.PROOF_ONLY,
        ("DELETE", "/api/v1/deal-memos/{memo_id}/payment/received-less"): R.PROOF_ONLY,
        ("POST", "/api/v1/deal-memos/{memo_id}/payment/received-less"): R.PROOF_ONLY,
        (
            "POST",
            "/api/v1/deal-memos/{memo_id}/payment/correct-reference",
        ): R.PROOF_ONLY,
        (
            "POST",
            "/api/v1/deal-memos/{memo_id}/payment/received-less/answer",
        ): R.PROOF_ONLY,
        ("POST", "/api/v1/deal-memos/{memo_id}/payment/dispute"): R.PROOF_ONLY,
        ("POST", "/api/v1/deal-memos/{memo_id}/payment/dispute/close"): R.PROOF_ONLY,
        ("POST", "/api/v1/deal-memos/{memo_id}/payment/dispute/entries"): R.PROOF_ONLY,
        ("POST", "/api/v1/deal-memos/{memo_id}/payment/mark-paid"): R.PROOF_ONLY,
        ("POST", "/api/v1/deal-memos/{memo_id}/proof"): R.ALLOWED_BADGE,
        ("POST", "/api/v1/deal-memos/{memo_id}/proof/uploads"): R.ALLOWED_BADGE,
        ("POST", "/api/v1/deal-memos/{memo_id}/proof/{proof_id}/approve"): R.HELD,
        (
            "POST",
            "/api/v1/deal-memos/{memo_id}/proof/{proof_id}/files/{file_id}/reading/mark",
        ): R.HELD,
        (
            "POST",
            "/api/v1/deal-memos/{memo_id}/proof/{proof_id}/request-revision",
        ): R.HELD,
        ("POST", "/api/v1/deal-memos/{memo_id}/repeat"): R.HELD,
        ("POST", "/api/v1/deal-memos/{memo_id}/request-change"): R.HELD,
        ("POST", "/api/v1/deal-memos/{memo_id}/send"): R.HELD,
        ("PUT", "/api/v1/deal-memos/{memo_id}/shipment"): R.PROOF_ONLY,
        ("POST", "/api/v1/deal-memos/{memo_id}/shipment/received"): R.PROOF_ONLY,
        ("POST", "/api/v1/deal-memos/{memo_id}/withdraw"): R.HELD,
        ("POST", "/api/v1/direct-offer-link/stop"): R.PUBLIC,
        ("POST", "/api/v1/direct-offers"): R.PROOF_ONLY,
        ("POST", "/api/v1/direct-offers/{direct_offer_id}/withdraw"): R.HELD,
        ("POST", "/api/v1/me/agent-tokens"): R.PROOF_ONLY,
        ("DELETE", "/api/v1/me/agent-tokens/{token_id}"): R.SCOPED,
        ("POST", "/api/v1/me/blocks"): R.HELD,
        ("DELETE", "/api/v1/me/blocks/{block_id}"): R.HELD,
        ("POST", "/api/v1/me/campaign-alerts"): R.ALLOWED,
        ("DELETE", "/api/v1/me/campaign-alerts/{alert_id}"): R.ALLOWED,
        ("DELETE", "/api/v1/me/deletion"): R.SCOPED,
        ("POST", "/api/v1/me/deletion"): R.PROOF_ONLY,
        # A browser alert carries the owner's news to whoever holds the screen.
        ("PUT", "/api/v1/me/alert-browsers"): R.PROOF_ONLY,
        ("DELETE", "/api/v1/me/alert-browsers/{browser_id}"): R.PROOF_ONLY,
        ("POST", "/api/v1/me/alerts/test"): R.PROOF_ONLY,
        ("PUT", "/api/v1/me/devices"): R.ALLOWED,
        ("DELETE", "/api/v1/me/devices/{device_id}"): R.SCOPED,
        ("POST", "/api/v1/me/exports"): R.PROOF_ONLY,
        ("POST", "/api/v1/me/exports/{export_id}/download"): R.PROOF_ONLY,
        ("PUT", "/api/v1/me/notification-preferences"): R.HELD,
        ("POST", "/api/v1/me/passkeys"): R.PROOF_ONLY,
        ("PUT", "/api/v1/me/passkeys/only"): R.PROOF_ONLY,
        ("POST", "/api/v1/me/passkeys/options"): R.PROOF_ONLY,
        ("DELETE", "/api/v1/me/passkeys/{passkey_id}"): R.PROOF_ONLY,
        ("PATCH", "/api/v1/me/passkeys/{passkey_id}"): R.SCOPED,
        ("DELETE", "/api/v1/me/phone-change"): R.SCOPED,
        ("POST", "/api/v1/me/phone-change"): R.PROOF_ONLY,
        ("POST", "/api/v1/me/phone-change/without-current-number"): R.PROOF_ONLY,
        ("DELETE", "/api/v1/me/sessions/{session_id}"): R.SCOPED,
        ("POST", "/api/v1/me/sessions/{session_id}/acknowledge"): R.PROOF_ONLY,
        # The limited sign-in's own proof; it reads nothing of the owner's but
        # the domain creators already see.
        ("POST", "/api/v1/me/returns/confirm/domain"): R.ALLOWED,
        ("POST", "/api/v1/me/returns/confirm/code"): R.ALLOWED,
        ("POST", "/api/v1/me/recovery-codes"): R.PROOF_ONLY,
        # Only a session from before the return, trusted, may vouch for one.
        ("POST", "/api/v1/me/returns/vouch/{session_id}"): R.PROOF_ONLY,
        ("DELETE", "/api/v1/me/returns/lock"): R.PROOF_ONLY,
        ("POST", "/api/v1/me/returns/lock"): R.PROOF_ONLY,
        ("POST", "/api/v1/me/step-up"): R.PROOF_ONLY,
        ("POST", "/api/v1/me/step-up/passkey"): R.PROOF_ONLY,
        ("POST", "/api/v1/me/brand-offers/{brand_offer_id}/accept"): R.PROOF_ONLY,
        ("POST", "/api/v1/me/brand-offers/{brand_offer_id}/decline"): R.PROOF_ONLY,
        ("POST", "/api/v1/me/team-invites/{invite_id}/accept"): R.PROOF_ONLY,
        ("POST", "/api/v1/me/team-invites/{invite_id}/decline"): R.PROOF_ONLY,
        ("DELETE", "/api/v1/me/teams/{brand_id}"): R.PROOF_ONLY,
        ("POST", "/api/v1/notifications/read-all"): R.SCOPED,
        ("POST", "/api/v1/notifications/{notification_id}/read"): R.SCOPED,
        ("POST", "/api/v1/platforms/meta/data-deletion"): R.PUBLIC,
        ("POST", "/api/v1/platforms/meta/deauthorize"): R.PUBLIC,
        ("POST", "/api/v1/reports"): R.HELD,
    }
)

# Every authenticated read (AU1 appendix B, 89 routes, and the older open
# deals' cards, added 25 December 2026). Public reads, which
# no account signs in for, are not listed: there is no session to judge.
READ_ROUTES: Final[Mapping[Route, ReturnClass]] = MappingProxyType(
    {
        ("GET", "/api/v1/admin/accounts"): R.EXEMPT,
        ("GET", "/api/v1/admin/accounts/{account_id}"): R.EXEMPT,
        ("GET", "/api/v1/admin/actions"): R.EXEMPT,
        ("GET", "/api/v1/admin/brands/look-alikes"): R.EXEMPT,
        ("GET", "/api/v1/admin/numbers"): R.EXEMPT,
        ("GET", "/api/v1/admin/rate-reports/{quarter}"): R.EXEMPT,
        ("GET", "/api/v1/admin/reports"): R.EXEMPT,
        ("GET", "/api/v1/admin/reports/clocks"): R.EXEMPT,
        ("GET", "/api/v1/admin/signups"): R.EXEMPT,
        ("GET", "/api/v1/admin/takedowns"): R.EXEMPT,
        ("GET", "/api/v1/applications/me"): R.MINIMAL,
        ("GET", "/api/v1/applications/me/feedback"): R.MINIMAL,
        ("GET", "/api/v1/applications/{application_id}"): R.MINIMAL,
        ("GET", "/api/v1/applications/{application_id}/offers"): R.MINIMAL,
        ("GET", "/api/v1/auth/me"): R.MINIMAL,
        ("GET", "/api/v1/me/returns/confirm/domain"): R.MINIMAL,
        ("GET", "/api/v1/brands/me"): R.SEALED,
        ("GET", "/api/v1/brands/me/content"): R.SEALED,
        ("GET", "/api/v1/brands/me/domain"): R.SEALED,
        ("GET", "/api/v1/brands/me/team"): R.SEALED,
        ("GET", "/api/v1/brands/me/team/ownership"): R.SEALED,
        ("GET", "/api/v1/brands/{brand_id}/feedback"): R.OPEN,
        ("GET", "/api/v1/brands/{brand_id}/feedback/notes"): R.OPEN,
        ("GET", "/api/v1/brands/{brand_id}/reliability"): R.OPEN,
        ("GET", "/api/v1/brands/{brand_id}/response-times"): R.OPEN,
        ("GET", "/api/v1/brief-drafts/{brief_draft_id}"): R.SEALED,
        ("GET", "/api/v1/campaigns"): R.SEALED,
        ("GET", "/api/v1/campaigns/discover"): R.OPEN,
        ("GET", "/api/v1/campaigns/discover/for-me"): R.OPEN,
        ("GET", "/api/v1/campaigns/{campaign_id}"): R.SEALED,
        ("GET", "/api/v1/campaigns/{campaign_id}/applications"): R.MINIMAL,
        ("GET", "/api/v1/campaigns/{campaign_id}/matches"): R.SEALED,
        ("GET", "/api/v1/campaigns/{campaign_id}/report"): R.SEALED,
        ("GET", "/api/v1/campaigns/{campaign_id}/report.csv"): R.SEALED,
        ("GET", "/api/v1/campaigns/{campaign_id}/summary"): R.SEALED,
        ("GET", "/api/v1/creator-lists"): R.SEALED,
        ("GET", "/api/v1/creator-lists/{list_id}/creators"): R.SEALED,
        ("GET", "/api/v1/creators"): R.SEALED,
        ("GET", "/api/v1/creators/like-my-best"): R.SEALED,
        ("GET", "/api/v1/creators/me"): R.SEALED,
        ("GET", "/api/v1/creators/me/availability"): R.SEALED,
        ("GET", "/api/v1/creators/me/channels"): R.SEALED,
        ("GET", "/api/v1/creators/me/connections"): R.SEALED,
        ("GET", "/api/v1/creators/me/packages"): R.SEALED,
        ("GET", "/api/v1/creators/me/upi"): R.SEALED,
        ("GET", "/api/v1/creators/search-reading"): R.OPEN,
        ("GET", "/api/v1/creators/{creator_id}/delivery-record"): R.OPEN,
        ("GET", "/api/v1/creators/{creator_id}/feedback"): R.OPEN,
        ("GET", "/api/v1/creators/{creator_id}/feedback/notes"): R.OPEN,
        ("GET", "/api/v1/creators/{creator_id}/media-kit"): R.OPEN,
        ("GET", "/api/v1/creators/{creator_id}/response-times"): R.OPEN,
        ("GET", "/api/v1/deal-memos/mine"): R.MINIMAL,
        ("GET", "/api/v1/deal-memos/{memo_id}"): R.MINIMAL,
        ("GET", "/api/v1/deal-memos/{memo_id}/calendar.ics"): R.MINIMAL,
        ("GET", "/api/v1/deal-memos/{memo_id}/check"): R.MINIMAL,
        ("GET", "/api/v1/deal-memos/{memo_id}/drafts"): R.MINIMAL,
        ("GET", "/api/v1/deal-memos/{memo_id}/drafts/{draft_id}/files"): R.MINIMAL,
        ("GET", "/api/v1/deal-memos/{memo_id}/feedback"): R.MINIMAL,
        ("GET", "/api/v1/deal-memos/{memo_id}/notes"): R.MINIMAL,
        ("GET", "/api/v1/deal-memos/{memo_id}/payment"): R.MINIMAL,
        ("GET", "/api/v1/deal-memos/{memo_id}/payment/dispute"): R.MINIMAL,
        ("GET", "/api/v1/deal-memos/{memo_id}/payment/pay-details"): R.PROOF_ONLY,
        ("GET", "/api/v1/deal-memos/{memo_id}/proof"): R.MINIMAL,
        ("GET", "/api/v1/deal-memos/{memo_id}/proof/{proof_id}/files"): R.MINIMAL,
        ("GET", "/api/v1/deal-memos/{memo_id}/record"): R.MINIMAL,
        ("GET", "/api/v1/deal-memos/{memo_id}/record/proof"): R.MINIMAL,
        ("GET", "/api/v1/deal-memos/{memo_id}/shipment"): R.MINIMAL,
        ("GET", "/api/v1/direct-offers"): R.SEALED,
        ("GET", "/api/v1/direct-offers/{direct_offer_id}"): R.SEALED,
        ("GET", "/api/v1/me/agent-tokens"): R.SEALED,
        ("GET", "/api/v1/me/alert-browsers"): R.PROOF_ONLY,
        ("GET", "/api/v1/me/alerts/reach"): R.PROOF_ONLY,
        ("GET", "/api/v1/me/attention"): R.MINIMAL,
        ("GET", "/api/v1/me/blocks"): R.SEALED,
        ("GET", "/api/v1/me/campaign-alerts"): R.SEALED,
        ("GET", "/api/v1/me/deletion"): R.SEALED,
        ("GET", "/api/v1/me/exports"): R.SEALED,
        ("GET", "/api/v1/me/exports/{export_id}"): R.SEALED,
        ("GET", "/api/v1/me/features"): R.MINIMAL,
        ("GET", "/api/v1/me/invite-code"): R.SEALED,
        ("GET", "/api/v1/me/invites"): R.SEALED,
        ("GET", "/api/v1/me/notification-preferences"): R.SEALED,
        ("GET", "/api/v1/me/older-deals"): R.MINIMAL,
        ("GET", "/api/v1/me/passkeys"): R.SEALED,
        ("GET", "/api/v1/me/recovery-codes"): R.SEALED,
        ("GET", "/api/v1/me/phone-change"): R.SEALED,
        ("GET", "/api/v1/me/sessions"): R.SCOPED,
        ("GET", "/api/v1/me/takedowns"): R.SEALED,
        ("GET", "/api/v1/me/brand-offers"): R.SEALED,
        ("GET", "/api/v1/me/team-invites"): R.SEALED,
        ("GET", "/api/v1/notifications"): R.SEALED,
        ("GET", "/api/v1/notifications/unread-count"): R.SEALED,
        ("GET", "/api/v1/payments/mine"): R.MINIMAL,
        ("GET", "/api/v1/payments/mine/totals"): R.SEALED,
        ("GET", "/api/v1/rate-guidance"): R.SEALED,
        ("GET", "/api/v1/reports/mine"): R.SEALED,
    }
)

# L2: a step-up code is asked for one action, and an untrusted session's
# request is judged by the class of the routes that action guards, before
# any code is sent: `proof_only` actions are refused with
# `continuity_required`; `scoped` ones still need their code and reach only
# return-era objects. Each action with the routes that spend its code.
STEP_UP_ROUTES: Final[Mapping[str, frozenset[Route]]] = MappingProxyType(
    {
        "set_upi_id": frozenset({("PUT", "/api/v1/creators/me/upi")}),
        "download_export": frozenset(
            {("POST", "/api/v1/me/exports/{export_id}/download")}
        ),
        "log_out_everywhere": frozenset({("POST", "/api/v1/auth/logout-all")}),
        "change_phone": frozenset(
            {
                ("POST", "/api/v1/me/phone-change"),
                ("POST", "/api/v1/me/phone-change/without-current-number"),
            }
        ),
        "add_passkey": frozenset({("POST", "/api/v1/me/passkeys")}),
        "remove_passkey": frozenset({("DELETE", "/api/v1/me/passkeys/{passkey_id}")}),
        "passkey_only": frozenset({("PUT", "/api/v1/me/passkeys/only")}),
        "end_session": frozenset({("DELETE", "/api/v1/me/sessions/{session_id}")}),
        "delete_account": frozenset({("POST", "/api/v1/me/deletion")}),
        "create_agent_token": frozenset({("POST", "/api/v1/me/agent-tokens")}),
        "change_team": frozenset(
            {
                ("POST", "/api/v1/brands/me/team/invites"),
                ("PATCH", "/api/v1/brands/me/team/members/{member_id}"),
                ("DELETE", "/api/v1/brands/me/team/members/{member_id}"),
                ("POST", "/api/v1/brands/me/team/ownership"),
            }
        ),
        "make_recovery_codes": frozenset({("POST", "/api/v1/me/recovery-codes")}),
    }
)
STEP_UP_CLASS: Final[Mapping[str, ReturnClass]] = MappingProxyType(
    {
        "set_upi_id": R.PROOF_ONLY,
        "download_export": R.PROOF_ONLY,
        "log_out_everywhere": R.SCOPED,
        "change_phone": R.PROOF_ONLY,
        "add_passkey": R.PROOF_ONLY,
        "remove_passkey": R.PROOF_ONLY,
        "passkey_only": R.PROOF_ONLY,
        "end_session": R.SCOPED,
        "delete_account": R.PROOF_ONLY,
        "create_agent_token": R.PROOF_ONLY,
        "change_team": R.PROOF_ONLY,
        "make_recovery_codes": R.PROOF_ONLY,
    }
)


def _check() -> None:
    """Refuse to load a table that mixes read and write classes, or an
    action whose class is not that of every route it guards."""
    if not set(WRITE_ROUTES.values()) <= WRITE_CLASSES:
        raise RuntimeError("WRITE_ROUTES uses a class that is not a write class")
    if not set(READ_ROUTES.values()) <= READ_CLASSES:
        raise RuntimeError("READ_ROUTES uses a class that is not a read class")
    if any(method == "GET" for method, _ in WRITE_ROUTES):
        raise RuntimeError("WRITE_ROUTES lists a GET")
    if any(method != "GET" for method, _ in READ_ROUTES):
        raise RuntimeError("READ_ROUTES lists a write")
    if set(STEP_UP_ROUTES) != set(STEP_UP_CLASS):
        raise RuntimeError("STEP_UP_ROUTES and STEP_UP_CLASS name different actions")
    for action, routes in STEP_UP_ROUTES.items():
        if {WRITE_ROUTES.get(route) for route in routes} != {STEP_UP_CLASS[action]}:
            raise RuntimeError(f"step-up action {action} disagrees with its routes")


_check()


def class_of(method: str, path: str) -> ReturnClass | None:
    """The class of the route that matched, by its path template; None for a
    route the table does not list (a public read)."""
    route = (method, path)
    return WRITE_ROUTES.get(route) or READ_ROUTES.get(route)
