"""Domain errors for the `me` module (mapped to Problem Details by app/core/errors.py)."""

from datetime import date
from http import HTTPStatus

from app.core.errors import DomainError


class ExportNotFound(DomainError):
    # Also someone else's export: 404, never 403 (security.md section 2).
    status_code = HTTPStatus.NOT_FOUND
    code = "export_not_found"
    title = "That export is not one of yours"


class ExportAlreadyPreparing(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "export_already_preparing"
    title = "Your data export is already being prepared"

    def __init__(self) -> None:
        super().__init__(
            "You will be told in the app when it is ready, usually in minutes."
        )


class ExportNotReady(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "export_not_ready"
    title = "That export is still being prepared"


class ExportFailed(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "export_failed"
    title = "That export could not be made; ask for a new one"


class ExportAlreadyDownloaded(DomainError):
    # Downloaded once, then destroyed (D-111): no copy is left to give.
    status_code = HTTPStatus.CONFLICT
    code = "export_already_downloaded"
    title = "That export was already downloaded; ask for a new one"


class ExportExpired(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "export_expired"
    # Its 24 hours are over, or its file is gone without having been handed over.
    title = "That export is no longer kept; ask for a new one"


class DeletionHeldByDeals(DomainError):
    # Deleting mid-deal would leave the other side without the person they
    # were working with, or let a brand leave to avoid paying (D-122, 1A).
    status_code = HTTPStatus.CONFLICT
    code = "deletion_held_by_deals"
    title = "Finish or cancel your deals before deleting your account"

    def __init__(self, unfinished: int, all_over_on: date | None = None) -> None:
        by_itself = (
            f" If nothing changes, the last of them lets go on {all_over_on:%d %B %Y}."
            if all_over_on is not None
            else ""
        )
        super().__init__(
            f"{unfinished} of your deals are not finished. Each needs to be "
            "finished, declined or cancelled, with no payment dispute open and "
            "no approved work left unpaid; "
            "GET /api/v1/me/deletion lists them, with the day each lets go by "
            f"itself, where it does.{by_itself}"
        )


class DeletionAlreadyRequested(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "deletion_already_requested"
    title = "Your account is already waiting to be deleted"

    def __init__(self) -> None:
        super().__init__(
            "GET /api/v1/me/deletion says when; DELETE it to keep your account."
        )


class TeamInviteNotFound(DomainError):
    # Item 13, D-148: an invite that is not to your number, has ended, or has
    # lapsed. 404, never 403, so nobody learns whom a brand invited.
    status_code = HTTPStatus.NOT_FOUND
    code = "team_invite_not_found"
    title = "That invitation is not for you, or it has ended"


class TeamMemberNotFound(DomainError):
    status_code = HTTPStatus.NOT_FOUND
    code = "team_member_not_found"
    title = "That person is not on this brand's team"


class TeamInviteExists(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "team_invite_exists"
    title = "That number already has an invitation waiting"


class AlreadyOnTeam(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "already_on_team"
    title = "That person already acts for this brand"


class TeamFull(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "team_full"
    title = "This brand's team is full (20 people besides the owner)"


class TeamInvitesDailyLimit(DomainError):
    status_code = HTTPStatus.TOO_MANY_REQUESTS
    code = "team_invites_daily_limit"
    title = "This brand has sent 20 invites in the last day; try again tomorrow"


class OwnsABrand(DomainError):
    # Handing a brand over (D-148 piece 2): an account owns one brand at most.
    status_code = HTTPStatus.CONFLICT
    code = "owns_a_brand"
    title = "That person already owns a brand, and an account owns one at most"


class CannotTakeBrand(DomainError):
    # Their account is suspended, or being deleted: the brand would close with
    # it. Why is theirs to say, not ours to tell the team.
    status_code = HTTPStatus.CONFLICT
    code = "cannot_take_brand"
    title = "That person cannot take the brand over now"


class TeamChangeNotAllowed(DomainError):
    # Only the owner makes or changes an admin; an admin never removes one.
    status_code = HTTPStatus.FORBIDDEN
    code = "team_change_not_allowed"
    title = "Only the brand's owner can make this change"


class CannotOfferBrand(DomainError):
    # Suspended, or deleting their account: nobody could accept it.
    status_code = HTTPStatus.CONFLICT
    code = "cannot_offer_brand"
    title = "You cannot hand the brand over while your account is closing"


class HandoverOfferNotFound(DomainError):
    # Not yours, answered, withdrawn, lapsed, or no longer possible: the same
    # answer for each, so nobody learns of an offer made to someone else.
    status_code = HTTPStatus.NOT_FOUND
    code = "handover_offer_not_found"
    title = "There is no open offer here"


class HandoverOfferExists(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "handover_offer_exists"
    title = "The brand is already offered to someone; withdraw that offer first"


class HandoverDealsChanged(DomainError):
    # They agree to what they were shown, never to more (D-251).
    status_code = HTTPStatus.CONFLICT
    code = "handover_deals_changed"
    title = "The brand's unfinished deals changed since you looked; look again"
