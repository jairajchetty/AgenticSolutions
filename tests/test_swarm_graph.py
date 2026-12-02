"""The travel swarm, part 1: the trip file, Intake, the five parallel researchers and the join."""
import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from agentic_solutions.agents.swarm_agent.graph import (
    AGENTS, EDGE_LABELS, LAYOUT, MAX_HANDOFFS, MAX_ROUNDS, PEERS, RESEARCHERS, build_graph)
from agentic_solutions.mcp_servers.travel.store import TravelError, TravelStore
from agentic_solutions.web.runner import run_events
from agentic_solutions.web.topology import graph_topology

pytestmark = pytest.mark.anyio

STORE = TravelStore()
BRIEF = {"origin": "JNB", "start_date": "2027-07-14", "nights": 4, "travellers": 2, "budget_zar": 30000,
         "interests": []}
RESULT_KEYS = ("flights", "hotel", "forecast", "activities", "restaurants")


class FakeTravel:
    """The travel MCP client, answered by a real TravelStore; errors come back as "Error: ..." text."""

    def __init__(self):
        self.calls = []

    async def call(self, tool, args):
        self.calls.append((tool, args))
        try:
            return getattr(STORE, tool)(**args)
        except (TravelError, TypeError) as err:
            return f"Error: {err}"


class RecordingModel:
    """Each agent's replies come from its own queue, routed by the system prompt's `Agent: <name>` line.

    An agent with no reply left answers "Done." with no tool call.
    """

    def __init__(self, replies=None):
        self.replies = {agent: list(queue) for agent, queue in (replies or {}).items()}
        self.calls = []  # (agent, messages, bound tool names, tool_choice)

    def bind_tools(self, tools, tool_choice=None, **_):
        return _Bound(self, [t.name for t in tools], tool_choice)

    def agents_called(self):
        return [agent for agent, *_ in self.calls]


class _Bound:
    def __init__(self, parent, tools, choice):
        self.parent, self.tools, self.choice = parent, tools, choice

    async def ainvoke(self, messages, config=None):
        agent = messages[0].content.splitlines()[0].removeprefix("Agent: ")
        self.parent.calls.append((agent, list(messages), self.tools, self.choice))
        queue = self.parent.replies.get(agent) or []
        return queue.pop(0) if queue else AIMessage("Done.")


def call(name, args=None, id_="c1"):
    return AIMessage("", tool_calls=[{"name": name, "args": args or {}, "id": id_}])


async def start(model, travel=None):
    g = build_graph(travel=travel or FakeTravel(), checkpointer=InMemorySaver(), llm_factory=lambda: model)
    cfg = {"configurable": {"thread_id": "t"}}
    await g.ainvoke({"messages": []}, cfg)
    return g, cfg


def test_constants_match_the_plan():
    assert AGENTS == ("intake", "flight", "hotel", "weather", "activities", "restaurants", "budget", "itinerary")
    assert RESEARCHERS == AGENTS[1:6]
    assert PEERS == {"intake": RESEARCHERS + ("ask",),
                     "flight": ("join", "budget"), "hotel": ("join", "budget"), "activities": ("join", "budget"),
                     "restaurants": ("join", "budget"), "weather": ("join",),
                     "budget": ("flight", "hotel", "activities", "restaurants", "itinerary"),
                     "itinerary": ("activities", "restaurants", "hotel", "flight", "intake", "ask")}
    assert (MAX_HANDOFFS, MAX_ROUNDS) == (6, 3)


def _topology():
    return graph_topology(build_graph(travel=FakeTravel()), EDGE_LABELS, LAYOUT)


def test_topology_draws_allowed_moves_only():
    edges = {(e["source"], e["target"]) for e in _topology()["edges"]}
    for agent in AGENTS:
        assert {t for s, t in edges if s == agent} == set(PEERS[agent]), agent
    assert ("join", "budget") in edges
    assert ("__start__", "ask") in edges


def test_edge_labels_cover_conditional_edges():
    conditional = {(e["source"], e["target"]) for e in _topology()["edges"] if e["conditional"]}
    assert conditional == set(EDGE_LABELS)
    assert all(short and rule for short, rule in EDGE_LABELS.values())


def test_layout_places_every_node():
    nodes = {n["id"] for n in _topology()["nodes"]}
    assert nodes == set(LAYOUT["positions"])
    assert LAYOUT["positions"]["join"] == (500, 380)
    assert [LAYOUT["positions"][r] for r in RESEARCHERS] == [(100, 250), (300, 250), (500, 250), (700, 250),
                                                              (900, 250)]


async def test_intake_asks_when_details_are_missing():
    model = RecordingModel({"intake": [AIMessage("Where are you flying from, when, how many, and your budget?")]})
    g, cfg = await start(model)
    await g.ainvoke(Command(resume="Plan a 5-day trip to Cape Town"), cfg)
    state = await g.aget_state(cfg)
    assert state.next == ("ask",)
    assert state.values["active_agent"] == "intake"
    assert model.agents_called() == ["intake"]
    assert all(state.values.get(k) is None for k in RESULT_KEYS)
    assert state.values["messages"][-1].content.startswith("Where are you flying from")
    assert state.values["turn_starts"] == [0]


async def test_intake_brief_starts_all_five_in_one_step():
    model = RecordingModel({"intake": [call("set_brief", BRIEF)]})
    g, cfg = await start(model)
    steps: dict[str, list[int]] = {}
    async for _mode, event in g.astream(Command(resume="From JNB, 2 people, 14-18 July 2027, R30,000"), cfg,
                                        stream_mode=["debug"]):
        if event["type"] == "task":
            steps.setdefault(event["payload"]["name"], []).append(event["step"])
    assert len({steps[r][0] for r in RESEARCHERS}) == 1
    assert steps["join"] == [steps["flight"][0] + 1]
    values = (await g.aget_state(cfg)).values
    assert values["brief"]["origin"] == "JNB" and values["brief"]["nights"] == 4
    assert all(values[k] and values[k]["summary"] for k in RESULT_KEYS)
    assert values["tasks"] == {}


async def test_bad_brief_is_refused_plainly():
    model = RecordingModel({"intake": [call("set_brief", {**BRIEF, "origin": "CPT"}),
                                       AIMessage("Which city are you flying from: Johannesburg, Durban or London?")]})
    g, cfg = await start(model)
    await g.ainvoke(Command(resume="Cape Town trip from Cape Town"), cfg)
    state = await g.aget_state(cfg)
    second = [msgs for agent, msgs, *_ in model.calls if agent == "intake"][1]
    refusal = next(m for m in second if m.type == "tool")
    assert all(code in refusal.content for code in ("JNB", "DUR", "LON"))
    assert state.values.get("brief") is None
    assert state.next == ("ask",)
    assert state.values["messages"][-1].content.startswith("Which city")


async def test_researcher_keeps_first_option_when_model_submits_nothing():
    model = RecordingModel({"intake": [call("set_brief", BRIEF)]})
    g, cfg = await start(model)
    await g.ainvoke(Command(resume="Go"), cfg)
    hotel = (await g.aget_state(cfg)).values["hotel"]
    options = STORE.search_hotels("2027-07-14", "2027-07-18", 2)["hotels"]
    assert hotel["options"] == options
    assert hotel["chosen"] == options[0]
    assert hotel["summary"]


async def test_lane_events():
    model = RecordingModel({"intake": [call("set_brief", BRIEF)]})
    g, cfg = await start(model)
    lanes: dict[str, list[dict]] = {}
    async for _mode, event in g.astream(Command(resume="Go"), cfg, stream_mode=["custom"]):
        if event.get("type") == "lane":
            lanes.setdefault(event["agent"], []).append(event)
    assert set(lanes) == set(RESEARCHERS)
    for agent, events in lanes.items():
        statuses = [e["status"] for e in events]
        assert statuses[0] == "running" and statuses[-1] == "done" and statuses.count("done") == 1, agent
        assert events[-1]["summary"], agent
    log = (await g.aget_state(cfg)).values["lane_log"]
    assert {(e["agent"], e["status"], e["turn"]) for e in log} == {(r, "done", 0) for r in RESEARCHERS}


async def test_researcher_work_stays_out_of_messages():
    flight_args = {"origin": "JNB", "depart_date": "2027-07-14", "return_date": "2027-07-18", "travellers": 2}
    options = STORE.search_flights(**flight_args)["flights"]
    pick = options[1]
    model = RecordingModel({
        "intake": [call("set_brief", BRIEF)],
        "flight": [call("search_flights", flight_args, "f1"),
                   call("submit", {"option_ids": [pick["id"]], "summary": "Second cheapest"}, "f2")],
    })
    g, cfg = await start(model)
    await g.ainvoke(Command(resume="Go"), cfg)
    values = (await g.aget_state(cfg)).values
    assert all(m.type == "human" or (m.type == "ai" and not m.tool_calls) for m in values["messages"])
    work = values["work"]["flight"]
    assert [m.type for m in work] == ["ai", "tool", "ai", "tool"]
    assert work[0].tool_calls[0]["name"] == "search_flights"
    assert values["flights"]["chosen"] == pick and values["flights"]["summary"] == "Second cheapest"
    assert values["flights"]["options"] == options


async def test_runner_edges_smoke():
    """A smoke test of the swarm's edge events through the runner. Each researcher is one step, so this
    cannot tell the runner's topology-based source from its last-node fallback; test_runner's
    test_parallel_branches_draw_only_topology_edges covers that."""
    flight_args = {"origin": "JNB", "depart_date": "2027-07-14", "return_date": "2027-07-18", "travellers": 2}
    model = RecordingModel({  # Flight takes extra tool rounds inside its one step
        "intake": [call("set_brief", BRIEF)],
        "flight": [call("search_flights", flight_args, "f1"), call("search_flights", flight_args, "f2"),
                   call("submit", {"option_ids": ["nope"], "summary": "x"}, "f3")],
    })
    g = build_graph(travel=FakeTravel(), checkpointer=InMemorySaver(), llm_factory=lambda: model)
    edges = {(e["source"], e["target"]) for e in graph_topology(g)["edges"]}
    cfg = {"configurable": {"thread_id": "r"}}
    _ = [e async for e in run_events(g, {"messages": []}, cfg, thread_id="r", mode="offline", resumed=False,
                                     edges=edges)]
    ev = [e async for e in run_events(g, Command(resume="Go"), cfg, thread_id="r", mode="offline", resumed=True,
                                      edges=edges)]
    pairs = [(e["source"], e["target"]) for e in ev if e["type"] == "edge"]
    assert {("intake", r) for r in RESEARCHERS} <= set(pairs)
    assert [s for s, t in pairs if t == "budget"] == ["join"]
    assert ev[-1]["status"] == "paused"
