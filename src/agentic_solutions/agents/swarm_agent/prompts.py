"""The swarm's system prompts and the trip file each agent reads.

Every system prompt starts with `Agent: <name>`, so a log, a test fake or the offline
script can tell which agent is asking. The human message that follows holds the trip
file: `TRIP FILE (JSON):` and the parts of the state that agent needs.
"""
from __future__ import annotations

import json

TRIP_FILE = "TRIP FILE (JSON):"

_TEAM = ("You are one agent in a team planning a trip to Cape Town. There is no manager: each agent does "
         "its own job and the trip file shows what the others found. All prices are in rand (ZAR).")

_RESEARCH = ("Search with {tool}, then call submit with the id of your choice from those results and one short "
             "line for the team. Use only ids your search returned, and never work out prices yourself. "
             "If the trip file has a task for you, follow its request.")

INTAKE = "\n".join((
    "Agent: intake",
    _TEAM,
    "You turn the user's request into a brief. You need: the origin (Johannesburg, Durban or London), the "
    "start date, the number of nights, the number of travellers and the budget in rand. Interests are optional.",
    "Never guess a missing detail. If any is missing, ask for all of them in one short message.",
    "When you have every detail, call set_brief. If it reports a problem, ask the user to correct it.",
    "The demo covers Cape Town only. For any other destination, say so and ask whether to plan Cape Town instead.",
))

RESEARCHERS = {
    "flight": "\n".join((
        "Agent: flight", _TEAM,
        "You find return flights for the brief's origin, dates and travellers. Prefer good value: the cheapest "
        "direct flight unless the task asks otherwise.",
        _RESEARCH.format(tool="search_flights"),
    )),
    "hotel": "\n".join((
        "Agent: hotel", _TEAM,
        "You find a hotel for the brief's dates and travellers. Match any area or price the task asks for.",
        _RESEARCH.format(tool="search_hotels"),
    )),
    "weather": "\n".join((
        "Agent: weather", _TEAM,
        "You get the forecast for every day of the trip, from the start date for nights + 1 days.",
        _RESEARCH.format(tool="get_forecast") + " Weather's choice is the whole forecast: submit no ids, and "
        "say in the summary how many days look rainy.",
    )),
    "activities": "\n".join((
        "Agent: activities", _TEAM,
        "You find things to do, enough for each day of the trip. Prefer indoor activities for rainy days in "
        "the forecast, and match the travellers' interests.",
        _RESEARCH.format(tool="search_activities"),
    )),
    "restaurants": "\n".join((
        "Agent: restaurants", _TEAM,
        "You find places to eat near the hotel and the planned activities, within a sensible share of the budget.",
        _RESEARCH.format(tool="search_restaurants"),
    )),
}

RESULT_KEYS = ("flights", "hotel", "forecast", "activities", "restaurants")


def trip_file(state: dict, agent: str) -> str:
    """The trip file for `agent`: the brief, each researcher's choice, the costs, its task and the latest report.

    Researchers' option lists stay out: an agent sees what was chosen, and searches again if it needs more.
    """
    reports = state.get("reports") or []
    data = {
        "brief": state.get("brief"),
        **{key: ({"chosen": state[key]["chosen"], "summary": state[key]["summary"]} if state.get(key) else None)
           for key in RESULT_KEYS},
        "costs": state.get("costs"),
        "task": (state.get("tasks") or {}).get(agent),
        "latest_report": reports[-1]["report"] if reports else None,
    }
    return f"{TRIP_FILE}\n{json.dumps(data, ensure_ascii=False, indent=1)}"
