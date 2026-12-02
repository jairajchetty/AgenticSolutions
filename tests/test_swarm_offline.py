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
from agentic_solutions.web.offline.scripts import _trip_details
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


# ---- Offline Intake reads natural answers (final review I-2) ----------------------------------

TRIP = {"origin": "JNB", "start_date": "2027-07-14", "nights": 4, "travellers": 2, "budget_zar": 30000}


def brief_of(values):
    return {k: values["brief"][k] for k in TRIP}


def question_of(values):
    assert values["messages"][-1].type == "ai" and not values.get("reports")
    return values["messages"][-1].content


@pytest.mark.parametrize("text", [
    "budget R30,000", "R30,000", "R30 000", "R30000", "R30k", "r 30k", "30,000 rand", "30 000 ZAR",
    "My budget is R30 000", "R30,000 budget", "about 30k", "a budget of 30 000", "budget: 30000",
    "30,000 budget, 14–18 July 2027", "14–18 July 2027 budget 30 000",
])
def test_budget_amounts_are_read_in_full(text):
    assert _trip_details(text)["budget_zar"] == 30000


@pytest.mark.parametrize("text", ["Johannesburg", "Joburg", "JNB", "jhb", "We fly from Joburg"])
def test_a_city_name_alone_is_the_origin(text):
    assert _trip_details(text, missing=("origin",))["origin"] == "JNB"


@pytest.mark.parametrize("text", ["2", "2 people", "two of us", "Two.", "for two", "2 adults"])
def test_a_short_answer_is_the_number_of_travellers(text):
    assert _trip_details(text, missing=("travellers",))["travellers"] == 2


def test_a_lone_number_is_not_guessed_when_it_could_mean_two_details():
    assert _trip_details("2", missing=("travellers", "budget_zar")) == {}


def test_dates_and_numbers_are_not_read_as_a_budget():
    assert "budget_zar" not in _trip_details("14–18 July 2027 for 2 people")
    assert _trip_details("for 14–18 July 2027") == {"start_date": "2027-07-14", "nights": 4}
    assert "travellers" not in _trip_details("for two weeks")
    for price in ("a hotel under R1,800 a night", "dinners under R400 per person", "R2k pp"):
        assert "budget_zar" not in _trip_details(price), price


async def test_sample_1_then_a_full_natural_answer_plans(swarm):
    t = await swarm("natural")
    await t.send(ASK_SAMPLE)
    values = await t.send("Johannesburg, 2 people, 14–18 July 2027, R30,000")
    assert brief_of(values) == TRIP and values["reports"][-1]["report"]["days"]


async def test_spaced_thousands_budget_is_read_in_full(swarm):
    values = await (await swarm("spaced")).send(
        "Plan a trip to Cape Town from Johannesburg for 2 people, 14–18 July 2027. My budget is R30 000")
    assert brief_of(values) == TRIP


async def test_missing_budget_then_the_amount_alone_plans(swarm):
    t = await swarm("budget-later")
    await t.send(ASK_SAMPLE)
    question = question_of(await t.send("From Johannesburg, 2 people, 14-18 July 2027"))
    assert question == "To plan your Cape Town trip I still need your budget in rand."
    values = await t.send("R30,000")
    assert brief_of(values) == TRIP and values["reports"]


async def test_answers_in_pieces_are_combined(swarm):
    t = await swarm("pieces")
    await t.send(ASK_SAMPLE)
    question = question_of(await t.send("Joburg"))
    assert "flying from" not in question and "dates" in question and "budget" in question
    question = question_of(await t.send("14–18 July 2027"))
    assert question == ("To plan your Cape Town trip I still need how many people are travelling "
                        "and your budget in rand.")
    question = question_of(await t.send("two of us"))
    assert question == "To plan your Cape Town trip I still need your budget in rand."
    values = await t.send("R30k")
    assert brief_of(values) == TRIP and values["reports"]


async def test_a_nightly_price_in_a_followup_is_a_hotel_change_not_a_new_budget(swarm):
    t = await swarm("nightly")
    await t.send(WINTER)
    values = await t.send("Swap the hotel for something under R3,000 a night")
    assert chosen_handoffs(values, turn=1)[0] == ("itinerary", "hotel")
    assert values["brief"]["budget_zar"] == 30000


async def test_an_ambiguous_number_is_asked_about_not_guessed(swarm):
    t = await swarm("ambiguous")
    await t.send(ASK_SAMPLE)
    await t.send("From Durban, 14–18 July 2027")
    values = await t.send("2")
    assert "how many people" in question_of(values) and "budget" in question_of(values)
    assert not values.get("brief")
