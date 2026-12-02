from datetime import date, timedelta

import pytest

from agentic_solutions.mcp_servers.travel.store import TravelError, TravelStore

JULY = ("2027-07-14", "2027-07-18")


@pytest.fixture
def store():
    return TravelStore()


def test_same_inputs_same_results(store):
    calls = [
        lambda: store.search_flights("JNB", "2027-03-08", "2027-03-12", 2),
        lambda: store.search_hotels("2027-03-08", "2027-03-12", 2),
        lambda: store.get_forecast("2027-03-08", 5),
        lambda: store.search_activities(indoor=True),
        lambda: store.search_restaurants(area="Waterfront"),
    ]
    for call in calls:
        assert call() == call()


def test_flights_by_origin(store):
    jnb = store.search_flights("JNB", "2027-03-08", "2027-03-12", 2)["flights"]
    lon = store.search_flights("LON", "2027-03-08", "2027-03-12", 2)["flights"]
    assert min(f["fare_pp"] for f in lon) > 4 * max(f["fare_pp"] for f in jnb)
    for flights in (jnb, lon):
        assert 1 <= len(flights) <= 5
        fares = [f["fare_pp"] for f in flights]
        assert fares == sorted(fares)
        assert all(f["total"] == f["fare_pp"] * 2 for f in flights)
        assert all(
            {"id", "airline", "depart", "return", "stops", "fare_pp", "total"} <= f.keys()
            for f in flights
        )


def _cheapest(store, origin, depart, back):
    return store.search_flights(origin, depart, back, 1)["flights"][0]["fare_pp"]


def test_peak_and_weekend_cost_more(store):
    assert _cheapest(store, "JNB", "2027-12-20", "2027-12-24") > _cheapest(
        store, "JNB", "2027-03-08", "2027-03-12"
    )
    # 2027-03-08 is a Monday; 2027-03-12 a Friday, 2027-03-14 a Sunday.
    assert _cheapest(store, "JNB", "2027-03-12", "2027-03-16") > _cheapest(
        store, "JNB", "2027-03-08", "2027-03-12"
    )
    night = {
        d: store.search_hotels(d, (date.fromisoformat(d) + timedelta(days=1)).isoformat(), 2)
        for d in ("2027-03-08", "2027-03-12", "2027-03-13")
    }
    for mon, fri, sat in zip(*(night[d]["hotels"] for d in ("2027-03-08", "2027-03-12", "2027-03-13"))):
        assert mon["id"] == fri["id"] == sat["id"]
        assert fri["total"] > mon["total"]
        assert sat["total"] > mon["total"]


def test_winter_is_wetter(store):
    def share(months):
        days = []
        d = date(2027, 1, 1)
        while d.year == 2027:
            if d.month in months:
                days.append(d)
            d += timedelta(days=1)
        rainy = 0
        for i in range(0, len(days), 14):
            chunk = days[i : i + 14]
            # chunks are contiguous only within a month run; forecast by date regardless
            for day in chunk:
                rainy += store.get_forecast(day.isoformat(), 1)["days"][0]["rainy"]
        return rainy / len(days)

    assert share({6, 7, 8}) >= 3 * share({12, 1, 2})
    trip = store.get_forecast("2027-07-14", 5)["days"]
    assert len(trip) == 5
    assert any(d["rainy"] for d in trip)
    assert all({"date", "conditions", "high", "low", "rain_chance", "rainy"} <= d.keys() for d in trip)


def test_filters(store):
    acts = store.search_activities(indoor=True)["activities"]
    assert acts and all(a["indoor"] for a in acts)
    everything = store.search_activities()["activities"]
    assert sum(not a["indoor"] for a in everything) >= 3
    assert sum(a["indoor"] for a in everything) >= 6
    assert len(everything) == 20
    hotels = store.search_hotels(*JULY, 2, area="Camps Bay")["hotels"]
    assert len(hotels) >= 2 and all(h["area"] == "Camps Bay" for h in hotels)
    capped = store.search_hotels(*JULY, 2, max_price_per_night=1800)["hotels"]
    assert len(capped) >= 3 and all(h["nightly"] <= 1800 for h in capped)
    assert len(store.search_hotels(*JULY, 2)["hotels"]) == 12
    assert len(store.search_restaurants()["restaurants"]) == 20
    cuisine = store.search_restaurants(cuisine="Seafood")["restaurants"]
    assert cuisine and all(r["cuisine"] == "Seafood" for r in cuisine)


def test_activity_closed_on_date(store):
    closed = [
        a["id"]
        for day in range(1, 8)
        for a in store.search_activities(date=f"2027-03-0{day}")["activities"]
        if a["closed"]
    ]
    assert closed
    assert not any(a["closed"] for a in store.search_activities()["activities"])


def test_errors_are_plain(store):
    with pytest.raises(TravelError, match="JNB, DUR or LON"):
        store.search_flights("CPT", *JULY, 2)
    with pytest.raises(TravelError):
        store.search_flights("JNB", "2027-07-18", "2027-07-14", 2)
    with pytest.raises(TravelError):
        store.search_hotels("2027-07-18", "2027-07-14", 2)
    for days in (0, 15):
        with pytest.raises(TravelError):
            store.get_forecast("2027-07-14", days)
    for n in (0, 9):
        with pytest.raises(TravelError):
            store.search_flights("JNB", *JULY, n)
        with pytest.raises(TravelError):
            store.search_hotels(*JULY, n)
    with pytest.raises(TravelError, match="YYYY-MM-DD"):
        store.get_forecast("14 July", 3)


def test_trip_cost(store):
    items = [
        {"label": "Flights", "amount_zar": 2450, "quantity": 2},
        {"label": "Hotel", "amount_zar": 7200, "quantity": 1},
    ]
    out = store.calculate_trip_cost(items, 10000)
    assert out["total"] == 12100
    assert out["difference"] == -2100
    assert out["within_budget"] is False
    assert out["budget"] == 10000
    assert [line["label"] for line in out["lines"]] == ["Flights", "Hotel"]
    assert store.calculate_trip_cost(items, 12100)["within_budget"] is True


def test_july_trip_is_over_budget_with_top_hotel_only(store):
    flight = store.search_flights("JNB", *JULY, 2)["flights"][0]["total"]
    hotels = store.search_hotels(*JULY, 2)["hotels"]
    assert hotels[0]["nights"] == 4
    top = max(h["stars"] for h in hotels)
    for h in hotels:
        if h["stars"] == top:
            assert flight + h["total"] > 30000
    assert flight + min(h["total"] for h in hotels) < 30000


def test_london_trip_is_affordable(store):
    flight = store.search_flights("LON", "2027-02-10", "2027-02-13", 2)["flights"][0]["total"]
    hotel = min(h["total"] for h in store.search_hotels("2027-02-10", "2027-02-13", 2)["hotels"])
    assert flight + hotel < 60000
