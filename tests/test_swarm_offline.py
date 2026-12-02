"""The travel swarm on the offline (scripted) model, against the real travel MCP server.

The script plays every agent; the tools, the cost total and the rain check are real.
"""
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from agentic_solutions.common.mcp_client import InProcessMcpClient
from agentic_solutions.mcp_servers.travel.server import TRAVEL_UNAVAILABLE, build_server
from agentic_solutions.mcp_servers.travel.store import ACTIVITIES, TravelStore
from agentic_solutions.web.registry import PATTERNS, BuildContext, offline_factory
from fakes import make_guard

pytestmark = pytest.mark.anyio
SPEC = PATTERNS["swarm"]
ASK_SAMPLE, WINTER, SUMMER = SPEC.samples
OUTDOOR = {name for _id, name, _area, _kind, indoor, *_ in ACTIVITIES if not indoor}


@pytest.fixture
async def swarm():
    async with InProcessMcpClient(build_server(TravelStore()), unavailable=TRAVEL_UNAVAILABLE) as client:
        graph = SPEC.build(BuildContext(offline_factory("swarm", 0), InMemorySaver(), make_guard(), travel=client))

        class Thread:
            def __init__(self, name):
                self.cfg = {"configurable": {"thread_id": name}}

            async def send(self, text):
                await graph.ainvoke(Command(resume=text), self.cfg)
                snapshot = await graph.aget_state(self.cfg)
                assert snapshot.next == ("ask",), snapshot.next  # every message ends waiting for the user
                return snapshot.values

        async def thread(name):
            await graph.ainvoke(SPEC.start_input(), {"configurable": {"thread_id": name}})
            return Thread(name)

        yield thread


def chosen_handoffs(values, turn=None):
    return [(h["from"], h["to"]) for h in values.get("handoffs") or []
            if h["chosen"] and (turn is None or h["turn"] == turn)]


def rainy_outdoor(report):
    return [(day["date"], name) for day in report["days"] if day["weather"] and day["weather"]["rainy"]
            for name in OUTDOOR if name in " ".join((day["morning"], day["afternoon"], day["evening"]))]


async def test_sample_1_asks_then_plans(swarm):
    t = await swarm("ask")
    values = await t.send(ASK_SAMPLE)
    question = values["messages"][-1].content.lower()
    assert values["messages"][-1].type == "ai" and not values.get("brief") and not values.get("reports")
    for detail in ("from", "dates", "people", "budget"):
        assert detail in question, detail

    values = await t.send("From Johannesburg, 2 people, 14–18 July 2027, budget R30,000")
    assert {k: values["brief"][k] for k in ("origin", "start_date", "nights", "travellers", "budget_zar")} == {
        "origin": "JNB", "start_date": "2027-07-14", "nights": 4, "travellers": 2, "budget_zar": 30000}
    assert [r["turn"] for r in values["reports"]] == [1]
    assert values["reports"][0]["report"]["days"]


async def test_winter_sample_shows_both_handoffs(swarm):
    values = await (await swarm("winter")).send(WINTER)
    assert chosen_handoffs(values) == [("budget", "hotel"), ("budget", "itinerary"),
                                       ("itinerary", "activities"), ("budget", "itinerary")]
    report = values["reports"][-1]["report"]
    assert any(day["weather"]["rainy"] for day in report["days"])  # the rain check had something to check
    assert rainy_outdoor(report) == []
    assert report["costs"]["within_budget"] is True and not report["limit_reached"]
    # Hotel saves what Budget asked for, no more than it needs to: a good hotel and a realistic total.
    assert report["hotel"]["stars"] >= 4
    assert 0.6 * report["costs"]["budget"] < report["costs"]["total"] <= report["costs"]["budget"]
    assert report["changes"] == [{k: h[k] for k in ("from", "to", "reason")}
                                 for h in values["handoffs"] if h["chosen"]]


async def test_summer_sample_has_no_rain_swap(swarm):
    values = await (await swarm("summer")).send(SUMMER)
    assert values["brief"]["origin"] == "LON"
    assert ("itinerary", "activities") not in chosen_handoffs(values)
    report = values["reports"][-1]["report"]
    assert rainy_outdoor(report) == [] and report["costs"]["within_budget"] is True


async def test_followup_offline(swarm):
    t = await swarm("followup")
    replaced = (await t.send(WINTER))["reports"][-1]["report"]["hotel"]
    values = await t.send("Swap the hotel for something in the City Bowl")
    assert [r["turn"] for r in values["reports"]] == [0, 1]
    report = values["reports"][-1]["report"]
    assert report["hotel"]["area"] == "City Bowl" and report["hotel"]["id"] != replaced["id"]
    assert report["hotel"]["stars"] >= 4
    assert {h["area"] for h in values["hotel"]["options"]} == {"City Bowl"}  # Hotel searched the area asked for
    assert chosen_handoffs(values, turn=1)[0] == ("itinerary", "hotel")
    assert rainy_outdoor(report) == [] and report["costs"]["within_budget"] is True


async def test_followup_question_is_answered_in_text(swarm):
    t = await swarm("question")
    await t.send(WINTER)
    values = await t.send("How much does the trip cost?")
    assert len(values["reports"]) == 1 and chosen_handoffs(values, turn=1) == []
    assert values["messages"][-1].type == "ai" and "R" in values["messages"][-1].content
