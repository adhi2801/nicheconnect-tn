"""Joining a team at the same moment (item 13, D-148).

Real, committed connections released together, every write held open
(`slow_writes`). Every team path takes the brand's row lock first, so
however many accept at once a brand never passes 20 members, one invite
makes one member, and a day's invites never pass the brand's 20.
"""

import threading
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import delete, func, or_, select

from app.db.session import SessionLocal
from app.modules.auth.brand_access import BrandAccess
from app.modules.auth.models.account import Account
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.brand_team import (
    INVITE_LIFETIME,
    MAX_INVITES_PER_DAY,
    MAX_TEAM_MEMBERS,
    BrandHandover,
    BrandHandoverOffer,
    BrandInvite,
    BrandMember,
)
from app.modules.auth.models.creator import Creator
from app.modules.auth.team_invites import hash_invited_phone
from app.modules.campaigns.models import Application, Campaign
from app.modules.deal_memo.models import DealMemo
from app.modules.me import handover_service, team_service
from app.modules.me.exceptions import (
    CannotTakeBrand,
    HandoverDealsChanged,
    HandoverOfferExists,
    HandoverOfferNotFound,
    OwnsABrand,
    TeamChangeNotAllowed,
    TeamFull,
    TeamInviteNotFound,
    TeamInvitesDailyLimit,
    TeamMemberNotFound,
)
from tests.factories import (
    build_brand,
    build_campaign,
    build_creator,
    create_account,
    unique_test_phone,
)
from tests.modules.conftest import CONCURRENCY_NOW as NOW

AT_ONCE = 4


def run_together(works: list[Callable[[Any], Any]]) -> list[Any]:
    barrier = threading.Barrier(len(works))
    results: list[Any] = [None] * len(works)

    def worker(index: int) -> None:
        with SessionLocal() as session:
            barrier.wait()
            try:
                results[index] = works[index](session)
            except Exception as exc:  # collected and asserted by the test
                session.rollback()
                results[index] = exc

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(len(works))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return results


@pytest.fixture
def committed() -> Iterator[dict[str, Any]]:
    """A committed brand, and AT_ONCE brand accounts each with an open invite."""
    with SessionLocal() as session:
        owner = create_account(session, "brand", phone=unique_test_phone())
        brand = build_brand(
            session,
            account_id=owner.id,
            email=f"team-conc-{uuid.uuid4().hex[:12]}@example.com",
        )
        session.add(brand)
        session.flush()
        people, invites = [], []
        for _ in range(AT_ONCE):
            phone = unique_test_phone()
            people.append(create_account(session, "brand", phone=phone))
            invite = BrandInvite(
                brand_id=brand.id,
                role="campaigns",
                first_name="Ravi",
                phone_hash=hash_invited_phone(phone),
                invited_by_account_id=owner.id,
                expires_at=NOW + INVITE_LIFETIME,
                created_at=NOW,
                updated_at=NOW,
            )
            session.add(invite)
            invites.append(invite)
        session.commit()
        ids = {
            "brand": brand.id,
            "owner": owner.id,
            "people": [p.id for p in people],
            "invites": [i.id for i in invites],
            "accounts": [owner.id, *(p.id for p in people)],
        }

    try:
        yield ids
    finally:
        with SessionLocal() as session:
            # The team goes with its brand; the members' own accounts are ours.
            session.execute(delete(Brand).where(Brand.id == ids["brand"]))
            accounts = [*ids["accounts"], *ids.get("fillers", [])]
            session.execute(delete(Account).where(Account.id.in_(accounts)))
            session.commit()


def live_members(brand_id: uuid.UUID) -> int:
    with SessionLocal() as session:
        return session.scalar(
            select(func.count()).where(
                BrandMember.brand_id == brand_id, BrandMember.removed_at.is_(None)
            )
        )


def test_accepting_at_once_never_passes_the_cap(committed, slow_writes):
    with SessionLocal() as session:
        fillers = [
            create_account(session, "brand", phone=unique_test_phone()).id
            for _ in range(MAX_TEAM_MEMBERS - 1)  # room for exactly one more
        ]
        session.add_all(
            BrandMember(
                brand_id=committed["brand"],
                account_id=account_id,
                role="finance",
                first_name="Meena",
                created_at=NOW,
                updated_at=NOW,
            )
            for account_id in fillers
        )
        session.commit()
    committed["fillers"] = fillers

    def accept(n: int) -> Callable[[Any], Any]:
        def work(session):
            person = session.get_one(Account, committed["people"][n])
            return team_service.accept(
                session, person, committed["invites"][n], None, NOW
            )

        return work

    results = run_together([accept(n) for n in range(AT_ONCE)])

    assert sum(isinstance(r, BrandMember) for r in results) == 1, results
    assert all(isinstance(r, BrandMember | TeamFull) for r in results), results
    assert live_members(committed["brand"]) == MAX_TEAM_MEMBERS


def test_one_invite_accepted_at_once_makes_one_member(committed, slow_writes):
    """Two taps, two phones: the same person, the same invite, at the same moment."""
    person_id, invite_id = committed["people"][0], committed["invites"][0]

    def accept(session):
        person = session.get_one(Account, person_id)
        return team_service.accept(session, person, invite_id, None, NOW)

    results = run_together([accept] * AT_ONCE)

    assert sum(isinstance(r, BrandMember) for r in results) == 1, results
    assert all(isinstance(r, BrandMember | TeamInviteNotFound) for r in results), results
    assert live_members(committed["brand"]) == 1


def test_invites_sent_at_once_never_pass_the_brand_s_day(committed, slow_writes):
    """The fixture's invites count; the rest of the day's room is raced for."""
    room = MAX_INVITES_PER_DAY - AT_ONCE
    with SessionLocal() as session:
        session.add_all(
            BrandInvite(
                brand_id=committed["brand"],
                role="finance",
                first_name="Meena",
                phone_hash=hash_invited_phone(unique_test_phone()),
                invited_by_account_id=committed["owner"],
                expires_at=NOW + INVITE_LIFETIME,
                created_at=NOW,
                updated_at=NOW,
            )
            for _ in range(room - 1)  # room for exactly one more
        )
        session.commit()

    def send(session):
        owner = session.get_one(Account, committed["owner"])
        access = BrandAccess(session.get_one(Brand, committed["brand"]), "owner")
        return team_service.invite(
            session, access, owner, unique_test_phone(), "finance", "Meena", None, NOW
        )

    results = run_together([send] * AT_ONCE)

    assert sum(isinstance(r, BrandInvite) for r in results) == 1, results
    assert all(isinstance(r, BrandInvite | TeamInvitesDailyLimit) for r in results)
    with SessionLocal() as session:
        sent = session.scalar(
            select(func.count()).where(BrandInvite.brand_id == committed["brand"])
        )
    assert sent == MAX_INVITES_PER_DAY


# --- handing a brand over at the same moment (piece 2) -----------------------------
#
# The code is the route's to check, and its own tests prove it; here it is
# taken as given, so each race is between the hand-overs' locks alone.

LONG_AGO = NOW - timedelta(days=30)


@pytest.fixture
def no_codes(monkeypatch):
    monkeypatch.setattr(
        handover_service.step_ups, "consume", lambda *args, **kwargs: None
    )


@pytest.fixture
def two_brands() -> Iterator[dict[str, Any]]:
    """Two committed brands, each with the same campaign manager, and one more each."""
    with SessionLocal() as session:
        owners, brands, members = [], [], []
        shared = create_account(session, "brand", phone=unique_test_phone())
        extra = []
        for n in range(2):
            owner = create_account(session, "brand", phone=unique_test_phone())
            brand = build_brand(
                session,
                account_id=owner.id,
                email=f"hand-over-{uuid.uuid4().hex[:12]}@example.com",
            )
            session.add(brand)
            session.flush()
            other = create_account(session, "brand", phone=unique_test_phone())
            ids = []
            for account in (shared, other):
                member = BrandMember(
                    brand_id=brand.id,
                    account_id=account.id,
                    role="campaigns",
                    first_name=f"Ravi{n}",
                    created_at=NOW,
                    updated_at=NOW,
                )
                session.add(member)
                session.flush()
                ids.append(member.id)
            owners.append(owner.id)
            brands.append(brand.id)
            members.append(ids)
            extra.append(other.id)
        session.commit()
        found = {
            "owners": owners,
            "brands": brands,
            "members": members,
            "shared": shared.id,
            "accounts": [*owners, shared.id, *extra],
        }
    try:
        yield found
    finally:
        with SessionLocal() as session:
            session.execute(delete(Brand).where(Brand.id.in_(found["brands"])))
            session.execute(delete(Account).where(Account.id.in_(found["accounts"])))
            session.commit()


# What a brand with no deals at all shows.
NOTHING_ON = handover_service._taking_on([]).seen


def offer_it(n: int, which: int, world):
    """The owner of brand `n` offers it to its member `which`."""

    def work(session):
        return handover_service.offer(
            session,
            BrandAccess(session.get_one(Brand, world["brands"][n]), "owner"),
            session.get_one(Account, world["owners"][n]),
            world["members"][n][which],
            "Adhi",
            None,
            LONG_AGO,
            NOW,
        ).id

    return work


def hand(n: int, member_id_of: Callable[[dict[str, Any]], uuid.UUID], world):
    """An offer already made, answered yes by its member."""
    with SessionLocal() as session:
        member = session.get_one(BrandMember, member_id_of(world))
        made = BrandHandoverOffer(
            brand_id=world["brands"][n],
            member_id=member.id,
            offered_by_account_id=world["owners"][n],
            first_name="Adhi",
            expires_at=NOW + timedelta(days=7),
            created_at=NOW,
            updated_at=NOW,
        )
        session.add(made)
        session.commit()
        offer_id, taker_id = made.id, member.account_id

    def work(session):
        taker = session.get_one(Account, taker_id)
        return handover_service.accept(
            session, taker, offer_id, world.get("seen", NOTHING_ON), True, NOW
        )

    return work


def test_one_brand_offered_to_two_at_once_is_offered_to_one(
    two_brands, slow_writes, no_codes
):
    results = run_together([offer_it(0, 0, two_brands), offer_it(0, 1, two_brands)])

    assert sum(isinstance(r, uuid.UUID) for r in results) == 1, results
    assert sum(isinstance(r, HandoverOfferExists) for r in results) == 1, results


def test_an_offer_accepted_twice_at_once_hands_the_brand_over_once(
    two_brands, slow_writes
):
    yes = hand(0, lambda w: w["members"][0][0], two_brands)

    results = run_together([yes, yes])

    assert sum(isinstance(r, BrandAccess) for r in results) == 1, results
    assert sum(isinstance(r, HandoverOfferNotFound) for r in results) == 1, results
    with SessionLocal() as session:
        kept = session.scalar(
            select(func.count()).where(BrandHandover.brand_id == two_brands["brands"][0])
        )
    assert kept == 1


@pytest.fixture
def waiting_memo(two_brands) -> Iterator[uuid.UUID]:
    """A committed memo of brand 0's, sent and not answered."""
    with SessionLocal() as session:
        campaign = build_campaign(session, brand_id=two_brands["brands"][0])
        creator = build_creator(
            session,
            handle=f"priya.{uuid.uuid4().hex[:8]}",
            account_id=create_account(session, "creator", phone=unique_test_phone()).id,
        )
        session.add_all([campaign, creator])
        session.flush()
        application = Application(
            campaign_id=campaign.id,
            creator_id=creator.id,
            status="accepted",
            pitch="I cook Madurai street food for forty thousand people.",
        )
        session.add(application)
        session.flush()
        memo = DealMemo(
            application_id=application.id,
            deliverables="One reel",
            fee_amount_paise=100_000,
            status="sent",
            sent_at=NOW,
        )
        session.add(memo)
        session.commit()
        ids = memo.id, application.id, campaign.id, creator.id, creator.account_id
    try:
        yield ids[0]
    finally:
        with SessionLocal() as session:
            for table, row in zip(
                (DealMemo, Application, Campaign, Creator, Account), ids, strict=True
            ):
                session.execute(delete(table).where(table.id == row))
            session.commit()


def test_a_fee_raised_as_they_accept_is_waited_for_and_seen(two_brands, waiting_memo):
    yes = hand(0, lambda w: w["members"][0][0], two_brands)
    with SessionLocal() as session:
        memo = session.get_one(DealMemo, waiting_memo)
        two_brands["seen"] = handover_service._taking_on([memo]).seen
    result: list[Any] = []

    with SessionLocal() as editing:
        memo = editing.get_one(DealMemo, waiting_memo, with_for_update=True)
        memo.fee_amount_paise = 9_000_000
        editing.flush()
        accepting = threading.Thread(target=lambda: result.extend(run_together([yes])))
        accepting.start()
        accepting.join(timeout=1)
        assert accepting.is_alive(), result  # waits for the edit
        editing.commit()
    accepting.join(timeout=30)

    assert isinstance(result[0], HandoverDealsChanged), result


def test_an_offer_withdrawn_as_it_is_accepted_does_one_of_the_two(
    two_brands, slow_writes
):
    yes = hand(0, lambda w: w["members"][0][0], two_brands)

    def withdraw(session):
        brand = session.get_one(Brand, two_brands["brands"][0])
        owner = session.get_one(Account, two_brands["owners"][0])
        handover_service.withdraw(session, BrandAccess(brand, "owner"), owner, NOW)
        return "withdrawn"

    results = run_together([yes, withdraw])

    # Accepted first, the brand is no longer theirs to withdraw anything of.
    refused = HandoverOfferNotFound | TeamChangeNotAllowed
    done = [r for r in results if not isinstance(r, refused)]
    assert len(done) == 1, results
    with SessionLocal() as session:
        owner = session.get_one(Brand, two_brands["brands"][0]).account_id
    accepted = isinstance(done[0], BrandAccess)
    assert owner == (two_brands["shared"] if accepted else two_brands["owners"][0])


def test_two_brands_handed_to_one_person_at_once_give_them_one(
    two_brands, slow_writes, no_codes
):
    """Both see that they own none; the unique index decides, as 409, never a 500."""
    results = run_together(
        [hand(n, lambda w, n=n: w["members"][n][0], two_brands) for n in range(2)]
    )

    assert sum(isinstance(r, BrandAccess) for r in results) == 1, results
    assert all(isinstance(r, BrandAccess | OwnsABrand) for r in results), results
    with SessionLocal() as session:
        owned = session.scalar(
            select(func.count()).where(Brand.account_id == two_brands["shared"])
        )
    assert owned == 1


def test_a_hand_over_waits_for_a_deletion_asked_at_that_moment(two_brands, no_codes):
    """The taker's account is read under a lock: a deletion committing meanwhile is seen."""
    taker = two_brands["shared"]
    holding = threading.Event()
    release = threading.Event()

    def ask_to_delete() -> None:
        with SessionLocal() as session:
            # As request_deletion locks it (`account_deletion_service._lock`).
            account = session.scalars(
                select(Account)
                .where(Account.id == taker)
                .with_for_update(key_share=False)
            ).one()
            holding.set()
            release.wait(10)
            account.deletion_requested_at = NOW
            account.deletion_takes_effect_at = NOW + timedelta(days=30)
            session.commit()

    deleter = threading.Thread(target=ask_to_delete)
    deleter.start()
    holding.wait(10)
    outcome: list[Any] = []

    def hand_it() -> None:
        with SessionLocal() as session:
            try:
                outcome.append(hand(0, lambda w: w["members"][0][0], two_brands)(session))
            except Exception as exc:  # asserted below
                session.rollback()
                outcome.append(exc)

    hander = threading.Thread(target=hand_it)
    hander.start()
    hander.join(1)
    still_waiting = hander.is_alive()
    release.set()
    deleter.join(10)
    hander.join(10)

    assert still_waiting
    assert len(outcome) == 1 and isinstance(outcome[0], CannotTakeBrand), outcome
    with SessionLocal() as session:
        assert (
            session.get_one(Brand, two_brands["brands"][0]).account_id
            == (two_brands["owners"][0])
        )


@pytest.mark.parametrize(
    "side", ["a creator blocks the brand", "its team blocks a creator"]
)
def test_a_block_placed_as_the_brand_changes_hands_lands_on_the_new_owner(
    two_brands, side
):
    """Every block check of a brand reads its owner: one read before the move would be lost."""
    from app.modules.auth.models.creator import Creator
    from app.modules.safety import block_service
    from app.modules.safety.models import AccountBlock
    from tests.factories import build_creator

    brand_id, old_owner, new_owner = (
        two_brands["brands"][0],
        two_brands["owners"][0],
        two_brands["shared"],
    )
    with SessionLocal() as session:
        creator = build_creator(session, handle=f"race{uuid.uuid4().hex[:12]}")
        session.add(creator)
        session.commit()
        creator_ids = (creator.id, creator.account_id)
    two_brands["accounts"].append(creator_ids[1])
    holding, release = threading.Event(), threading.Event()

    def hand_over_slowly() -> None:
        # As hand_over does: the brand's row lock, then its owner moves.
        with SessionLocal() as session:
            brand = session.scalars(
                select(Brand).where(Brand.id == brand_id).with_for_update()
            ).one()
            holding.set()
            release.wait(10)
            brand.account_id = new_owner
            session.commit()

    def place() -> None:
        with SessionLocal() as session:
            if side == "a creator blocks the brand":
                account = session.get_one(Account, creator_ids[1])
                block_service.block(session, account, None, brand_id, NOW)
            else:
                account = session.get_one(Account, two_brands["accounts"][-2])
                block_service.block(session, account, brand_id, creator_ids[0], NOW)

    mover = threading.Thread(target=hand_over_slowly)
    mover.start()
    holding.wait(10)
    placer = threading.Thread(target=place)
    placer.start()
    placer.join(1)
    waited = placer.is_alive()
    release.set()
    mover.join(10)
    placer.join(10)

    with SessionLocal() as session:
        rows = session.scalars(
            select(AccountBlock).where(
                or_(
                    AccountBlock.blocker_account_id == creator_ids[1],
                    AccountBlock.blocked_account_id == creator_ids[1],
                )
            )
        ).all()
        pairs = {(r.blocker_account_id, r.blocked_account_id) for r in rows}
        session.execute(
            delete(AccountBlock).where(AccountBlock.id.in_([r.id for r in rows]))
        )
        session.execute(delete(Creator).where(Creator.id == creator_ids[0]))
        session.commit()
    assert waited
    assert old_owner not in {a for pair in pairs for a in pair}, pairs
    assert len(pairs) == 1


# --- a team change begun before somebody's role changed (C21) ------------------------


@pytest.fixture
def no_team_codes(monkeypatch):
    monkeypatch.setattr(team_service.step_ups, "consume", lambda *args, **kwargs: None)


def while_held(hold: Callable[[Any], Any], work: Callable[[Any], Any]) -> Any:
    """`work` begins, waits for what `hold` has locked and changed, and goes on
    once that is committed. What it returned, or raised."""
    result: list[Any] = []
    with SessionLocal() as holding:
        hold(holding)
        holding.flush()
        waiting = threading.Thread(target=lambda: result.extend(run_together([work])))
        waiting.start()
        waiting.join(timeout=1)
        assert waiting.is_alive(), result  # it waits
        holding.commit()
    waiting.join(timeout=30)
    assert result, "never finished"
    return result[0]


def as_admin(world) -> uuid.UUID:
    """The first brand's shared member, made an admin; their membership."""
    member_id = world["members"][0][0]
    with SessionLocal() as session:
        session.get_one(BrandMember, member_id).role = "admin"
        session.commit()
    return member_id


def by_the_admin(world, change: Callable[[Any, BrandAccess, Account], Any]):
    """`change`, let in while they were still an admin."""

    def work(session):
        access = BrandAccess(session.get_one(Brand, world["brands"][0]), "admin")
        return change(session, access, session.get_one(Account, world["shared"]))

    return work


@pytest.mark.parametrize("what", ["invite", "revoke", "change_role", "remove"])
def test_an_admin_removed_while_they_wait_changes_no_team(
    two_brands, no_team_codes, what
):
    admin_id, other_id = as_admin(two_brands), two_brands["members"][0][1]
    changes = {
        "invite": lambda db, access, actor: team_service.invite(
            db, access, actor, unique_test_phone(), "finance", "Meena", None, NOW
        ),
        "revoke": lambda db, access, actor: team_service.revoke_invite(
            db, access, actor, uuid.uuid4(), NOW
        ),
        "change_role": lambda db, access, actor: team_service.change_role(
            db, access, actor, other_id, "finance", None, NOW
        ),
        "remove": lambda db, access, actor: team_service.remove(
            db, access, actor, other_id, None, NOW
        ),
    }

    def remove_the_admin(session):
        team_service.lock_brand(session, two_brands["brands"][0])
        session.get_one(BrandMember, admin_id).removed_at = NOW

    result = while_held(remove_the_admin, by_the_admin(two_brands, changes[what]))

    assert isinstance(result, TeamChangeNotAllowed), result


@pytest.mark.parametrize("what", ["change_role", "remove"])
def test_a_member_made_an_admin_while_an_admin_waits_is_left_alone(
    two_brands, no_team_codes, what
):
    """Only the owner changes or removes an admin, and only with a code."""
    as_admin(two_brands)
    other_id = two_brands["members"][0][1]

    def change(db, access, actor):
        if what == "remove":
            return team_service.remove(db, access, actor, other_id, None, NOW)
        return team_service.change_role(db, access, actor, other_id, "finance", None, NOW)

    def promote(session):
        team_service.lock_brand(session, two_brands["brands"][0])
        session.get_one(BrandMember, other_id).role = "admin"

    result = while_held(promote, by_the_admin(two_brands, change))

    assert isinstance(result, TeamChangeNotAllowed), result
    with SessionLocal() as session:
        member = session.get_one(BrandMember, other_id)
        assert (member.role, member.removed_at) == ("admin", None)


@pytest.mark.parametrize("what", ["change_role", "remove", "offer"])
def test_a_member_erased_as_they_are_changed_is_waited_for(
    two_brands, no_team_codes, what
):
    """An erasure holds the account, then deletes the membership: a change that
    held the membership first would wait for the account, and it for that."""
    other_id, other_account = two_brands["members"][0][1], two_brands["accounts"][3]
    started = threading.Event()

    def erase(session):
        session.get_one(Account, other_account, with_for_update=True)
        started.set()
        time.sleep(1)
        session.execute(delete(BrandMember).where(BrandMember.id == other_id))
        session.commit()
        return "erased"

    def change(session):
        started.wait(timeout=10)
        access = BrandAccess(session.get_one(Brand, two_brands["brands"][0]), "owner")
        owner = session.get_one(Account, two_brands["owners"][0])
        if what == "remove":
            return team_service.remove(session, access, owner, other_id, None, NOW)
        if what == "offer":
            return handover_service.offer(
                session,
                access,
                owner,
                other_id,
                "Priya",
                None,
                NOW - timedelta(days=30),
                NOW,
            )
        return team_service.change_role(
            session, access, owner, other_id, "finance", None, NOW
        )

    erased, changed = run_together([erase, change])

    assert erased == "erased", erased
    assert isinstance(changed, TeamMemberNotFound), changed
