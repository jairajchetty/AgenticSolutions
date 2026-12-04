"""The swarm's model-facing tools.

* Each researcher gets one travel search, which wraps the travel MCP server's tool of the same
  name, and `submit`, which records its choice.
* Intake gets `set_brief`, checked here before the fan-out starts.
* Budget and Itinerary get one `transfer_to_<peer>` per peer they may hand off to, and
  Itinerary gets `write_report`.

A travel result reaches the model as compact JSON; a tool error reaches it as text starting
"Error:", so it can correct itself. The nodes read `submit` and `set_brief` calls themselves.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field, ValidationError

from agentic_solutions.common.mcp_client import McpClient
from agentic_solutions.mcp_servers.travel.store import MAX_FORECAST_DAYS, ORIGINS

MAX_NIGHTS = MAX_FORECAST_DAYS - 1  # a trip of N nights needs a forecast for N + 1 days
MAX_TRAVELLERS = 8
SUBMIT = "submit"
SET_BRIEF = "set_brief"
WRITE_REPORT = "write_report"
TRANSFER = "transfer_to_"


class FlightArgs(BaseModel):
    origin: str = Field(description="Departure airport: JNB, DUR or LON.")
    depart_date: str = Field(description="Outbound date, YYYY-MM-DD.")
    return_date: str = Field(description="Return date, YYYY-MM-DD.")
    travellers: int = Field(description="Number of travellers.")


class HotelArgs(BaseModel):
    check_in: str = Field(description="Check-in date, YYYY-MM-DD.")
    check_out: str = Field(description="Check-out date, YYYY-MM-DD.")
    travellers: int = Field(description="Number of travellers.")
    max_price_per_night: int | None = Field(None, description="Highest price per night, in rand.")
    area: str | None = Field(None, description="A Cape Town area, for example 'Camps Bay'.")


class ForecastArgs(BaseModel):
    start_date: str = Field(description="First day, YYYY-MM-DD.")
    days: int = Field(description="How many days, 1 to 14.")


class ActivityArgs(BaseModel):
    area: str | None = Field(None, description="A Cape Town area.")
    indoor: bool | None = Field(None, description="True for indoor activities, false for outdoor.")
    kind: str | None = Field(None, description="The kind of activity, for example 'museum'.")
    date: str | None = Field(None, description="Only activities open on this date, YYYY-MM-DD.")


class RestaurantArgs(BaseModel):
    area: str | None = Field(None, description="A Cape Town area.")
    cuisine: str | None = Field(None, description="A cuisine, for example 'Seafood'.")
    price_level: int | None = Field(None, description="Price level, 1 (cheap) to 3 (expensive).")


# researcher -> (travel tool, its arguments, description, the result's list key)
SEARCHES: dict[str, tuple[str, type[BaseModel], str, str]] = {
    "flight": ("search_flights", FlightArgs,
               "Return flights to Cape Town and back, cheapest first, with the fare per person and the total.",
               "flights"),
    "hotel": ("search_hotels", HotelArgs,
              "Hotels for the stay, with the price per night and the total for the stay.", "hotels"),
    "weather": ("get_forecast", ForecastArgs, "The daily weather forecast for Cape Town.", "days"),
    "activities": ("search_activities", ActivityArgs,
                   "Things to do in Cape Town: area, kind, indoor or outdoor, price per person, hours, "
                   "and whether it is closed on the given date.", "activities"),
    "restaurants": ("search_restaurants", RestaurantArgs,
                    "Restaurants, with cuisine, area, price per person and the meals they serve.", "restaurants"),
}


class SubmitArgs(BaseModel):
    option_ids: list[str] = Field(description="The ids of the options you chose, from your search results.")
    summary: str = Field(description="One short line for the team, for example 'Kestrel Air, R2,450 pp return'.")


class BriefArgs(BaseModel):
    origin: str = Field(description="Departure airport: JNB (Johannesburg), DUR (Durban) or LON (London).")
    start_date: str = Field(description="The day the trip starts, YYYY-MM-DD.")
    nights: int = Field(description=f"Nights in Cape Town, 1 to {MAX_NIGHTS}. A trip from the 14th to the 18th is 4 nights.")
    travellers: int = Field(description="Number of travellers, 1 to 8.")
    budget_zar: int = Field(description="The whole trip's budget, in rand.")
    interests: list[str] = Field(default_factory=list, description="What the travellers enjoy, if they said.")


def _validation_error(name: str):
    def handle(err: ValidationError) -> str:
        problems = "; ".join(f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}" for e in err.errors())
        return f"Error: invalid arguments for {name}: {problems}."
    return handle


def travel_tool(client: McpClient, agent: str) -> BaseTool:
    """The researcher's one search, run on the travel MCP server."""
    name, schema, description, _key = SEARCHES[agent]

    async def run(**kwargs: Any) -> str:
        result = await client.call(name, kwargs)
        return result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, separators=(",", ":"))

    return StructuredTool.from_function(coroutine=run, name=name, description=description, args_schema=schema,
                                        handle_validation_error=_validation_error(name))


def _recorded(**_: Any) -> str:
    return "Recorded."


submit_tool = StructuredTool.from_function(
    func=_recorded, name=SUBMIT, args_schema=SubmitArgs,
    description="Record your choice: the ids of the options you chose and a one-line summary. This ends your turn.")

set_brief_tool = StructuredTool.from_function(
    func=_recorded, name=SET_BRIEF, args_schema=BriefArgs,
    description="Save the trip brief once the user has given every detail. Never guess a detail.")


class TransferArgs(BaseModel):
    reason: str = Field(description="Why you hand off, in one short line, for example 'R4,000 over budget'.")
    request: str = Field(description="What the next agent should do, for example 'find a hotel under R1,800 a night'.")


def transfer_tool(peer: str) -> BaseTool:
    """The handoff to `peer`; the node turns the call into `Command(goto=peer)`."""
    return StructuredTool.from_function(
        func=_recorded, name=f"{TRANSFER}{peer}", args_schema=TransferArgs,
        description=f"Hand the trip to {peer.capitalize()}, with your reason and a clear request. This ends your turn.")


class DayPlan(BaseModel):
    date: str = Field(description="The day, YYYY-MM-DD, as in the forecast.")
    morning: str = Field(description="An activity or meal, with its area.")
    afternoon: str = Field(description="An activity or meal, with its area.")
    evening: str = Field(description="An activity or meal, with its area.")


class ReportArgs(BaseModel):
    summary: str = Field(description="One line that sums up the trip.")
    days: list[DayPlan] = Field(description="One entry per day of the trip, in order.")
    notes: list[str] = Field(default_factory=list, description="Short tips for the travellers.")
    unresolved: list[str] = Field(default_factory=list, description="Anything the team could not settle.")


report_tool = StructuredTool.from_function(
    func=_recorded, name=WRITE_REPORT, args_schema=ReportArgs,
    description="Write the trip report: the summary, the plan for each day, notes and anything unresolved. "
                "Flights, the hotel, the costs and the weather are added from the trip file.")


def parse_report(args: dict) -> ReportArgs | str:
    """The report's arguments, or a plain error the model can act on."""
    try:
        return ReportArgs.model_validate(args)
    except ValidationError as err:
        return _validation_error(WRITE_REPORT)(err)


class BriefError(ValueError):
    """The brief cannot be used; the message says why, in plain words."""


def validate_brief(args: dict) -> dict:
    """The brief as stored in the trip file, with its end date; raise BriefError if a detail is wrong."""
    problems = []
    origin = str(args.get("origin", "")).strip().upper()
    if origin not in ORIGINS:
        places = ", ".join(f"{code} ({city})" for code, city in ORIGINS.items())
        problems.append(f"the origin must be one of {places}; Cape Town is the destination")
    try:
        start = date.fromisoformat(str(args.get("start_date")))
    except ValueError:
        start = None
        problems.append("the start date must be written as YYYY-MM-DD")

    def whole(key: str, low: int, high: int | None, what: str) -> int | None:
        value = args.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < low or (high and value > high):
            problems.append(what)
            return None
        return value

    nights = whole("nights", 1, MAX_NIGHTS, f"nights must be a whole number from 1 to {MAX_NIGHTS}")
    travellers = whole("travellers", 1, MAX_TRAVELLERS, f"travellers must be a whole number from 1 to {MAX_TRAVELLERS}")
    budget = whole("budget_zar", 1, None, "the budget must be a whole number of rand above 0")
    interests = args.get("interests") or []
    if not isinstance(interests, list) or not all(isinstance(i, str) for i in interests):
        problems.append("interests must be a list of words")
    if problems:
        raise BriefError("Error: " + "; ".join(problems) + ". Ask the user rather than guessing.")
    return {"origin": origin, "start_date": start.isoformat(), "end_date": (start + timedelta(days=nights)).isoformat(),
            "nights": nights, "travellers": travellers, "budget_zar": budget, "interests": interests}


def default_search(agent: str, brief: dict) -> dict:
    """The arguments a researcher's search runs with when its model never searched."""
    if agent == "flight":
        return {"origin": brief["origin"], "depart_date": brief["start_date"], "return_date": brief["end_date"],
                "travellers": brief["travellers"]}
    if agent == "hotel":
        return {"check_in": brief["start_date"], "check_out": brief["end_date"], "travellers": brief["travellers"]}
    if agent == "weather":
        return {"start_date": brief["start_date"], "days": min(brief["nights"] + 1, MAX_FORECAST_DAYS)}
    return {}
