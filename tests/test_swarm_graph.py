"""The travel swarm: the trip file, Intake, the parallel researchers, the join, Budget, Itinerary and handoffs."""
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


async def test_empty_last_search_keeps_earlier_results_and_the_choice():
    camps_bay = STORE.search_restaurants(area="Camps Bay")["restaurants"]
    pick = camps_bay[0]
    model = RecordingModel({
        "intake": [call("set_brief", BRIEF)],
        "restaurants": [AIMessage("", tool_calls=[
                            {"name": "search_restaurants", "args": {"area": "Camps Bay"}, "id": "r1"},
                            {"name": "search_restaurants", "args": {"area": "V&A Waterfront"}, "id": "r2"}]),
                        call("submit", {"option_ids": [pick["id"]], "summary": "Seafood in Camps Bay"}, "r3")],
    })
    g, cfg = await start(model)
    await g.ainvoke(Command(resume="Go"), cfg)
    values = (await g.aget_state(cfg)).values
    assert STORE.search_restaurants(area="V&A Waterfront")["restaurants"] == []
    assert values["restaurants"]["chosen"] == [pick]
    assert values["restaurants"]["options"] == camps_bay
    assert values["restaurants"]["summary"] == "Seafood in Camps Bay"
    log = [e for e in values["lane_log"] if e["agent"] == "restaurants"]
    assert log[-1]["status"] == "done"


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


# ---- Part 2: Budget, Itinerary, handoffs, the report and follow-ups ----

FORECAST = STORE.get_forecast("2027-07-14", 5)["days"]
RAINY = next(d["date"] for d in FORECAST if d["rainy"])
OUTDOOR = next(a["name"] for a in STORE.search_activities()["activities"] if not a["indoor"])


def report_call(id_="r1", days=None, unresolved=None):
    days = days or [{"date": d["date"], "morning": "Free morning", "afternoon": "Lunch in town",
                     "evening": "Dinner near the hotel"} for d in FORECAST]
    return call("write_report", {"summary": "Five days in Cape Town.", "days": days, "notes": ["Pack a jacket."],
                                 "unresolved": unresolved or []}, id_)


def transfer(peer, id_="t1", reason="Over budget.", request="Find something cheaper."):
    return call(f"transfer_to_{peer}", {"reason": reason, "request": request}, id_)


async def plan(model, travel=None):
    """Start a thread and send the first message, which Intake turns into the brief."""
    model.replies.setdefault("intake", []).insert(0, call("set_brief", BRIEF))
    g, cfg = await start(model, travel)
    await g.ainvoke(Command(resume="From JNB, 2 people, 14-18 July 2027, R30,000"), cfg)
    return g, cfg


def after_fanout(model):
    """The agents called after the fan-out's researchers, in order."""
    called = model.agents_called()
    return called[called.index("budget"):]


def chosen(values):
    return [(h["from"], h["to"]) for h in values["handoffs"] if h["chosen"]]


async def test_budget_hands_off_when_over_and_hotel_returns_to_budget():
    model = RecordingModel({"budget": [transfer("hotel", request="Find a hotel under R2,000 a night.")],
                            "itinerary": [report_call()]})
    g, cfg = await plan(model)
    values = (await g.aget_state(cfg)).values
    assert after_fanout(model) == ["budget", "hotel", "budget", "itinerary"]
    hotel_prompt = next(msgs for agent, msgs, *_ in model.calls[::-1] if agent == "hotel")
    assert "under R2,000" in hotel_prompt[1].content  # the task reached Hotel's trip file
    moves = [(h["from"], h["to"], h["chosen"]) for h in values["handoffs"]]
    assert moves[:2] == [("budget", "hotel", True), ("hotel", "budget", False)]
    assert chosen(values) == [("budget", "hotel")]  # Hotel -> Budget is fixed, so it doesn't count
    assert "hotel" not in values["tasks"]  # Hotel cleared its task on the way back
    hotel_lanes = [e for e in values["lane_log"] if e["agent"] == "hotel"]
    assert [e["status"] for e in hotel_lanes] == ["done", "done"]


async def test_researcher_with_a_task_goes_to_budget_not_join():
    model = RecordingModel({"budget": [transfer("flight")], "itinerary": [report_call()]})
    g, cfg = await plan(model)
    history = [s async for s in g.aget_state_history(cfg)]
    names = [t.name for s in reversed(history) for t in s.tasks]
    revision = names.index("flight", names.index("budget"))
    assert names[revision + 1] == "budget" and "join" not in names[revision:]
    assert "flight" not in (await g.aget_state(cfg)).values["tasks"]


async def test_budget_total_comes_from_the_tool():
    travel = FakeTravel()
    model = RecordingModel({"itinerary": [report_call()]})
    g, cfg = await plan(model, travel)
    values = (await g.aget_state(cfg)).values
    n = BRIEF["travellers"]
    flight, hotel = values["flights"]["chosen"], values["hotel"]["chosen"]
    items = [{"label": f"Flights: {flight['airline']}", "amount_zar": flight["fare_pp"], "quantity": n},
             {"label": f"Hotel: {hotel['name']}", "amount_zar": hotel["total"], "quantity": 1},
             *({"label": f"Activity: {a['name']}", "amount_zar": a["price_pp"], "quantity": n}
               for a in values["activities"]["chosen"]),
             *({"label": f"Meal: {r['name']}", "amount_zar": r["price_pp"], "quantity": n}
               for r in values["restaurants"]["chosen"])]
    expected = STORE.calculate_trip_cost(items, BRIEF["budget_zar"])
    assert values["costs"] == expected
    assert [t for t, _ in travel.calls].count("calculate_trip_cost") == 1
    budget_tools = {tuple(tools) for agent, _m, tools, _c in model.calls if agent == "budget"}
    assert budget_tools == {("transfer_to_flight", "transfer_to_hotel", "transfer_to_activities",
                             "transfer_to_restaurants", "transfer_to_itinerary")}


async def test_rainy_outdoor_report_is_refused():
    bad_days = [{"date": d["date"], "morning": OUTDOOR if d["date"] == RAINY else "Free morning",
                 "afternoon": "Lunch", "evening": "Dinner"} for d in FORECAST]
    model = RecordingModel({"itinerary": [report_call("bad", days=bad_days),
                                          transfer("activities", reason="Rain", request="Indoor options please."),
                                          report_call("good")]})
    g, cfg = await plan(model)
    values = (await g.aget_state(cfg)).values
    assert after_fanout(model) == ["budget", "itinerary", "itinerary", "activities", "budget", "itinerary"]
    second = [msgs for agent, msgs, *_ in model.calls if agent == "itinerary"][1]
    refusal = next(m for m in second if m.type == "tool" and m.tool_call_id == "bad")
    assert RAINY in refusal.content and OUTDOOR in refusal.content
    assert len(values["reports"]) == 1
    assert all(OUTDOOR not in day["morning"] for day in values["reports"][0]["report"]["days"])


async def test_limit_forces_a_report_with_unresolved():
    model = RecordingModel({"budget": [transfer("hotel", f"b{i}") for i in range(MAX_HANDOFFS + 1)],
                            "itinerary": [report_call()]})
    g, cfg = await plan(model)
    values = (await g.aget_state(cfg)).values
    assert after_fanout(model) == ["budget", "hotel"] * MAX_HANDOFFS + ["budget", "itinerary"]
    assert len(chosen(values)) == MAX_HANDOFFS
    assert (values["handoffs"][-1]["to"], values["handoffs"][-1]["chosen"]) == ("itinerary", False)
    _agent, _msgs, tools, choice = model.calls[-1]
    assert (tools, choice) == (["write_report"], "write_report")
    report = values["reports"][-1]["report"]
    assert report["limit_reached"] is True and report["unresolved"]


async def test_two_transfers_take_the_first():
    both = AIMessage("", tool_calls=[{"name": "transfer_to_hotel", "args": {"reason": "a", "request": "b"},
                                      "id": "t1"},
                                     {"name": "transfer_to_flight", "args": {"reason": "c", "request": "d"},
                                      "id": "t2"}])
    model = RecordingModel({"budget": [both], "itinerary": [report_call()]})
    g, cfg = await plan(model)
    values = (await g.aget_state(cfg)).values
    assert after_fanout(model) == ["budget", "hotel", "budget", "itinerary"]
    assert chosen(values) == [("budget", "hotel")]
    assert values["reports"]


async def test_no_transfer_defaults_to_itinerary():
    model = RecordingModel({"budget": [AIMessage("Looks fine.")], "itinerary": [report_call()]})
    g, cfg = await plan(model)
    values = (await g.aget_state(cfg)).values
    assert after_fanout(model) == ["budget", "itinerary"]
    assert chosen(values) == []
    assert values["reports"][-1]["report"]["summary"] == "Five days in Cape Town."


async def test_unknown_tool_is_a_plain_error_and_a_round():
    model = RecordingModel({"budget": [call("teleport", {}, f"u{i}") for i in range(MAX_ROUNDS)],
                            "itinerary": [report_call()]})
    g, cfg = await plan(model)
    values = (await g.aget_state(cfg)).values
    assert after_fanout(model) == ["budget"] * MAX_ROUNDS + ["itinerary"]
    second = [msgs for agent, msgs, *_ in model.calls if agent == "budget"][1]
    error = next(m for m in second if m.type == "tool")
    assert error.content.startswith("Error: there is no tool named teleport")
    assert values["reports"]


async def test_researcher_unknown_tool_is_a_plain_error_and_a_round():
    model = RecordingModel({"flight": [call("teleport", {}, f"u{i}") for i in range(MAX_ROUNDS + 1)],
                            "itinerary": [report_call()]})
    g, cfg = await plan(model)
    values = (await g.aget_state(cfg)).values
    assert model.agents_called().count("flight") == MAX_ROUNDS
    second = [msgs for agent, msgs, *_ in model.calls if agent == "flight"][1]
    assert next(m for m in second if m.type == "tool").content.startswith("Error: there is no tool named teleport")
    assert values["flights"]["chosen"]  # the node searched for it and kept the first option


async def test_report_event_and_log():
    model = RecordingModel({"itinerary": [report_call()]})
    model.replies["intake"] = [call("set_brief", BRIEF)]
    g, cfg = await start(model)
    events = [e async for _mode, e in g.astream(Command(resume="Go"), cfg, stream_mode=["custom"])]
    reports = [e for e in events if e["type"] == "report"]
    assert len(reports) == 1
    state = await g.aget_state(cfg)
    values = state.values
    assert values["reports"][-1]["turn"] == len(values["turn_starts"]) - 1 == 0
    assert reports[0]["report"] == values["reports"][-1]["report"]
    assert values["active_agent"] == "itinerary" and state.next == ("ask",)
    report = reports[0]["report"]
    assert set(report) == {"summary", "days", "notes", "unresolved", "flights", "hotel", "costs", "changes",
                           "limit_reached"}
    assert report["flights"] == values["flights"]["chosen"] and report["hotel"] == values["hotel"]["chosen"]
    assert report["costs"] == values["costs"] and report["limit_reached"] is False
    assert [d["weather"]["rainy"] for d in report["days"]] == [d["rainy"] for d in FORECAST]


async def test_handoff_events():
    model = RecordingModel({"budget": [transfer("hotel", request="Cheaper please.")], "itinerary": [report_call()]})
    model.replies["intake"] = [call("set_brief", BRIEF)]
    g, cfg = await start(model)
    events = [e async for _mode, e in g.astream(Command(resume="Go"), cfg, stream_mode=["custom"])]
    handoffs = [e for e in events if e["type"] == "handoff"]
    assert handoffs[0] == {"type": "handoff", "from": "budget", "to": "hotel", "reason": "Over budget.",
                           "request": "Cheaper please.", "chosen": True}
    assert (handoffs[1]["from"], handoffs[1]["to"]) == ("hotel", "budget")
    hotel = [e["status"] for e in events if e["type"] == "lane" and e["agent"] == "hotel"]
    assert hotel == ["running", "done", "running", "done"]


async def test_followup_question_answered_without_handoff():
    model = RecordingModel({"itinerary": [report_call(), AIMessage("Day 2 is partly cloudy.")]})
    g, cfg = await plan(model)
    before = len(model.calls)
    await g.ainvoke(Command(resume="What's the weather on day 2?"), cfg)
    state = await g.aget_state(cfg)
    assert model.agents_called()[before:] == ["itinerary"]
    assert [h for h in state.values["handoffs"] if h["turn"] == 1] == []
    assert state.values["messages"][-1].content == "Day 2 is partly cloudy."
    assert len(state.values["reports"]) == 1 and state.next == ("ask",)


async def test_followup_narrow_change():
    model = RecordingModel({"itinerary": [report_call(), transfer("hotel", reason="The user asked.",
                                                                  request="A hotel near the beach."),
                                          report_call("r2")]})
    g, cfg = await plan(model)
    before = len(model.calls)
    await g.ainvoke(Command(resume="Swap the hotel for something near the beach"), cfg)
    values = (await g.aget_state(cfg)).values
    assert model.agents_called()[before:] == ["itinerary", "hotel", "budget", "itinerary"]
    assert [r["turn"] for r in values["reports"]] == [0, 1]
    assert values["reports"][-1]["report"]["changes"] == [{"from": "itinerary", "to": "hotel",
                                                           "reason": "The user asked."}]


async def test_followup_brief_change_reruns_fanout():
    model = RecordingModel({"itinerary": [report_call(), transfer("intake", reason="Longer trip.",
                                                                  request="Make it 7 days.")],
                            "intake": [call("set_brief", {**BRIEF, "nights": 7}, "b2")]})
    g, cfg = await plan(model)
    before = len(model.calls)
    await g.ainvoke(Command(resume="Make it 7 days"), cfg)
    values = (await g.aget_state(cfg)).values
    called = model.agents_called()[before:]
    assert called[:2] == ["itinerary", "intake"]
    assert set(called[2:7]) == set(RESEARCHERS)
    assert values["brief"]["nights"] == 7
    assert values["reports"][-1]["turn"] == 1


async def test_followup_out_of_rounds_keeps_the_plan():
    """A follow-up question whose report is refused every round gets a text answer, not an empty report."""
    clash = [{"date": RAINY, "morning": OUTDOOR, "afternoon": "", "evening": ""}]
    model = RecordingModel({"itinerary": [report_call(),
                                          *[report_call(f"x{i}", days=clash) for i in range(MAX_ROUNDS)]]})
    g, cfg = await plan(model)
    await g.ainvoke(Command(resume="Can we do something outdoors on the rainy day?"), cfg)
    state = await g.aget_state(cfg)
    assert [r["turn"] for r in state.values["reports"]] == [0]
    answer = state.values["messages"][-1]
    assert answer.type == "ai" and "rain is forecast" in answer.content
    assert "plan is unchanged" in answer.content
    assert state.values["active_agent"] == "itinerary" and state.next == ("ask",)


async def test_handoff_event_says_whether_it_was_chosen():
    model = RecordingModel({"budget": [transfer("hotel")], "itinerary": [report_call()]})
    model.replies["intake"] = [call("set_brief", BRIEF)]
    g, cfg = await start(model)
    events = [e async for _mode, e in g.astream(Command(resume="Go"), cfg, stream_mode=["custom"])]
    handoffs = [(e["from"], e["to"], e["chosen"]) for e in events if e["type"] == "handoff"]
    logged = [(h["from"], h["to"], h["chosen"]) for h in (await g.aget_state(cfg)).values["handoffs"]]
    assert handoffs == logged == [("budget", "hotel", True), ("hotel", "budget", False),
                                  ("budget", "itinerary", False)]


def test_longest_brief_gets_a_forecast_for_every_day():
    """The longest stay Intake accepts needs nights + 1 forecast days, which the store can give."""
    from agentic_solutions.agents.swarm_agent.tools import MAX_NIGHTS, BriefError, default_search, validate_brief
    longest = validate_brief({**BRIEF, "nights": MAX_NIGHTS})
    days = STORE.get_forecast(longest["start_date"], longest["nights"] + 1)["days"]
    assert len(days) == MAX_NIGHTS + 1
    assert default_search("weather", longest)["days"] == MAX_NIGHTS + 1
    with pytest.raises(BriefError, match=f"from 1 to {MAX_NIGHTS}"):
        validate_brief({**BRIEF, "nights": MAX_NIGHTS + 1})
