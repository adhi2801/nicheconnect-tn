"""Look-alike brand names: flags for creators, and the hold on publishing (item 75, D-118).

The rules are `brand_names`'. This reads what they need: the brands asked
about, and every brand here with a verified domain, whose name is protected
beside the curated list if that domain spells it. One query for any number of
brands.

The hold (D-118, option B): a brand whose name looks like a curated one, or
mixes alphabets, cannot publish a campaign until it verifies the domain of the
brand it resembles (item 74), which the real brand does in minutes and an
impersonator cannot. A name like another brand's here only warns creators
(D-248), so no brand can stop another from publishing.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.auth.models.account import Account
from app.modules.auth.models.brand import Brand
from app.modules.profiles import brand_names
from app.modules.profiles.brand_domain_models import BrandDomain
from app.modules.profiles.brand_names import NameFlag
from app.modules.profiles.exceptions import BrandNameNeedsDomain


def flags_for(
    db: Session, brand_ids: Iterable[uuid.UUID], *, ignore_clearance: bool = False
) -> dict[uuid.UUID, NameFlag]:
    """Each flagged brand among `brand_ids`, with what its name resembles. One query."""
    return names_and_flags_for(db, brand_ids, ignore_clearance=ignore_clearance)[1]


def names_and_flags_for(
    db: Session, brand_ids: Iterable[uuid.UUID], *, ignore_clearance: bool = False
) -> tuple[dict[uuid.UUID, str], dict[uuid.UUID, NameFlag]]:
    """Each of `brand_ids`' names, and each flagged one's look-alike flag. One query.

    The names come with the flags for nothing: the flag's query reads them
    anyway, so a campaign page shows who each brand is at no extra cost.

    The one query reads the brands asked about and every brand with a
    verified domain, each with that domain, so a page of any length costs the
    same. A suspended brand's name protects nothing. A brand whose current name an admin cleared (D-119) is not flagged,
    unless `ignore_clearance`, which the admins' own review asks for.
    """
    wanted = set(brand_ids)
    if not wanted:
        return {}, {}
    rows = (
        db.execute(
            select(
                Brand.id,
                Brand.name,
                Brand.name_cleared,
                BrandDomain.domain,
                Account.suspended_at,
            )
            .join(Account, Account.id == Brand.account_id)
            .outerjoin(
                BrandDomain,
                (BrandDomain.brand_id == Brand.id) & (BrandDomain.status == "verified"),
            )
            .where(Brand.id.in_(wanted) | BrandDomain.id.is_not(None))
        )
        .tuples()
        .all()
    )
    names = {
        brand_id: name
        for brand_id, name, cleared, _, _ in rows
        if brand_id in wanted and (ignore_clearance or cleared != name)
    }
    own_domain = {brand_id: domain for brand_id, _, _, domain, _ in rows if domain}
    # A brand's own entry needs no leaving out: its domain spells its name, and
    # a name its own domain spells is never flagged for one here.
    here = brand_names.NamesHere(
        entry
        for _, name, _, domain, suspended_at in rows
        if domain is not None
        and suspended_at is None
        and (entry := brand_names.protected_here(name, domain)) is not None
    )
    flags: dict[uuid.UUID, NameFlag] = {}
    for brand_id, name in names.items():
        flag = brand_names.flag_for(
            name, own_domain.get(brand_id), brand_names.curated() + here.near(name)
        )
        if flag is not None:
            flags[brand_id] = flag
    every_name = {brand_id: name for brand_id, name, *_ in rows if brand_id in wanted}
    return every_name, flags


@dataclass(frozen=True)
class FlaggedBrand:
    brand_id: uuid.UUID
    account_id: uuid.UUID
    name: str
    created_at: datetime
    flag: NameFlag


def flagged_brands(db: Session, limit: int) -> tuple[list[FlaggedBrand], bool]:
    """Every flagged brand, the held ones first, then newest first, at most `limit`,
    and whether more exist. Held first, so warnings never push one off the list.

    Reads every brand, as a pilot's few hundred allow (two queries); a
    scaling trigger in docs/ARCHITECTURE_SCALE.md says when to keep the flag
    instead.
    """
    brands = db.execute(
        select(Brand.id, Brand.account_id, Brand.name, Brand.created_at).order_by(
            Brand.created_at.desc(), Brand.id.desc()
        )
    ).all()
    flags = flags_for(db, [row.id for row in brands])
    found = [
        FlaggedBrand(row.id, row.account_id, row.name, row.created_at, flags[row.id])
        for row in brands
        if row.id in flags
    ]
    found.sort(key=lambda brand: not brand.flag.holds)
    return found[:limit], len(found) > limit


def ensure_may_publish(db: Session, brand_id: uuid.UUID) -> None:
    """Refuse to publish under a name that is held. Raises BrandNameNeedsDomain."""
    flag = flags_for(db, [brand_id]).get(brand_id)
    if flag is None or not flag.holds:
        return
    db.rollback()
    # A mixed-alphabet name may also look like a brand's here, whose domain is
    # not this one's to verify: the alphabet is then the reason to give.
    resembled = flag.resembles if flag.resembles and flag.resembles.holds else None
    raise BrandNameNeedsDomain.for_name(
        None if resembled is None else resembled.name,
        None if resembled is None else resembled.domain,
        flag.mixed_script,
    )
