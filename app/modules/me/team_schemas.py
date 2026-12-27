"""Request and response shapes for team seats (item 13, D-148).

A phone number goes in, to invite someone, and never comes back out: the
team and the invites are shown by first name and role only.
"""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.literals import ensure_same_values
from app.modules.auth.models.brand_team import (
    BRAND_ROLES,
    FIRST_NAME_MAX_LENGTH,
    TEAM_ROLES,
)
from app.modules.auth.schemas import IndianMobile

TeamRole = Literal["admin", "campaigns", "finance"]
ensure_same_values("TeamRole", TeamRole, TEAM_ROLES)
BrandRole = Literal["owner", "admin", "campaigns", "finance"]
ensure_same_values("BrandRole", BrandRole, BRAND_ROLES)

FIRST_NAME_PATTERN = r"^[^\x00-\x1f\x7f]+$"


class TeamInviteCreate(BaseModel):
    """Someone to invite: their number, the role they will hold, the name you know them by."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    phone: IndianMobile
    role: TeamRole = Field(
        description=(
            "`campaigns`: campaigns, applicants, memos and approving work. "
            "`finance`: marking payments and disputes. `admin`: all of that and "
            "the team, invited by the owner alone, with a step-up code"
        )
    )
    first_name: str = Field(
        min_length=1,
        max_length=FIRST_NAME_MAX_LENGTH,
        pattern=FIRST_NAME_PATTERN,
        description="Shown to creators beside the brand's name when they act",
        examples=["Ravi"],
    )


class TeamInviteAccept(BaseModel):
    """Joining: optionally, the first name you want creators to see."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    first_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=FIRST_NAME_MAX_LENGTH,
        pattern=FIRST_NAME_PATTERN,
        description="Leave it out to keep the name the inviter gave",
    )


class TeamOwnershipHandOver(BaseModel):
    """Offering the brand to a member: who, and the first name they see it from."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    member_id: uuid.UUID = Field(description="The live team member it is offered to")
    your_first_name: str = Field(
        min_length=1,
        max_length=FIRST_NAME_MAX_LENGTH,
        pattern=FIRST_NAME_PATTERN,
        description=(
            "Who the offer says it is from; and, if the new owner keeps you as "
            "an admin, the first name creators see beside the brand's when you act"
        ),
        examples=["Adhi"],
    )


class BrandOfferRead(BaseModel):
    """An offer to hand the brand over, waiting for the member's answer."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    member_id: uuid.UUID = Field(description="The team member it was made to")
    created_at: datetime
    expires_at: datetime


class MyBrandOfferRead(BaseModel):
    """A brand offered to you, and what you would be taking on."""

    id: uuid.UUID
    brand_id: uuid.UUID
    brand_name: str
    offered_by_first_name: str
    unfinished_deals: int = Field(
        description=(
            "Deals the brand has agreed and not finished. You would run them; "
            "their payments also stay on the record of whoever agreed them"
        )
    )
    not_agreed_yet: int = Field(
        description=(
            "Deals sent to a creator and not agreed yet. One accepted after "
            "you take over is **your** deal, to run and to pay"
        )
    )
    seen: str = Field(
        description="Which deals those are. Send it back unchanged to accept"
    )
    created_at: datetime
    expires_at: datetime


class BrandOfferAccept(BaseModel):
    """Taking a brand over: what you were shown, and who stays."""

    model_config = ConfigDict(extra="forbid")

    seen: str = Field(
        pattern=r"^[0-9a-f]{64}$",
        description=(
            "The `seen` you were shown. If any of those deals has changed, or one "
            "was added, nothing happens and `handover_deals_changed` says to look "
            "again"
        ),
    )
    keep_former_owner_as_admin: bool = Field(
        description=(
            "Whether the former owner stays on the team as an admin. Yours to "
            "choose, so ask it plainly and preselect neither"
        )
    )


class TeamOwnershipRead(BaseModel):
    """What stays with the owner if they hand the brand over."""

    unsettled_deals: int = Field(
        description=(
            "Deals agreed since the brand became yours and not yet finished. If "
            "you hand it over, their payments also count on the record of any "
            "other brand you have, until the creator confirms the money arrived"
        )
    )
    offer: BrandOfferRead | None = Field(
        description="The offer waiting for an answer; `null` when there is none"
    )


class TeamRoleChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: TeamRole


class TeamMemberRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: TeamRole
    first_name: str
    created_at: datetime


class TeamInviteRead(BaseModel):
    """An invite as the brand sees it: never the number."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: TeamRole
    first_name: str
    expires_at: datetime
    created_at: datetime


class TeamRead(BaseModel):
    brand_id: uuid.UUID
    brand_name: str
    your_role: BrandRole
    members: list[TeamMemberRead] = Field(description="At most 20, the owner not counted")
    invites: list[TeamInviteRead] = Field(description="Invites still open, oldest first")


class MyTeamInviteRead(BaseModel):
    """An invite to your own number, waiting for your answer."""

    id: uuid.UUID
    brand_id: uuid.UUID
    brand_name: str
    role: TeamRole
    first_name: str
    expires_at: datetime
