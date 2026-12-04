"""Swarm: a travel-planning team with no manager. Each agent does its job, then hands on.

    START -> ask --(new trip)--> intake --(question)--> ask
             ask --(follow-up)--> itinerary
             intake --(brief)--> flight | hotel | weather | activities | restaurants   (one step)
             each researcher --(done)--> join --> budget
             budget --(cut cost)--> a researcher --(revised)--> budget
             budget --(fits)--> itinerary --(report)--> ask
             itinerary --(change)--> a researcher, or --(brief changed)--> intake

Phase 1, the fan-out: Intake turns the request into a brief, asking for anything missing.
A valid brief sends one `Command` to all five researchers, which run in the same step.
Each writes only its own result key, so they never collide; the `join` waits for all five.

Phase 2, the handoffs: Budget totals the trip with `calculate_trip_cost`, called from code, then
its model chooses who works next. Budget and Itinerary hand off with `transfer_to_<peer>` tools;
a researcher handed a task returns to Budget, which rechecks the cost. After
`MAX_HANDOFFS` chosen handoffs in one user message, any transfer goes to Itinerary, which must
write the report and list what is unresolved. Itinerary's rain check is enforced in code.

Follow-ups: after a report, `ask` sends the next message to Itinerary. It answers a question
in plain text, hands a narrow change to one researcher, or hands a changed brief to Intake.

Every node's `Command[Literal[...]]` lists the targets in `PEERS`, so the drawn graph shows
exactly the allowed moves. Each researcher keeps its tool calls in `work`, never in
`messages`, and reports its progress to the page as `lane` events on the custom stream.
"""
from __future__ import annotations

import json
import operator
from typing import Annotated, Any, Literal, TypedDict
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command

from agentic_solutions.agents.chat_agent.graph import STOP_WORD
from agentic_solutions.agents.interrupt_chat_agent.graph import ask as ask_for_text
from agentic_solutions.common.llm import LLMFactory, declined_or, get_llm
from agentic_solutions.common.mcp_client import McpClient

from . import prompts
from .tools import (SEARCHES, SET_BRIEF, SUBMIT, TRANSFER, WRITE_REPORT, BriefError, default_search,
                    parse_report, report_tool, set_brief_tool, submit_tool, transfer_tool, travel_tool, validate_brief)

AGENTS = ("intake", "flight", "hotel", "weather", "activities", "restaurants", "budget", "itinerary")
RESEARCHERS = AGENTS[1:6]
PEERS = {"intake": RESEARCHERS + ("ask",),
         "flight": ("join", "budget"), "hotel": ("join", "budget"), "activities": ("join", "budget"),
         "restaurants": ("join", "budget"), "weather": ("join",),
         "budget": ("flight", "hotel", "activities", "restaurants", "itinerary"),
         "itinerary": ("activities", "restaurants", "hotel", "flight", "intake", "ask")}
MAX_HANDOFFS = 6  # transfer_to_* calls per user message
MAX_ROUNDS = 3  # tool rounds per agent per visit

# researcher -> the trip-file key it writes. Flight and Hotel choose one option; Activities and
# Restaurants choose a list; Weather's choice is the whole forecast.
RESULT_KEY = {"flight": "flights", "hotel": "hotel", "weather": "forecast", "activities": "activities",
              "restaurants": "restaurants"}
SINGLE_CHOICE = {"flight", "hotel"}
ASK_FOR_DETAILS = ("To plan your Cape Town trip I need: where you're flying from (Johannesburg, Durban or "
                   "London), the start date, the number of nights, how many people, and your budget in rand.")

_RESEARCHED = {r: ("revised", f"{r.capitalize()} worked on a task from a handoff, so it returns to Budget, "
                              "which rechecks the cost.") for r in PEERS["budget"][:-1]}
_HANDED = {"flight": "Itinerary hands a follow-up request to Flight (transfer_to_flight).",
           "hotel": "Itinerary hands a follow-up request to Hotel, such as a different area (transfer_to_hotel).",
           "activities": "A rainy day or a gap in a day: Itinerary hands it to Activities (transfer_to_activities).",
           "restaurants": "A missing meal: Itinerary hands it to Restaurants (transfer_to_restaurants)."}

# What the Studio draws on each conditional edge: (short label, full rule).
EDGE_LABELS = {
    ("ask", "__end__"): ("stop", 'You typed "stop": the conversation ends.'),
    ("ask", "ask"): ("empty", "Empty message: wait for the next one."),
    ("ask", "intake"): ("new trip", "The message goes to the active agent: Intake, until a plan exists."),
    ("ask", "itinerary"): ("follow-up", "After a report, the message goes to the active agent: Itinerary."),
    ("intake", "ask"): ("question", "A detail is missing or wrong: Intake asks the user, and never guesses."),
    **{("intake", r): ("brief", "The brief is complete: all five researchers start at once.") for r in RESEARCHERS},
    **{(r, "join"): ("done", "Fan-out work done: wait at the join for the other researchers.") for r in RESEARCHERS},
    **{(r, "budget"): _RESEARCHED[r] for r in _RESEARCHED},
    **{("budget", r): ("cut cost", f"Over budget: Budget asks {r.capitalize()} for a cheaper option "
                                   f"(transfer_to_{r}).") for r in _RESEARCHED},
    ("budget", "itinerary"): ("fits", "Within budget, or the handoff limit is reached: Itinerary builds the days."),
    **{("itinerary", r): (("rain swap" if r == "activities" else "change"), _HANDED[r]) for r in _HANDED},
    ("itinerary", "intake"): ("brief changed", "The user changed the trip itself, such as its length or the "
                                               "number of people: Intake updates the brief (transfer_to_intake)."),
    ("itinerary", "ask"): ("report", "Itinerary wrote the report or answered a question: wait for the user."),
}

# Fixed positions: Intake at the top, the five researchers in a row, the join below them, then
# Budget and Itinerary. Paired edges and edges that would cross the join curve apart.
LAYOUT = {
    "positions": {
        "__start__": (500, -90), "ask": (500, 0), "__end__": (760, 0), "intake": (500, 110),
        "flight": (100, 250), "hotel": (300, 250), "weather": (500, 250), "activities": (700, 250),
        "restaurants": (900, 250), "join": (500, 380), "budget": (300, 500), "itinerary": (700, 500),
    },
    "bends": {
        ("ask", "intake"): 30, ("intake", "ask"): 30,
        ("ask", "itinerary"): -160, ("itinerary", "ask"): -230,
        ("itinerary", "intake"): -90,
        ("flight", "budget"): 30, ("budget", "flight"): 30,
        ("hotel", "budget"): 30, ("budget", "hotel"): 30,
        ("activities", "budget"): 50, ("budget", "activities"): 50,
        ("restaurants", "budget"): 70, ("budget", "restaurants"): 70,
        ("itinerary", "activities"): 30,
        ("itinerary", "hotel"): -60, ("itinerary", "flight"): -80, ("itinerary", "restaurants"): -30,
    },
}


def _merge(a: dict, b: dict) -> dict:
    return {**a, **b}


class State(TypedDict, total=False):
    messages: Annotated[list, add_messages]
    brief: dict | None
    flights: dict | None  # each result key: {"chosen": ..., "options": [...], "summary": str}
    hotel: dict | None
    forecast: dict | None
    activities: dict | None
    restaurants: dict | None
    costs: dict | None
    tasks: dict[str, dict]  # per agent: the latest request addressed to it; replaced wholesale
    work: Annotated[dict[str, list], _merge]  # per agent: its tool exchange on its latest visit
    lane_log: Annotated[list[dict], operator.add]  # {turn, agent, status, summary}
    handoffs: Annotated[list[dict], operator.add]  # {turn, from, to, reason, request, chosen}
    reports: Annotated[list[dict], operator.add]  # {turn, report}
    turn_starts: Annotated[list[int], operator.add]  # the index in messages of each turn's user message
    active_agent: str


def turn_of(state: State) -> int:
    """The current user message's number, counting from 0."""
    return len(state.get("turn_starts") or []) - 1


def _tool_message(content: str, call: dict) -> ToolMessage:
    return ToolMessage(content, tool_call_id=call["id"], name=call["name"])


def _unknown_tool(name: str, allowed: list[str]) -> str:
    return f"Error: there is no tool named {name}. Your tools are {' and '.join(allowed)}."


def _parse(content: str, list_key: str) -> list[dict] | None:
    """The records in a search result, or None when the search failed."""
    if content.startswith("Error"):
        return None
    try:
        records = json.loads(content).get(list_key)
    except (ValueError, AttributeError):
        return None
    return records if isinstance(records, list) else None


def _default_summary(agent: str, chosen: Any) -> str:
    if agent == "flight":
        return f"{chosen['airline']}, R{chosen['fare_pp']:,} pp return"
    if agent == "hotel":
        return f"{chosen['name']}, {chosen['area']}, R{chosen['nightly']:,} a night"
    if agent == "weather":
        return f"{sum(1 for d in chosen if d.get('rainy'))} of {len(chosen)} days rainy"
    return ", ".join(r["name"] for r in chosen)


def ask(state: State) -> Command[Literal["intake", "itinerary", "ask", "__end__"]]:
    """Wait for the user's next message (the reused interrupt `ask`), then send it to the active agent."""
    update = ask_for_text(state)
    text = str(update["messages"][0][1]).strip()
    if not text:
        return Command(goto="ask")
    if text.lower() == STOP_WORD:
        return Command(goto=END, update=update)
    return Command(goto=state.get("active_agent") or "intake",
                   update={**update, "turn_starts": [len(state.get("messages") or [])]})


def join(state: State) -> dict:
    """The barrier: it runs once all five researchers have finished, then Budget runs."""
    return {}


def _chosen_handoffs(state: State) -> list[dict]:
    """This message's handoffs that an agent chose: the ones that count toward the limit."""
    turn = turn_of(state)
    return [h for h in state.get("handoffs") or [] if h["turn"] == turn and h["chosen"]]


def _log_handoff(state: State, sender: str, to: str, reason: str, request: str, chosen: bool) -> list[dict]:
    """Tell the page about a handoff, and return its entry for the `handoffs` log."""
    get_stream_writer()({"type": "handoff", "from": sender, "to": to, "reason": reason, "request": request,
                         "chosen": chosen})
    return [{"turn": turn_of(state), "from": sender, "to": to, "reason": reason, "request": request,
             "chosen": chosen}]


def _handoff(state: State, sender: str, peer: str, args: dict, update: dict) -> Command:
    """A `transfer_to_<peer>` call: log it, write the receiver's task and go there.

    At the limit, the transfer goes to Itinerary instead, which must write the report.
    """
    reason, request = str(args.get("reason") or "").strip(), str(args.get("request") or "").strip()
    tasks = {k: v for k, v in (state.get("tasks") or {}).items() if k != sender}
    if len(_chosen_handoffs(state)) >= MAX_HANDOFFS:
        limit = f"The handoff limit ({MAX_HANDOFFS} for this message) is reached."
        wanted = f"{sender.capitalize()} wanted {peer.capitalize()} to: {request or reason}"
        tasks["itinerary"] = {"forced": True, "from": sender, "reason": limit,
                              "request": f"Write the report now and list what is unresolved. {wanted}"}
        logged = _log_handoff(state, sender, "itinerary", limit, wanted, chosen=False)
        return Command(goto="itinerary", update={**update, "tasks": tasks, "handoffs": logged})
    tasks[peer] = {"from": sender, "reason": reason, "request": request}
    logged = _log_handoff(state, sender, peer, reason, request, chosen=True)
    return Command(goto=peer, update={**update, "tasks": tasks, "handoffs": logged})


def cost_items(state: State) -> list[dict]:
    """The chosen options as `calculate_trip_cost` items. The tool multiplies and adds; the model never does."""
    n = (state.get("brief") or {}).get("travellers", 1)

    def chosen(key: str) -> Any:
        return (state.get(key) or {}).get("chosen")

    items = []
    if flight := chosen("flights"):
        items.append({"label": f"Flights: {flight['airline']}", "amount_zar": flight["fare_pp"], "quantity": n})
    if hotel := chosen("hotel"):
        items.append({"label": f"Hotel: {hotel['name']}", "amount_zar": hotel["total"], "quantity": 1})
    items += [{"label": f"Activity: {a['name']}", "amount_zar": a["price_pp"], "quantity": n}
              for a in chosen("activities") or []]
    items += [{"label": f"Meal: {r['name']}", "amount_zar": r["price_pp"], "quantity": n}
              for r in chosen("restaurants") or []]
    return items


def _rain_clashes(state: State, days: list[dict]) -> list[str]:
    """Each outdoor activity the plan puts on a rainy day, as "day N (date): name"."""
    forecast = (state.get("forecast") or {}).get("chosen") or []
    rainy = {d["date"]: i + 1 for i, d in enumerate(forecast) if d.get("rainy")}
    activities = state.get("activities") or {}
    outdoor = {a["name"] for a in [*(activities.get("options") or []), *(activities.get("chosen") or [])]
               if not a.get("indoor")}
    clashes = []
    for day in days:
        if day["date"] not in rainy:
            continue
        plan = " ".join(day[slot] for slot in ("morning", "afternoon", "evening")).lower()
        clashes += [f"day {rainy[day['date']]} ({day['date']}): {name}" for name in sorted(outdoor)
                    if name.lower() in plan]
    return clashes


def _report(state: State, summary: str, days: list[dict], notes: list[str], unresolved: list[str],
            limit_reached: bool) -> dict:
    """The report record. Its weather, flights, hotel, costs and changes come from the trip file."""
    weather = {d["date"]: {k: v for k, v in d.items() if k != "date"}
               for d in (state.get("forecast") or {}).get("chosen") or []}
    costs = state.get("costs")
    unresolved = list(unresolved)
    if limit_reached:
        if costs and not costs["within_budget"]:
            over = f"R{-costs['difference']:,} over budget; not resolved"
            unresolved += [] if over in unresolved else [over]
        if not unresolved:
            unresolved.append(f"The handoff limit ({MAX_HANDOFFS} for this message) was reached before the "
                              "team finished.")
    return {
        "summary": summary,
        "days": [{"date": d["date"], "weather": weather.get(d["date"]), "morning": d.get("morning", ""),
                  "afternoon": d.get("afternoon", ""), "evening": d.get("evening", "")} for d in days],
        "notes": list(notes),
        "unresolved": unresolved,
        "flights": (state.get("flights") or {}).get("chosen"),
        "hotel": (state.get("hotel") or {}).get("chosen"),
        "costs": costs,
        "changes": [{"from": h["from"], "to": h["to"], "reason": h["reason"]} for h in _chosen_handoffs(state)],
        "limit_reached": limit_reached,
    }


def build_graph(*, travel: McpClient, checkpointer=None, llm_factory: LLMFactory | None = None):
    """Wire the travel swarm. `travel` is the MCP client for the travel server."""

    async def intake(state: State, config: RunnableConfig) -> Command[Literal[PEERS["intake"]]]:
        """Turn the request into a brief, asking for what is missing; a valid brief starts the fan-out."""
        llm = (llm_factory or get_llm)().bind_tools([set_brief_tool])
        prompt = [SystemMessage(prompts.INTAKE), HumanMessage(prompts.trip_file(state, "intake")),
                  *state["messages"]]
        visit: list = []
        for _ in range(MAX_ROUNDS):
            reply = declined_or(await llm.ainvoke([*prompt, *visit], config))
            if not reply.tool_calls:
                answer = reply if reply.text.strip() else AIMessage(ASK_FOR_DETAILS)
                return Command(goto="ask", update={"messages": [answer], "active_agent": "intake",
                                                   "work": {"intake": visit}})
            visit.append(reply)
            brief = None
            for call in reply.tool_calls:
                if call["name"] != SET_BRIEF:
                    content = _unknown_tool(call["name"], [SET_BRIEF])
                elif brief is not None:
                    content = "Ignored: the brief is already saved."
                else:
                    try:
                        brief = validate_brief(call["args"])
                        content = "Brief saved. The researchers are starting."
                    except BriefError as err:
                        content = str(err)
                visit.append(_tool_message(content, call))
            if brief is not None:
                return Command(goto=list(RESEARCHERS), update={"brief": brief, "tasks": {}, "work": {"intake": visit}})
        return Command(goto="ask", update={"messages": [AIMessage(ASK_FOR_DETAILS)], "active_agent": "intake",
                                           "work": {"intake": visit}})

    def researcher(agent: str):
        search = travel_tool(travel, agent)
        tool_name, list_key = search.name, SEARCHES[agent][3]
        tool_names = [tool_name, SUBMIT]

        async def run_search(args: dict) -> tuple[str, list[dict] | None]:
            content = await search.ainvoke(args)
            return content, _parse(content, list_key)

        async def node(state: State, config: RunnableConfig) -> Command:
            write = get_stream_writer()
            write({"type": "lane", "agent": agent, "status": "running", "tool": tool_name, "summary": ""})
            task = (state.get("tasks") or {}).get(agent)
            llm = (llm_factory or get_llm)().bind_tools([search, submit_tool])
            prompt = [SystemMessage(prompts.RESEARCHERS[agent]), HumanMessage(prompts.trip_file(state, agent))]
            visit: list = []
            options: list[dict] | None = None
            found: dict[str, dict] = {}  # id -> record, from this visit's searches
            picked: list[dict] | None = None
            summary, problem = "", ""

            def record(content: str, records: list[dict] | None) -> None:
                nonlocal options, problem
                if records is None:
                    problem = content.removeprefix("Error:").strip()
                    return
                found.update({r["id"]: r for r in records if "id" in r})
                # Every search this visit adds to the options: a later search that finds nothing must not
                # erase earlier results. Records without ids (Weather's forecast) are the latest search's.
                options = list(found.values()) if found else records

            for _ in range(MAX_ROUNDS):
                reply = declined_or(await llm.ainvoke([*prompt, *visit], config))
                visit.append(reply)
                if not reply.tool_calls:
                    break
                for call in reply.tool_calls:
                    if call["name"] == tool_name:
                        content, records = await run_search(call["args"])
                        record(content, records)
                    elif call["name"] == SUBMIT and picked is None:
                        ids = [str(i) for i in call["args"].get("option_ids") or []]
                        unknown = [i for i in ids if i not in found]
                        if agent == "weather":
                            picked, content = [], "Recorded."
                        elif not ids or unknown:
                            content = (f"Error: {', '.join(unknown)} not in your search results. " if unknown
                                       else "Error: choose at least one option id. ") + \
                                      "Submit ids your search returned."
                        else:
                            picked, content = [found[i] for i in ids], "Recorded."
                        if picked is not None:
                            summary = str(call["args"].get("summary") or "").strip()
                    elif call["name"] == SUBMIT:
                        content = "Ignored: your choice is already recorded."
                    else:
                        content = _unknown_tool(call["name"], tool_names)
                    visit.append(_tool_message(content, call))
                if picked is not None:
                    break

            if options is None:  # the model never searched successfully: run the search for it
                args = default_search(agent, state.get("brief") or {})
                call = {"name": tool_name, "args": args, "id": f"auto-{uuid4().hex[:12]}"}
                content, records = await run_search(args)
                record(content, records)
                visit += [AIMessage("", tool_calls=[call]), _tool_message(content, call)]

            if agent == "weather" or not options:
                chosen = options or None
            else:
                choice = picked or options[:1]
                chosen = choice[0] if agent in SINGLE_CHOICE else choice
            if chosen:
                status, summary = "done", summary or _default_summary(agent, chosen)
            else:
                status, summary = "error", f"No results: {problem or 'the search returned nothing'}"
            write({"type": "lane", "agent": agent, "status": status, "tool": tool_name, "summary": summary})

            update: dict = {
                RESULT_KEY[agent]: {"chosen": chosen, "options": options or [], "summary": summary},
                "work": {agent: visit},
                "lane_log": [{"turn": turn_of(state), "agent": agent, "status": status, "summary": summary}],
            }
            if task is not None and "budget" in PEERS[agent]:  # a revision returns to Budget; not a chosen handoff
                update["tasks"] = {k: v for k, v in state["tasks"].items() if k != agent}
                update["handoffs"] = _log_handoff(state, agent, "budget", f"Revised: {summary}",
                                                  "Recheck the cost.", chosen=False)
                return Command(goto="budget", update=update)
            return Command(goto="join", update=update)

        node.__name__ = agent
        node.__annotations__["return"] = Command[Literal[PEERS[agent]]]
        return node

    budget_transfers = {f"{TRANSFER}{p}": p for p in PEERS["budget"]}
    itinerary_transfers = {f"{TRANSFER}{p}": p for p in PEERS["itinerary"] if p != "ask"}

    async def budget(state: State, config: RunnableConfig) -> Command[Literal[PEERS["budget"]]]:
        """Total the trip with the cost tool, then let the model choose who works next."""
        items, budget_zar = cost_items(state), (state.get("brief") or {}).get("budget_zar", 0)
        args = {"items": items, "budget_zar": budget_zar}
        result = await travel.call("calculate_trip_cost", args) if items else "Error: nothing has been chosen yet."
        costs = result if isinstance(result, dict) else None
        cost_call = {"name": "calculate_trip_cost", "args": args, "id": f"auto-{uuid4().hex[:12]}"}
        visit: list = [AIMessage("", tool_calls=[cost_call]),
                       _tool_message(result if isinstance(result, str) else json.dumps(result), cost_call)]
        update: dict = {"costs": costs, "work": {"budget": visit}}
        state = {**state, "costs": costs}

        llm = (llm_factory or get_llm)().bind_tools([transfer_tool(p) for p in PEERS["budget"]])
        prompt = [SystemMessage(prompts.BUDGET), HumanMessage(prompts.trip_file(state, "budget"))]
        talk: list = []  # the model's own exchange; the cost call above stays out of its prompt
        for _ in range(MAX_ROUNDS):
            reply = declined_or(await llm.ainvoke([*prompt, *talk], config))
            talk.append(reply)
            if not reply.tool_calls:
                break
            taken = None
            for call in reply.tool_calls:
                if call["name"] not in budget_transfers:
                    content = _unknown_tool(call["name"], list(budget_transfers))
                elif taken is not None:
                    content = "Ignored: you already handed off."
                else:
                    taken, content = call, f"Handed to {budget_transfers[call['name']].capitalize()}."
                talk.append(_tool_message(content, call))
            if taken is not None:
                visit += talk
                return _handoff(state, "budget", budget_transfers[taken["name"]], taken["args"], update)
        visit += talk
        logged = _log_handoff(state, "budget", "itinerary", "No handoff chosen.", "Build the days.", chosen=False)
        return Command(goto="itinerary", update={**update, "handoffs": logged})

    async def itinerary(state: State, config: RunnableConfig) -> Command[Literal[PEERS["itinerary"]]]:
        """Write the report, answer a follow-up, or hand a change on."""
        turn = turn_of(state)
        task = (state.get("tasks") or {}).get("itinerary") or {}
        forced = bool(task.get("forced"))
        # The plan changed this message and has no report yet: a text reply is not enough.
        needs_report = forced or (any(e["turn"] == turn for e in state.get("lane_log") or [])
                                  and not any(r["turn"] == turn for r in state.get("reports") or []))
        tasks = {k: v for k, v in (state.get("tasks") or {}).items() if k != "itinerary"}
        all_tools = [*(transfer_tool(p) for p in itinerary_transfers.values()), report_tool]
        prompt = [SystemMessage(prompts.ITINERARY), HumanMessage(prompts.trip_file(state, "itinerary")),
                  *state["messages"]]
        visit: list = []
        problem = "Itinerary did not write the day plan."

        def finish(report: dict) -> Command:
            get_stream_writer()({"type": "report", "report": report})
            return Command(goto="ask", update={"reports": [{"turn": turn, "report": report}],
                                               "active_agent": "itinerary", "tasks": tasks,
                                               "work": {"itinerary": visit}})

        for _ in range(MAX_ROUNDS):
            llm = (llm_factory or get_llm)()
            llm = llm.bind_tools([report_tool], tool_choice=WRITE_REPORT) if forced else llm.bind_tools(all_tools)
            allowed = [WRITE_REPORT] if forced else [*itinerary_transfers, WRITE_REPORT]
            reply = declined_or(await llm.ainvoke([*prompt, *visit], config))
            visit.append(reply)
            if not reply.tool_calls:
                if not needs_report:
                    answer = reply if reply.text.strip() else AIMessage("I couldn't answer that from the trip file.")
                    return Command(goto="ask", update={"messages": [answer], "active_agent": "itinerary",
                                                       "tasks": tasks, "work": {"itinerary": visit}})
                visit.append(HumanMessage("Write the report with write_report first."))
                continue
            report, handoff = None, None
            for call in reply.tool_calls:
                name = call["name"]
                if report is not None or handoff is not None:
                    content = "Ignored: you already finished this turn."
                elif name == WRITE_REPORT:
                    parsed = parse_report(call["args"])
                    if isinstance(parsed, str):
                        content = problem = parsed
                    else:
                        days = [d.model_dump() for d in parsed.days]
                        if clashes := _rain_clashes(state, days):
                            content = problem = (
                                f"Error: rain is forecast, but these outdoor activities are planned: "
                                f"{'; '.join(clashes)}. Swap each for an indoor activity, or hand off to "
                                "Activities with transfer_to_activities.")
                        else:
                            report = _report(state, parsed.summary, days, parsed.notes, parsed.unresolved, forced)
                            content = "Report recorded."
                elif name in allowed and len(_chosen_handoffs(state)) >= MAX_HANDOFFS:
                    forced = needs_report = True
                    content = problem = (f"Error: the handoff limit ({MAX_HANDOFFS} for this message) is reached. "
                                         "Write the report now with write_report, and list what is unresolved.")
                elif name in allowed:
                    handoff, content = call, f"Handed to {itinerary_transfers[name].capitalize()}."
                else:
                    content = _unknown_tool(name, allowed)
                visit.append(_tool_message(content, call))
            if report is not None:
                return finish(report)
            if handoff is not None:
                return _handoff(state, "itinerary", itinerary_transfers[handoff["name"]], handoff["args"],
                                {"work": {"itinerary": visit}})

        if not needs_report:  # a follow-up question: keep the saved plan and say what went wrong
            answer = AIMessage(f"I couldn't do that: {problem.removeprefix('Error:').strip()} "
                               "Your plan is unchanged.")
            return Command(goto="ask", update={"messages": [answer], "active_agent": "itinerary",
                                               "tasks": tasks, "work": {"itinerary": visit}})
        # Out of rounds: the result is still a report, built from the trip file, with the problem unresolved.
        days = [{"date": d["date"]} for d in (state.get("forecast") or {}).get("chosen") or []]
        return finish(_report(state, "The day plan could not be finished; the team's choices are below.", days,
                              [], [problem.removeprefix("Error:").strip()], forced))

    builder = StateGraph(State)
    builder.add_node("ask", ask)
    builder.add_node("intake", intake)
    for agent in RESEARCHERS:
        builder.add_node(agent, researcher(agent))
    builder.add_node("join", join)
    builder.add_node("budget", budget)
    builder.add_node("itinerary", itinerary)
    builder.add_edge(START, "ask")
    builder.add_edge("join", "budget")
    return builder.compile(checkpointer=checkpointer)
