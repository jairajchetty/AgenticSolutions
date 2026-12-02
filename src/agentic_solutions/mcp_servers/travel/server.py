"""The Cape Town travel data as an MCP server: six read-only tools over a deterministic store.

Problems come back as MCP tool errors with a plain message the model can act on.
"""
from __future__ import annotations

import logging
from typing import Any

import anyio
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field, ValidationError

from .store import TravelError, TravelStore

log = logging.getLogger(__name__)

INSTRUCTIONS = (
    "Cape Town travel data: flights, hotels, weather, activities, restaurants and a trip cost "
    "calculator. All prices are in South African rand (ZAR). All tools are read-only."
)
READ_ONLY = ToolAnnotations(readOnlyHint=True)
INTERNAL_ERROR = "The travel service could not complete this request."
TRAVEL_UNAVAILABLE = "Error: the travel service is unavailable."


class CostItem(BaseModel):
    label: str = Field(description="What the cost is for, for example 'Flights' or 'Hotel, 4 nights'.")
    amount_zar: float = Field(description="The price of one unit, in rand.")
    quantity: int = Field(1, description="How many units.")


class TravelServer(FastMCP):
    """FastMCP whose tool errors are plain: a TravelError keeps its message, a schema
    rejection keeps FastMCP's validation text, anything else is logged and generic."""

    async def call_tool(self, name: str, arguments: dict[str, Any]):
        try:
            return await super().call_tool(name, arguments)
        except ToolError as err:
            cause = err.__cause__
            if isinstance(cause, TravelError):
                raise ToolError(str(cause)) from cause
            if isinstance(cause, ValidationError):
                problems = "; ".join(f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}"
                                     for e in cause.errors())
                raise ToolError(f"Invalid arguments for {name}: {problems}.") from cause
            if cause is None:
                raise
            log.exception("travel tool %s failed", name, exc_info=cause)
            raise ToolError(INTERNAL_ERROR) from cause


def build_server(store: TravelStore, *, host: str = "127.0.0.1", port: int = 8768) -> FastMCP:
    server = TravelServer("travel", instructions=INSTRUCTIONS, host=host, port=port, stateless_http=True)

    async def run(fn, *args) -> Any:
        return await anyio.to_thread.run_sync(fn, *args)

    @server.tool(annotations=READ_ONLY)
    async def search_flights(
        origin: str = Field(description="Departure airport: JNB, DUR or LON."),
        depart_date: str = Field(description="Outbound date, YYYY-MM-DD."),
        return_date: str = Field(description="Return date, YYYY-MM-DD."),
        travellers: int = Field(description="Number of travellers."),
    ) -> dict[str, Any]:
        """Return flights to Cape Town and back, cheapest first, with the fare per person."""
        return await run(store.search_flights, origin, depart_date, return_date, travellers)

    @server.tool(annotations=READ_ONLY)
    async def search_hotels(
        check_in: str = Field(description="Check-in date, YYYY-MM-DD."),
        check_out: str = Field(description="Check-out date, YYYY-MM-DD."),
        travellers: int = Field(description="Number of travellers."),
        max_price_per_night: int | None = Field(None, description="Highest price per night, in rand."),
        area: str | None = Field(None, description="A Cape Town area, for example 'V&A Waterfront'."),
    ) -> dict[str, Any]:
        """Return hotels for the stay, with the price per night and the total."""
        return await run(store.search_hotels, check_in, check_out, travellers, max_price_per_night, area)

    @server.tool(annotations=READ_ONLY)
    async def get_forecast(
        start_date: str = Field(description="First day, YYYY-MM-DD."),
        days: int = Field(description="How many days, 1 to 14."),
    ) -> dict[str, Any]:
        """Return the daily weather forecast for Cape Town."""
        return await run(store.get_forecast, start_date, days)

    @server.tool(annotations=READ_ONLY)
    async def search_activities(
        area: str | None = Field(None, description="A Cape Town area."),
        indoor: bool | None = Field(None, description="True for indoor activities, false for outdoor."),
        kind: str | None = Field(None, description="The kind of activity, for example 'nature'."),
        date: str | None = Field(None, description="Only activities open on this date, YYYY-MM-DD."),
    ) -> dict[str, Any]:
        """Return things to do in Cape Town, with prices and opening days."""
        return await run(store.search_activities, area, indoor, kind, date)

    @server.tool(annotations=READ_ONLY)
    async def search_restaurants(
        area: str | None = Field(None, description="A Cape Town area."),
        cuisine: str | None = Field(None, description="A cuisine, for example 'seafood'."),
        price_level: int | None = Field(None, description="Price level, 1 (cheap) to 3 (expensive)."),
    ) -> dict[str, Any]:
        """Return restaurants, with the typical price per person."""
        return await run(store.search_restaurants, area, cuisine, price_level)

    @server.tool(annotations=READ_ONLY)
    async def calculate_trip_cost(
        items: list[CostItem] = Field(description="The costs to add up."),
        budget_zar: int = Field(description="The trip budget, in rand."),
    ) -> dict[str, Any]:
        """Add up the costs and compare the total with the budget."""
        return await run(store.calculate_trip_cost, [i.model_dump() for i in items], budget_zar)

    return server
