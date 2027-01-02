"""City figures for public pages: counts and medians, five or nothing (D-078).

Each test uses a city name of its own, so rows other tests leave in the
database can never change its counts.
"""

import random
import string
import uuid
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.modules.auth.models.account import Account
from app.modules.profiles.models import CreatorPackage
from tests.factories import build_brand, build_campaign, build_creator
from tests.rate_reports import withhold

PUBLISHED = datetime(2026, 9, 1, tzinfo=UTC)
URL = "/api/v1/cities"


def city_name() -> str:
    return "Testur " + "".join(random.choices(string.ascii_lowercase, k=10))


def creator(
    db: Session,
    city: str,
    *,
    niches: tuple[str, ...] = ("food",),
    published: bool = True,
    reel_price: int | None = None,
    suspended: bool = False,
):
    row = build_creator(
        db,
        handle=f"c{uuid.uuid4().hex[:12]}",
        city=city,
        niches=list(niches),
        passport_published_at=PUBLISHED if published else None,
        rate_card_public_at=PUBLISHED if reel_price is not None else None,
    )
    db.add(row)
    db.flush()
    if reel_price is not None:
        db.add(
            CreatorPackage(
                creator_id=row.id,
                platform="instagram",
                format="reel",
                title="One reel",
                price_paise=reel_price,
                delivery_days=5,
                position=0,
            )
        )
    if suspended:
        account = db.get(Account, row.account_id)
        account.suspended_at = PUBLISHED
        account.suspension_reason = "fake_profile"
    db.flush()
    return row


def figures(client: TestClient, city: str) -> dict:
    response = client.get(f"{URL}/{city}/figures")
    assert response.status_code == 200, response.text
    return response.json()


def niche_count(body: dict, niche: str) -> int | None:
    return next(
        row["creators"] for row in body["creators_by_niche"] if row["niche"] == niche
    )


# --- five or nothing ---------------------------------------------------------------------


def test_four_creators_are_not_enough_to_say(client, db):
    city = city_name()
    for _ in range(4):
        creator(db, city)

    body = figures(client, city)

    assert body["published_creators"] is None
    assert niche_count(body, "food") is None
    assert body["min_count"] == 5


def test_five_creators_are_counted(client, db):
    city = city_name()
    for _ in range(5):
        creator(db, city, niches=("food", "fashion"))

    body = figures(client, city)

    assert body["published_creators"] == 5
    assert niche_count(body, "food") == 5
    assert niche_count(body, "fashion") == 5
    assert niche_count(body, "travel") is None


def test_only_published_and_active_creators_count(client, db):
    city = city_name()
    for _ in range(4):
        creator(db, city)
    creator(db, city, published=False)
    creator(db, city, suspended=True)

    assert figures(client, city)["published_creators"] is None


def test_a_hidden_creator_counts_nowhere_in_their_city(client, db):
    """Hidden by an admin on a court's order: not in a count, a price or the list."""
    city = city_name()
    people = [creator(db, city, reel_price=600_000) for _ in range(5)]

    withhold(db, "creator", people[0].id, people[0].account_id, lifted=True)
    assert figures(client, city)["published_creators"] == 5
    withhold(db, "creator", people[0].id, people[0].account_id)

    body = figures(client, city)
    assert body["published_creators"] is None
    assert niche_count(body, "food") is None
    assert body["asking_prices"] == []
    assert city not in [row["city"] for row in client.get(URL).json()]


def test_a_median_is_to_the_nearest_hundred_rupees(client, db):
    city = city_name()
    for price in (100_000, 200_000, 345_678, 400_000, 500_000):
        creator(db, city, reel_price=price)

    assert figures(client, city)["asking_prices"][0]["median_paise"] == 350_000


def test_cities_match_whatever_the_case_or_spaces(client, db):
    city = city_name()
    for spelling in (city, city.upper(), f"  {city}  ", city, city.lower()):
        creator(db, spelling)

    body = figures(client, city.title())

    assert body["published_creators"] == 5
    assert body["city"] == city  # the spelling most creators used


def test_a_city_nobody_has_joined_answers_with_nothing_to_say(client):
    body = figures(client, city_name())

    assert body["published_creators"] is None
    assert body["open_campaigns"] is None
    assert body["asking_prices"] == []


# --- asking prices -------------------------------------------------------------------------


def test_the_median_asking_price_needs_five_published_rate_cards(client, db):
    city = city_name()
    for price in (400_000, 500_000, 600_000, 700_000):
        creator(db, city, reel_price=price)
    creator(db, city)  # published Passport, prices kept private

    assert figures(client, city)["asking_prices"] == []

    creator(db, city, reel_price=2_000_000)
    assert figures(client, city)["asking_prices"] == [
        {
            "platform": "instagram",
            "format": "reel",
            "creators": 5,
            "median_paise": 600_000,
            "currency": "INR",
        }
    ]


# --- open campaigns ------------------------------------------------------------------------


def test_open_campaigns_in_the_city_are_counted_from_five(client, db):
    city = city_name()
    for _ in range(4):
        db.add(build_campaign(db, cities=[city.upper()]))
    db.add(build_campaign(db, cities=[city], status="closed"))
    db.flush()
    assert figures(client, city)["open_campaigns"] is None

    db.add(build_campaign(db, cities=["Madurai", city]))
    db.flush()
    assert figures(client, city)["open_campaigns"] == 5


@pytest.mark.parametrize("hidden", ["campaign", "brand"])
def test_a_hidden_campaign_is_not_open_demand(client, db, hidden):
    city = city_name()
    brand = build_brand(db)
    db.add(brand)
    db.flush()
    fifth = build_campaign(db, brand_id=brand.id, cities=[city])
    db.add_all([fifth, *(build_campaign(db, cities=[city]) for _ in range(4))])
    db.flush()
    subject = fifth.id if hidden == "campaign" else brand.id

    withhold(db, hidden, subject, brand.account_id, lifted=True)
    assert figures(client, city)["open_campaigns"] == 5
    withhold(db, hidden, subject, brand.account_id)
    assert figures(client, city)["open_campaigns"] is None


def test_a_campaign_past_its_closing_day_is_not_open_demand(client, db, clock):
    """Open means still taking creators (D-180): its Tamil Nadu closing day not
    ended. Five still open and two past their day: five are counted."""
    city = city_name()
    clock.now = datetime(2026, 9, 20, 20, 0, tzinfo=UTC)  # the 21st in Tamil Nadu
    for close_on in [None, None, date(2026, 9, 21), date(2026, 9, 21), date(2026, 10, 1)]:
        db.add(build_campaign(db, cities=[city], applications_close_on=close_on))
    for close_on in [date(2026, 9, 20), date(2026, 9, 19)]:
        db.add(build_campaign(db, cities=[city], applications_close_on=close_on))
    db.flush()

    assert figures(client, city)["open_campaigns"] == 5


# --- the list of cities --------------------------------------------------------------------


def test_the_list_holds_only_cities_with_five_creators(client, db):
    big, small = city_name(), city_name()
    for _ in range(5):
        creator(db, big)
    for _ in range(4):
        creator(db, small)

    response = client.get(URL)

    assert response.status_code == 200
    listed = {row["city"]: row["published_creators"] for row in response.json()}
    assert listed.get(big) == 5
    assert small not in listed


# --- caching and refusals ------------------------------------------------------------------


@pytest.mark.parametrize("path", ["", "/Coimbatore/figures"])
def test_an_unchanged_answer_costs_nothing_to_read_again(client, path):
    first = client.get(URL + path)
    assert first.headers["Cache-Control"] == "public, max-age=3600"

    again = client.get(URL + path, headers={"If-None-Match": first.headers["ETag"]})

    assert again.status_code == 304
    assert again.content == b""


def test_no_login_is_needed(client):
    assert client.get(f"{URL}/Coimbatore/figures").status_code == 200


@pytest.mark.parametrize("city", ["C", "Chennai1", "<script>", "a" * 61])
def test_something_that_is_not_a_city_name_is_refused(client, city):
    assert client.get(f"{URL}/{city}/figures").status_code == 422
