"""Request and response shapes for brand and creator profiles, rate cards and availability (D-099)."""

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from app.core.literals import ensure_same_values
from app.core.partial_update import check_change
from app.core.taxonomy import LANGUAGES
from app.modules.auth.schemas import (
    Bio,
    BrandEmail,
    BrandName,
    ChannelPlatform,
    CreatorCity,
    CreatorLanguages,
    CreatorName,
    CreatorNiches,
    DateOfBirth,
    Handle,
    PackageFormat,
)
from app.modules.profiles.brand_domain_models import (
    CHECK_RESULTS,
    DOMAIN_STATUSES,
    BrandDomain,
)
from app.modules.profiles.brand_domains import record_name, record_value
from app.modules.profiles.brand_names import NameFlag
from app.modules.profiles.connection_models import CONNECTION_STATUSES, PLATFORMS


class BrandProfileCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: BrandName
    email: BrandEmail
    date_of_birth: DateOfBirth


class BrandProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: BrandName | None = None
    email: BrandEmail | None = None

    @model_validator(mode="after")
    def at_least_one_field(self) -> BrandProfileUpdate:
        check_change(self, ("name", "email"))
        return self


class BrandProfileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    account_id: uuid.UUID
    name: str
    email: str
    created_at: datetime
    updated_at: datetime
    # Defined further down, with the other look-alike shapes; rebuilt there.
    name_hold: BrandNameHoldRead | None = Field(
        default=None,
        description=(
            "Set while creators see a warning beside your name: it looks like "
            "another brand's whose domain you have not verified, or mixes "
            "look-alike letters (item 75). `holds_publishing` says whether it also "
            "stops you publishing. For a well-known brand's name, verify the domain "
            "named; for a brand's here, verify your own domain that spells your "
            "name; for mixed letters, rename. Or ask us to review it"
        ),
    )


class CreatorProfileCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    display_name: CreatorName
    handle: Handle
    city: CreatorCity
    niches: CreatorNiches
    languages: CreatorLanguages = list(LANGUAGES)
    bio: Bio | None = None
    date_of_birth: DateOfBirth


class CreatorProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    display_name: CreatorName | None = None
    handle: Handle | None = None
    city: CreatorCity | None = None
    niches: CreatorNiches | None = None
    languages: CreatorLanguages | None = None
    bio: Bio | None = None

    @model_validator(mode="after")
    def at_least_one_field(self) -> CreatorProfileUpdate:
        check_change(self, ("display_name", "handle", "city", "niches", "languages"))
        return self


class CreatorProfileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    account_id: uuid.UUID
    display_name: str
    handle: str
    city: str
    niches: list[str]
    languages: list[str]
    bio: str | None
    # NULL means the public Passport is off: this profile is not findable by
    # anyone who is not signed in. Set means the creator turned it on, and
    # when (D-036).
    passport_published_at: datetime | None
    # The other consent, and a separate one (D-055): whether prices appear on
    # the public page. NULL means signed-in brands see them and the open
    # internet does not.
    rate_card_public_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ChannelUpsert(BaseModel):
    """What a creator states about one of their channels."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    profile_url: Annotated[
        str,
        Field(
            min_length=12,
            max_length=300,
            pattern=r"^https://",
            description="A link to the channel itself; the domain must match the platform",
            examples=["https://instagram.com/priya.eats"],
        ),
    ]
    followers: Annotated[
        int, Field(ge=0, le=1_000_000_000, description="As the creator states it")
    ]
    average_views: Annotated[
        int | None,
        Field(
            default=None,
            ge=0,
            le=1_000_000_000,
            description="Optional: plenty of creators do not know it",
        ),
    ]


class PackageCreate(BaseModel):
    """One offer a creator sells."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    platform: ChannelPlatform
    format: PackageFormat
    title: Annotated[
        str, Field(min_length=1, max_length=80, examples=["1 Instagram Reel"])
    ]
    description: Annotated[str | None, Field(default=None, max_length=500)]
    price_paise: Annotated[
        int,
        Field(gt=0, le=100_000_000_000, description="Whole paise: 800000 is Rs 8,000"),
    ]
    delivery_days: Annotated[int, Field(ge=1, le=90)]
    usage_rights_days: Annotated[int | None, Field(default=None, ge=0, le=3650)]
    position: Annotated[int, Field(default=0, ge=0, le=19, description="Display order")]


class PackageUpdate(BaseModel):
    """Any subset of a package's fields."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    platform: ChannelPlatform | None = None
    format: PackageFormat | None = None
    title: Annotated[str | None, Field(default=None, min_length=1, max_length=80)]
    description: Annotated[str | None, Field(default=None, max_length=500)]
    price_paise: Annotated[int | None, Field(default=None, gt=0, le=100_000_000_000)]
    delivery_days: Annotated[int | None, Field(default=None, ge=1, le=90)]
    usage_rights_days: Annotated[int | None, Field(default=None, ge=0, le=3650)]
    position: Annotated[int | None, Field(default=None, ge=0, le=19)]

    @model_validator(mode="after")
    def at_least_one_field(self) -> PackageUpdate:
        check_change(
            self,
            ("platform", "format", "title", "price_paise", "delivery_days", "position"),
        )
        return self


class AvailabilityUpdate(BaseModel):
    """The whole setting, replaced: a date, or null for taking work."""

    model_config = ConfigDict(extra="forbid")

    booked_until: date | None = Field(
        description=(
            "The last Tamil Nadu day you are not taking new work, from today "
            "to a year ahead. Null if you are taking work."
        ),
        examples=["2026-11-20"],
    )


class AvailabilityRead(BaseModel):
    booked_until: date | None = Field(
        description="Null when taking work today; a date already past reads as null"
    )
    available_from: date = Field(
        description="The first Tamil Nadu day the creator is taking work"
    )


# --- a brand's domain (item 74, D-106) -----------------------------------------------------

DomainStatus = Literal["pending", "verified", "lapsed"]
CheckResult = Literal["found", "absent", "unknown", "taken"]
ensure_same_values("DomainStatus", DomainStatus, DOMAIN_STATUSES)
ensure_same_values("CheckResult", CheckResult, CHECK_RESULTS)


class BrandDomainClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain: str = Field(
        min_length=1,
        max_length=260,
        description=(
            "The website's own domain, such as smallshop.in. A leading www. is "
            "dropped; a name under the domain, a shared suffix (co.in) or a "
            "domain in another script is refused, saying what to claim instead"
        ),
        examples=["smallshop.in"],
    )


class BrandDomainRead(BaseModel):
    """The brand's own claim, with what to publish. Only the brand sees this."""

    domain: str
    status: DomainStatus = Field(
        description=(
            "pending until a check finds the record; verified after; lapsed once "
            "the record has been gone, or the domain's own servers silent, for too "
            "long (see `POST .../check`), after which the domain is claimed again "
            "for a new token"
        )
    )
    record_type: Literal["TXT"] = "TXT"
    record_name: str = Field(
        description="Where to add the TXT record, at your DNS host",
        examples=["_nicheconnect-challenge.smallshop.in"],
    )
    record_value: str = Field(
        description="What the TXT record says. Keep it there: it is checked daily",
        examples=["nicheconnect-domain-verification=mfrggzdfmztwq2lknnwg23tpoa"],
    )
    token_expires_at: datetime = Field(
        description="A pending claim must be found by then, or claimed again"
    )
    check_waiting: bool = Field(description="A check was asked for and has not run yet")
    last_checked_at: datetime | None
    last_result: CheckResult | None = Field(
        description=(
            "found: both resolvers saw the record. absent: they answered without "
            "it. unknown: a resolver could not say. That counts against you only "
            "when your domain's own servers have been silent for 14 days. taken: "
            "another brand already holds the domain"
        )
    )
    consecutive_absent: int = Field(
        description=(
            "Checks in a row that found the record gone. At 3 it lapses, and never "
            "sooner than 2 days after the record was last seen"
        )
    )
    verified_at: datetime | None
    lapsed_at: datetime | None
    registered_on: date | None = Field(
        description="When the registry says the domain was registered; null if it did not say"
    )
    dnssec_validated: bool | None


class VerifiedDomainRead(BaseModel):
    """What a creator sees: facts about one domain, never a verdict on the brand.

    The brand controls the DNS of `domain`, as checked daily. It does not
    say the brand is who its name claims: a look-alike domain can be
    verified too, which is why the domain itself, and when it was
    registered, are shown (legal.md rule 3).
    """

    domain: str = Field(examples=["smallshop.in"])
    verified_since: datetime
    last_checked_at: datetime = Field(
        description=(
            "When the record was last seen. A later check that could not see it "
            "does not move this"
        )
    )
    registered_on: date | None = Field(
        description=(
            "When the registry says the domain was registered: a domain a few "
            "days old is what scams use. Null when the registry did not say"
        )
    )
    dnssec_validated: bool | None = Field(
        description="Whether the domain's DNS answers were signed and checked (DNSSEC)"
    )


def to_verified_domain_read(row: BrandDomain) -> VerifiedDomainRead:
    # Only verified rows reach here, so both times are set.
    return VerifiedDomainRead(
        domain=row.domain,
        verified_since=row.verified_at or row.claimed_at,
        last_checked_at=row.last_found_at or row.claimed_at,
        registered_on=row.registered_on,
        dnssec_validated=row.dnssec_validated,
    )


def to_brand_domain_read(row: BrandDomain) -> BrandDomainRead:
    return BrandDomainRead(
        domain=row.domain,
        status=row.status,
        record_name=record_name(row.domain),
        record_value=record_value(row.token),
        token_expires_at=row.token_expires_at,
        check_waiting=row.check_requested_at is not None,
        last_checked_at=row.last_checked_at,
        last_result=row.last_result,
        consecutive_absent=row.consecutive_absent,
        verified_at=row.verified_at,
        lapsed_at=row.lapsed_at,
        registered_on=row.registered_on,
        dnssec_validated=row.dnssec_validated,
    )


class BrandNameFlagRead(BaseModel):
    """What a creator is told about a brand's name (item 75, D-118). Facts, never a verdict.

    The brand's name looks like a well-known brand's, or that of a brand here
    whose verified domain spells it, and this account has not verified that
    domain; or its name mixes Latin letters with
    look-alike letters from another alphabet. Shown beside the brand's name,
    never in place of it.
    """

    resembles_name: str | None = Field(
        description="The brand this name looks like; null for a mixed-alphabet name only",
        examples=["Nykaa"],
    )
    resembles_domain: str | None = Field(
        description="That brand's real domain, which this account has not verified",
        examples=["nykaa.com"],
    )
    mixed_script: bool = Field(
        description=(
            "True when the name mixes Latin letters with Cyrillic, Greek, "
            "Armenian or Cherokee ones, which is how look-alike names are made"
        )
    )


class BrandNameHoldRead(BrandNameFlagRead):
    """The same warning as its own brand sees it, with what it stops."""

    holds_publishing: bool = Field(
        description=(
            "True when you cannot publish a campaign or send a direct offer until "
            "this is settled; false when creators are warned and nothing is stopped, "
            "because the name is another brand's here (D-248)"
        )
    )


def to_brand_name_flag_read(flag: NameFlag) -> BrandNameFlagRead:
    return BrandNameFlagRead(
        resembles_name=None if flag.resembles is None else flag.resembles.name,
        resembles_domain=None if flag.resembles is None else flag.resembles.domain,
        mixed_script=flag.mixed_script,
    )


def to_brand_name_hold_read(flag: NameFlag) -> BrandNameHoldRead:
    return BrandNameHoldRead(
        **to_brand_name_flag_read(flag).model_dump(), holds_publishing=flag.holds
    )


# BrandProfileRead names BrandNameHoldRead before it is defined.
BrandProfileRead.model_rebuild()


# --- connected Instagram and YouTube accounts (item 29, D-134) -------------------

ConnectedPlatform = Literal["instagram", "youtube"]
ConnectionStatus = Literal["active", "expired"]

ensure_same_values("ConnectedPlatform", ConnectedPlatform, PLATFORMS)
ensure_same_values("ConnectionStatus", ConnectionStatus, CONNECTION_STATUSES)


class ConnectionStartRead(BaseModel):
    """Where to send the creator to sign in to the platform."""

    authorize_url: str = Field(
        description=(
            "Open it in the browser or the platform's app. It comes back to our "
            "website or app with `code` and `state`, to post to `.../complete`"
        )
    )
    expires_at: datetime


class ConnectionComplete(BaseModel):
    """What the platform sent back."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=2048)
    state: str = Field(min_length=1, max_length=200)


class ConnectionRead(BaseModel):
    """One connected account, as its creator sees it. Never its tokens."""

    platform: ConnectedPlatform
    handle: str
    status: ConnectionStatus = Field(
        description="`expired` when the platform stopped answering for it: reconnect"
    )
    connected_at: datetime
    verified_followers: int | None = Field(
        description=(
            "The count the platform itself reported; null if it hides it. Shown "
            "beside, never instead of, the figure the creator gave"
        )
    )
    verified_as_of: datetime | None


class MetaDeletionRead(BaseModel):
    """Meta's required answer: where the status is, and our confirmation code."""

    url: str
    confirmation_code: str


class DeletionStatusRead(BaseModel):
    """What happened to a deletion Meta asked for."""

    confirmation_code: str
    platform: ConnectedPlatform
    received_at: datetime
    status: Literal["done"] = Field(
        description="Done when it was received: every connection named was deleted then"
    )
    removed: int = Field(description="How many connections it deleted; 0 if we held none")
