"""The travel MCP server: its six read-only tools, reached through the Studio's in-process client."""

import pytest

from agentic_solutions.common.mcp_client import InProcessMcpClient
from agentic_solutions.mcp_servers.travel.server import TRAVEL_UNAVAILABLE, build_server
from agentic_solutions.mcp_servers.travel.store import TravelStore

pytestmark = pytest.mark.anyio

TOOLS = {"search_flights", "search_hotels", "get_forecast", "search_activities",
         "search_restaurants", "calculate_trip_cost"}
FLIGHT = {"origin": "JNB", "depart_date": "2027-07-14", "return_date": "2027-07-18", "travellers": 2}


@pytest.fixture
async def client():
    async with InProcessMcpClient(build_server(TravelStore()), unavailable=TRAVEL_UNAVAILABLE) as c:
        yield c


async def test_lists_the_six_tools():
    server = build_server(TravelStore())
    tools = await server.list_tools()
    assert {t.name for t in tools} == TOOLS
    assert all(t.annotations.readOnlyHint for t in tools)


async def test_tool_returns_store_result(client):
    assert await client.call("search_flights", FLIGHT) == TravelStore().search_flights(**FLIGHT)


async def test_cost_items_are_accepted(client):
    items = [{"label": "Flights", "amount_zar": 4000.0, "quantity": 2}]
    assert await client.call("calculate_trip_cost", {"items": items, "budget_zar": 20000}) == \
        TravelStore().calculate_trip_cost(items, 20000)


async def test_tool_error_is_plain(client):
    result = await client.call("search_flights", {**FLIGHT, "origin": "CPT"})
    assert isinstance(result, str) and result.startswith("Error:")
    assert "JNB, DUR or LON" in result
    assert "Error executing tool" not in result


async def test_bad_arguments_are_plain(client):
    result = await client.call("get_forecast", {"start_date": "2027-07-14", "days": "x"})
    assert isinstance(result, str) and result.startswith("Error:")
