"""The mock travel data: a fixed Cape Town catalogue with deterministic prices and weather.

Nothing is stored and nothing is random. Every varying value (fares, rain,
conditions) comes from a SHA-256 of a descriptive key, so the same question
always gets the same answer. All hotels, airlines, places and restaurants are
fictional.

Money is whole rands. Every method returns a plain dict that serialises to
JSON, with dates as ISO `YYYY-MM-DD` strings. Bad input raises `TravelError`
with a message that is safe to show to a person.
"""
from __future__ import annotations

import hashlib
from datetime import date, timedelta

ORIGINS = {"JNB": "Johannesburg", "DUR": "Durban", "LON": "London"}
MAX_FORECAST_DAYS = 14
MAX_TRAVELLERS = 8
MAX_NIGHTS = 30
MAX_FLIGHTS = 5

# Whole-rand base return fare per person, before airline, season and weekend factors.
BASE_FARE = {"JNB": 2000, "DUR": 2200, "LON": 11000}
# (airline, price factor)
AIRLINES = [
    ("Kestrel Air", 0.92),
    ("Protea Wings", 1.00),
    ("Karoo Connect", 1.06),
    ("Table Bay Airways", 1.12),
]
RAIN_CHANCE = [10, 10, 15, 30, 50, 65, 65, 60, 40, 25, 15, 10]  # percent, by month
HIGH = [27, 27, 25, 23, 20, 18, 18, 18, 19, 22, 24, 26]
LOW = [17, 17, 16, 13, 11, 9, 8, 9, 10, 12, 14, 16]

# id, name, area, stars, base nightly rate (Monday, no season), amenities
HOTELS = [
    ("H01", "The Kestrel Residence", "Camps Bay", 5, 10000, ["pool", "spa", "sea view", "breakfast"]),
    ("H02", "Oakridge Manor", "Constantia", 5, 9000, ["pool", "spa", "vineyard", "breakfast"]),
    ("H03", "Lionsgate Grand", "Waterfront", 5, 8200, ["pool", "gym", "harbour view", "breakfast"]),
    ("H04", "Bakoven Beach House", "Camps Bay", 4, 4400, ["pool", "sea view", "breakfast"]),
    ("H05", "Signal Court Hotel", "City Bowl", 4, 3600, ["gym", "restaurant", "wifi"]),
    ("H06", "Atlantic Seaboard Lodge", "Sea Point", 4, 3200, ["pool", "sea view", "wifi"]),
    ("H07", "Harbour Lantern Inn", "Hout Bay", 3, 1700, ["breakfast", "wifi", "parking"]),
    ("H08", "Woodstock Loft Rooms", "Woodstock", 3, 1500, ["wifi", "kitchenette"]),
    ("H09", "Surfers' Rest Guesthouse", "Muizenberg", 3, 1400, ["breakfast", "wifi", "beach access"]),
    ("H10", "Gardens Corner Hotel", "City Bowl", 3, 1800, ["restaurant", "wifi", "parking"]),
    ("H11", "Seaview Backpackers", "Sea Point", 2, 800, ["wifi", "shared kitchen"]),
    ("H12", "Campsite Cabins", "Camps Bay", 3, 1600, ["wifi", "parking", "garden"]),
]

# id, name, area, kind, indoor, price per person, hours, closed weekdays (Mon=0)
ACTIVITIES = [
    ("A01", "Lionhead Ridge Hike", "City Bowl", "hike", False, 0, "06:00-17:00", []),
    ("A02", "Summit Cable Car", "City Bowl", "sightseeing", False, 420, "08:00-18:00", []),
    ("A03", "Bakoven Beach Day", "Camps Bay", "beach", False, 0, "00:00-24:00", []),
    ("A04", "Penguin Cove Visit", "Muizenberg", "wildlife", False, 190, "08:00-17:00", []),
    ("A05", "Hout Bay Seal Cruise", "Hout Bay", "boat", False, 350, "09:00-16:00", [0]),
    ("A06", "Cape Point Drive", "Constantia", "scenic drive", False, 250, "06:00-17:00", []),
    ("A07", "Waterfront Wheel", "Waterfront", "sightseeing", False, 160, "10:00-21:00", []),
    ("A08", "Muizenberg Surf Lesson", "Muizenberg", "water sport", False, 450, "08:00-15:00", [6]),
    ("A09", "Heritage Museum", "City Bowl", "museum", True, 120, "09:00-17:00", [0]),
    ("A10", "Contemporary Art Gallery", "Woodstock", "gallery", True, 150, "10:00-17:00", [0, 6]),
    ("A11", "Aquarium of the Two Oceans", "Waterfront", "aquarium", True, 260, "09:30-18:00", []),
    ("A12", "Constantia Wine Tasting", "Constantia", "wine", True, 300, "10:00-17:00", [6]),
    ("A13", "Woodstock Design Market", "Woodstock", "market", True, 0, "09:00-15:00", [0, 1, 2, 3, 4]),
    ("A14", "Sea Point Day Spa", "Sea Point", "spa", True, 650, "09:00-19:00", []),
    ("A15", "Slave Lodge Archive Tour", "City Bowl", "history", True, 100, "09:00-16:00", [6]),
    ("A16", "Cooking Class: Cape Malay", "City Bowl", "cooking", True, 520, "11:00-15:00", [6]),
    ("A17", "Harbour Craft Brewery Tour", "Hout Bay", "tasting", True, 280, "12:00-20:00", [0]),
    ("A18", "Science Centre", "Waterfront", "museum", True, 140, "09:00-17:00", [0]),
    ("A19", "Constantia Spice Farm Tour", "Constantia", "tour", False, 210, "09:00-16:00", [6]),
    ("A20", "Camps Bay Sunset Sail", "Camps Bay", "boat", False, 480, "16:00-20:00", [1]),
]

# id, name, area, cuisine, price level (1-3), price per person
RESTAURANTS = [
    ("R01", "Salt & Fynbos", "Camps Bay", "Seafood", 3, 620),
    ("R02", "The Tide Table", "Waterfront", "Seafood", 3, 560),
    ("R03", "Ouma's Kitchen", "Constantia", "Cape Malay", 2, 280),
    ("R04", "Spice Route Canteen", "City Bowl", "Cape Malay", 2, 240),
    ("R05", "Vine & Ember", "Constantia", "Steakhouse", 3, 640),
    ("R06", "Braai Republic", "Woodstock", "Braai", 1, 180),
    ("R07", "Harbour Fish Shack", "Hout Bay", "Seafood", 1, 170),
    ("R08", "Kloof Street Pasta", "City Bowl", "Italian", 2, 260),
    ("R09", "Mango Leaf", "Sea Point", "Thai", 2, 230),
    ("R10", "Sunrise Bakery", "Muizenberg", "Cafe", 1, 110),
    ("R11", "Lantern Tapas", "Sea Point", "Spanish", 2, 300),
    ("R12", "Oyster Bar No. 9", "Waterfront", "Seafood", 3, 580),
    ("R13", "Woodstock Pizza Works", "Woodstock", "Italian", 1, 150),
    ("R14", "Bay View Grill", "Camps Bay", "Steakhouse", 3, 600),
    ("R15", "Green Table", "City Bowl", "Vegetarian", 2, 210),
    ("R16", "Surf Shack Cafe", "Muizenberg", "Cafe", 1, 120),
    ("R17", "Cedar & Sesame", "Sea Point", "Middle Eastern", 2, 250),
    ("R18", "Masala Lane", "Woodstock", "Indian", 1, 160),
    ("R19", "Chef's Pantry", "Constantia", "Fine dining", 3, 780),
    ("R20", "Dockside Braai House", "Hout Bay", "Braai", 2, 270),
]


class TravelError(ValueError):
    """The request cannot be answered; the message says why, in plain words."""


def _hash(key: str) -> int:
    return int(hashlib.sha256(key.encode()).hexdigest(), 16)


def _date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise TravelError(f"Dates must be written as YYYY-MM-DD, not {value!r}.") from None


def _travellers(n: int) -> int:
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= MAX_TRAVELLERS:
        raise TravelError(f"Travellers must be a whole number from 1 to {MAX_TRAVELLERS}.")
    return n


def _season(d: date) -> float:
    if d.month in (12, 1):
        return 1.35
    if d.month in (6, 7, 8):
        return 0.85
    return 1.0


def _rain_chance(d: date) -> int:
    return RAIN_CHANCE[d.month - 1]


def _is_rainy(d: date) -> bool:
    return _hash(f"rain:{d.isoformat()}") % 100 < _rain_chance(d)


class TravelStore:
    """Cape Town travel data. Stateless: every call is a pure function of its arguments."""

    def search_flights(self, origin: str, depart_date: str, return_date: str, travellers: int) -> dict:
        if origin not in ORIGINS:
            raise TravelError("Flights are available from JNB, DUR or LON only.")
        depart, back = _date(depart_date), _date(return_date)
        if back < depart:
            raise TravelError("The return date cannot be before the departure date.")
        n = _travellers(travellers)
        factor = _season(depart) * (1.15 if depart.weekday() in (4, 6) else 1.0)
        flights = []
        for i, (airline, airline_factor) in enumerate(AIRLINES):
            jitter = 0.97 + (_hash(f"fare:{origin}:{depart_date}:{return_date}:{airline}") % 7) / 100
            fare = round(BASE_FARE[origin] * airline_factor * factor * jitter)
            stops = 0 if origin != "LON" and i < 2 else 1
            flights.append(
                {
                    "id": f"F-{origin}-{depart_date}-{i + 1}",
                    "airline": airline,
                    "depart": depart.isoformat(),
                    "return": back.isoformat(),
                    "stops": stops,
                    "fare_pp": fare,
                    "total": fare * n,
                }
            )
        flights.sort(key=lambda f: (f["fare_pp"], f["id"]))
        return {"flights": flights[:MAX_FLIGHTS]}

    def search_hotels(
        self,
        check_in: str,
        check_out: str,
        travellers: int,
        max_price_per_night: int | None = None,
        area: str | None = None,
    ) -> dict:
        start, end = _date(check_in), _date(check_out)
        if end <= start:
            raise TravelError("The check-out date must be after the check-in date.")
        nights = (end - start).days
        if nights > MAX_NIGHTS:
            raise TravelError(f"Stays are limited to {MAX_NIGHTS} nights.")
        _travellers(travellers)
        hotels = []
        for hid, name, h_area, stars, base, amenities in HOTELS:
            if area is not None and h_area.lower() != area.lower():
                continue
            nightly = round(base * _season(start))
            if max_price_per_night is not None and nightly > max_price_per_night:
                continue
            total = 0
            for k in range(nights):
                night = start + timedelta(days=k)
                weekend = 1.2 if night.weekday() in (4, 5) else 1.0
                total += round(base * _season(night) * weekend)
            hotels.append(
                {
                    "id": hid,
                    "name": name,
                    "area": h_area,
                    "stars": stars,
                    "nightly": nightly,
                    "nights": nights,
                    "total": total,
                    "amenities": list(amenities),
                }
            )
        hotels.sort(key=lambda h: (-h["stars"], h["id"]))
        return {"hotels": hotels}

    def get_forecast(self, start_date: str, days: int) -> dict:
        start = _date(start_date)
        if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_FORECAST_DAYS:
            raise TravelError(f"The forecast covers 1 to {MAX_FORECAST_DAYS} days.")
        out = []
        for k in range(days):
            d = start + timedelta(days=k)
            rainy = _is_rainy(d)
            h = _hash(f"weather:{d.isoformat()}")
            if rainy:
                conditions = "Rain"
            else:
                conditions = ("Sunny", "Partly cloudy", "Windy", "Sunny")[h % 4]
            out.append(
                {
                    "date": d.isoformat(),
                    "conditions": conditions,
                    "high": HIGH[d.month - 1] + (h >> 8) % 3 - (2 if rainy else 0),
                    "low": LOW[d.month - 1] + (h >> 16) % 3 - 1,
                    "rain_chance": _rain_chance(d),
                    "rainy": rainy,
                }
            )
        return {"days": out}

    def search_activities(
        self,
        area: str | None = None,
        indoor: bool | None = None,
        kind: str | None = None,
        date: str | None = None,  # noqa: A002 - the tool's argument name
    ) -> dict:
        weekday = _date(date).weekday() if date is not None else None
        out = []
        for aid, name, a_area, a_kind, a_indoor, price, hours, closed_days in ACTIVITIES:
            if area is not None and a_area.lower() != area.lower():
                continue
            if indoor is not None and a_indoor != indoor:
                continue
            if kind is not None and a_kind.lower() != kind.lower():
                continue
            out.append(
                {
                    "id": aid,
                    "name": name,
                    "area": a_area,
                    "kind": a_kind,
                    "indoor": a_indoor,
                    "price_pp": price,
                    "hours": hours,
                    "closed": weekday is not None and weekday in closed_days,
                }
            )
        return {"activities": out}

    def search_restaurants(
        self, area: str | None = None, cuisine: str | None = None, price_level: int | None = None
    ) -> dict:
        out = []
        for rid, name, r_area, r_cuisine, level, price in RESTAURANTS:
            if area is not None and r_area.lower() != area.lower():
                continue
            if cuisine is not None and r_cuisine.lower() != cuisine.lower():
                continue
            if price_level is not None and level != price_level:
                continue
            meals = ["breakfast", "lunch"] if r_cuisine == "Cafe" else ["lunch", "dinner"]
            out.append(
                {
                    "id": rid,
                    "name": name,
                    "area": r_area,
                    "cuisine": r_cuisine,
                    "price_level": level,
                    "price_pp": price,
                    "meals": meals,
                }
            )
        return {"restaurants": out}

    def calculate_trip_cost(self, items: list[dict], budget_zar: int) -> dict:
        if not items:
            raise TravelError("Add at least one item to cost.")
        lines, total = [], 0
        for item in items:
            try:
                label = str(item["label"])
                amount = round(item["amount_zar"])
                quantity = int(item.get("quantity", 1))
            except (KeyError, TypeError, ValueError):
                raise TravelError("Each item needs a label, an amount_zar and a quantity.") from None
            if amount < 0 or quantity < 1:
                raise TravelError(f"{label}: the amount cannot be negative and the quantity must be at least 1.")
            subtotal = amount * quantity
            total += subtotal
            lines.append({"label": label, "amount_zar": amount, "quantity": quantity, "subtotal": subtotal})
        budget = round(budget_zar)
        return {
            "lines": lines,
            "total": total,
            "budget": budget,
            "difference": budget - total,
            "within_budget": total <= budget,
        }
