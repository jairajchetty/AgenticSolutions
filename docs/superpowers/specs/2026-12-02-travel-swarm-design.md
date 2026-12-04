# Swarm: travel planning demo: design

Date: 2026-12-02
Status: draft for approval

## 1. Intent

The Swarm page is a Guide-only skeleton. Its three placeholder agents (triage, billing, technical) return nothing. The owner wants a live demo there that is the most visual one in the Studio: a travel-planning swarm where you can watch several agents work at the same time, then see them hand work to each other directly, with no coordinator, until one of them produces a single trip plan.

The demo must still teach the Studio's own definition of Swarm: peers with no manager hand work to each other, and the next message goes to whichever agent is active. Parallel research is how the demo starts. The handoffs are what make it a swarm.

## 2. Goals, non-goals, anti-goals

**Goals**
- **Parallel work you can watch:** five researchers run at once, each with a live lane card in the chat and a lit node in the graph.
- **Real peer handoffs:** after research, agents hand work to each other with a stated reason (Budget → Hotel when over budget; Itinerary → Activities when rain clashes with an outdoor plan). The page shows each one.
- **One report** per message that plans or changes the trip, written by the Itinerary agent.
- **Follow-ups:** the conversation continues with whichever agent is active, as the Swarm guide describes.
- **Repeatable:** the same request gives the same flights, hotels, weather and prices, so a tutorial can rely on what happens.
- **Offline mode works** without an API key, like every other live demo.

**Non-goals**
- No real travel APIs, bookings or payments.
- No destinations other than Cape Town.
- No A2A. All agents run in one LangGraph process. The guide names A2A as the next step for agents that run as separate services.
- No `langgraph-swarm` library (see §4).

**Anti-goals**
- **A hidden coordinator:** no model may receive every result and choose every next step. That would make this the Supervisor pattern. The fan-out and the wait are fixed wiring that decides nothing.
- **Guessing:** Intake asks for any missing origin, dates, travellers or budget. It never invents them.
- **Model arithmetic:** costs are added up by a tool, never by the model.
- **Endless handoffs:** a fixed handoff limit per message always ends the run with a report.

## 3. Constraints

- **Platform:** the existing Studio (FastAPI, LangGraph, static ES modules, Cytoscape), desktop only (1440 px).
- **Data access:** through MCP, using the in-process `InProcessMcpClient`, like the ERP, Library and Ontology servers.
- **Money and region:** all prices are in rand (ZAR), with South African context, as in the Approval demo.
- **Guide style:** plain, concise and professional, for solution and enterprise architects.

## 4. Approaches

| Option | Trade-off |
|---|---|
| **A. A hand-built graph, one node per agent** (chosen) | Fixed edges for the fan-out and the wait; handoffs are tools the model calls, which the node turns into a jump to that peer. This matches the existing demos and reuses the runner, layout, edge labels, offline scripts and checkpointing. The handoff code is ours, not a library's. |
| B. The `langgraph-swarm` library | Ready-made handoff tools and active-agent tracking, but it runs one agent at a time (no parallel phase), it draws every agent connected to every other, and it adds a dependency. The guide names it as the ready-made option. |
| C. Each agent as a nested subgraph | Shows each agent's own tool loop, but the runner, topology and drawing would all need to handle nested graphs, and 8 nested loops would crowd the canvas. |

**Console options considered:**
- (A) A quiet chat, which looks idle during the most interesting part.
- **(B) Live lanes (chosen).**
- (C) One interleaved, labelled log, which is hard to follow.

## 5. Design

### 5.1 Agents and who may hand off to whom

Eight agent nodes, plus the `ask` node (the Studio's reused interrupt) and one fixed `join` node.

| Agent | Job | Tools (MCP, plus handoffs) | May hand off to |
|---|---|---|---|
| **Intake** | Turns the request into a brief, asking for anything missing. | none | starts the fan-out (brief complete), or waits for the user's answer at `ask` |
| **Flight** | Finds return flights. | `search_flights` | `join` during the fan-out; **Budget** after a revision |
| **Hotel** | Finds accommodation. | `search_hotels` | `join`; **Budget** |
| **Weather** | Gets the forecast for each day. | `get_forecast` | `join` (it runs only in the fan-out) |
| **Activities** | Finds attractions, preferring indoor ones on rainy days. | `search_activities` | `join`; **Budget** |
| **Restaurants** | Finds places to eat near the planned areas. | `search_restaurants` | `join`; **Budget** |
| **Budget** | Totals the trip and decides whether it fits. | `calculate_trip_cost`, `transfer_to_<peer>` | Flight, Hotel, Activities, Restaurants (cut a cost), Itinerary (fits) |
| **Itinerary** | Builds the days, checks them against the weather, writes the report, answers follow-ups. | `transfer_to_<peer>` | Activities, Restaurants (clash or gap); Hotel, Flight (a follow-up request); Intake (the brief changed); `ask` (report or answer done) |

**Phase 1 (the fan-out):** Intake → the five researchers in parallel → `join`. The join waits for all five, then goes to Budget. It is a fixed barrier (for example LangGraph's deferred node), not an agent.

**Phase 2 (the handoffs):**
- A researcher handed a revision returns to Budget, so every cost change is rechecked. That return edge is fixed.
- Budget and Itinerary choose their next peer themselves, using handoff tools.

**Handoff tools:** `transfer_to_<peer>(reason, request)`. The node turns the call into `Command(goto=peer)`. It also adds `{from, to, reason, request}` to the `handoffs` list and writes the request into the receiver's task note. Each agent is bound only to the handoff tools in its row above. Each node's `Command` return type lists the same targets, so the graph draws exactly the allowed handoffs.

**Tool rounds:** each researcher makes at most 3 tool rounds per turn. Budget and Itinerary make at most 3 rounds before they must hand off or finish.

### 5.2 The trip file (graph state)

| Key | Written by | Notes |
|---|---|---|
| `messages` | Intake, Itinerary (to the user) | the conversation |
| `brief` | Intake | origin, start date, nights, travellers, budget (ZAR), interests |
| `flights`, `hotel`, `forecast`, `activities`, `restaurants` | each researcher, its own key only | structured choices plus the options it considered |
| `costs` | Budget, from the tool | line items, total, budget, within budget |
| `tasks` | the agent handing off | per agent: the latest request addressed to it |
| `handoffs` | whoever hands off | appended to (reducer), cleared at the start of each user message |
| `handoff_count` | the handoff code | per user message |
| `active_agent` | the handoff code | who receives the next user message; saved by the checkpointer |
| `report` | Itinerary | structured (see §5.6) |
| `work` | each agent | per agent: its own tool-call messages for this turn, so parallel agents never interleave in `messages`. The runner already emits tool events from any key of a node's update, so they still show in the state panel. |
| `turns` | the graph | append-only, one entry per user message that ran agents: the lane outcomes (agent, status, one-line result), the handoffs, and the report. *Claude's call, for the owner to check:* this lets a page reload or thread restore redraw the lane groups, notes and report cards, which the custom stream events alone would lose. |

Parallel researchers write different keys, so they never overwrite each other. Itinerary also adds a short plain-text version of each report to `messages`, so its later answers and a reload both see it.

### 5.3 Follow-up messages

The `ask` node sends the next message to `active_agent`, which is the agent that last wrote to the user: Intake while it asks questions, and Itinerary after a report.

| The user types | Route |
|---|---|
| A question about the plan ("weather on day 2?") | Itinerary answers from the trip file, with no handoff. |
| A narrow change ("hotel near the beach") | Itinerary → Hotel → Budget → Itinerary, which reissues the report. |
| A brief change ("make it 7 days", "4 people") | Itinerary → Intake. Intake updates the brief and runs the full fan-out again. |
| A new plan ("Durban instead", "a new trip") | Intake. Outside Cape Town, it says the demo covers Cape Town only and asks whether to plan that instead. |

**Handoff limit:** 6 handoffs per user message. *Claude's call, for the owner to check:* only the handoffs an agent chooses count, meaning `transfer_to_<peer>` calls (including Itinerary → Intake). The fixed researcher → Budget returns and the fan-out do not count. The winter sample therefore uses 4, which leaves room for a live model's extra retry. When the limit is reached, the next handoff is redirected to Itinerary. Itinerary must then finish without tools, and the report lists what was left unresolved: for example, "R2,100 over budget; not resolved".

### 5.4 The travel MCP server

**Server:** `mcp_servers/travel/`, built like `mcp_servers/erp/`.
- A `TravelStore`, which is pure, deterministic and has no I/O, behind a FastMCP server with plain error messages.
- An in-process client opened by the app, added to `BuildContext` as `travel: McpClient | None`.
- A `__main__` for running it over stdio or HTTP.
- All tools are read-only.

| Tool | Arguments | Returns |
|---|---|---|
| `search_flights` | origin (JNB, DUR or LON), depart_date, return_date, travellers | up to 5 return options: airline, times, stops, fare per person and total |
| `search_hotels` | check_in, check_out, travellers, max_price_per_night?, area? | up to 6: name, area, stars, nightly rate, total, amenities |
| `get_forecast` | start_date, days | per day: conditions, high and low, rain chance, `rainy` flag |
| `search_activities` | area?, indoor?, kind?, date? | up to 8: name, area, kind, indoor, price per person, duration, opening days |
| `search_restaurants` | area?, cuisine?, price_level? | up to 8: name, area, cuisine, price per person, meals served |
| `calculate_trip_cost` | items: [{label, amount_zar, quantity}], budget_zar | line items, total, budget, difference, within_budget |

**Data:**
- **Destination:** Cape Town only.
- **Origins:** Johannesburg, Durban and London.
- **Places:** about 12 hotels, 20 activities and 20 restaurants, across City Bowl, Waterfront, Camps Bay, Constantia, Muizenberg and others. They are fictional by name, so no real business is described.
- **Prices:** derived from a fixed formula using the date, with weekend and peak-season (December–January) uplifts.
- **Forecast:** derived from Cape Town's typical weather by month. Rain is likelier from May to August, and a fixed hash of the date decides which days are rainy, so a given trip always gets the same weather.
- **Dates:** any future date works.
- **Errors:** an unknown origin or a bad date range gives a plain tool error the model can act on.

### 5.5 What the page shows

**The chat panel (live lanes):**
- Intake's questions and Itinerary's answers are normal chat bubbles.
- When a fan-out starts, a lane group appears with one card per researcher:
  - a name and status (▶ running, ✓ done, ✕ error);
  - the tool it is calling;
  - a one-line result when it finishes ("SAA JNB→CPT, R2,450 pp return").
- The five cards sit side by side across the panel.
- **Handoffs** show as notes under the lanes: "↪ Budget → Hotel: R4,000 over; find under R1,800 a night."
- A researcher handed a revision lights up again in the same lane group, and its one-line result updates.
- The **report** is one card below the lanes.
- Each message that runs researchers gets its own lane group, and earlier groups stay in the history.
- Researchers' token streams are not shown in the chat.
- *Claude's call, for the owner to check:* researchers' tool calls and results do not appear as chat chips either. Today the console adds a chip for every `tool_call` and `tool_result` event from any node, which with five agents in parallel would bury the lanes. The console skips chips from agents that have a lane, because the lane already shows the tool. The calls and results stay in the state panel. The runner adds `node` to `tool_result` events, as `tool_call` already has, so the console can tell them apart. On restore, the chips are rebuilt only for agents without a lane.

**Live events:** the lanes need progress as it happens, not only when a node finishes.
- The runner adds LangGraph's `custom` stream mode.
- Agents emit progress events through `get_stream_writer()`:
  - `lane` (agent, status, tool, summary);
  - `handoff` (from, to, reason, request).
- The runner forwards these to the browser.
- Other demos emit none, so they are unaffected.

**The graph:**
- All five researchers light up at once.
- Handoff edges flash and count their runs, as now.
- It has a fixed layout: Intake at the top, the five researchers in a row, `join` below them, then Budget and Itinerary, with the handoff edges curving apart.
- Edge labels give each handoff's rule.

### 5.6 The report

- **The model's part:** Itinerary returns structured output, through a tool schema or `with_structured_output`. It contains:
  - a summary line;
  - per day: the date, the weather, and morning, afternoon and evening, each with an activity or meal and its area;
  - notes.
- **The page's part:** the page renders a report card from that output, plus:
  - flights and hotel from the trip file;
  - the cost table from `costs`, so no number is retyped by the model;
  - "What changed and why" from `handoffs`.
- **When the limit was hit:** the card says the handoff limit was reached and lists what is unresolved.

### 5.7 Changes to shared code

- **The runner's edges:**
  - **Today:** [runner.py](../../../src/agentic_solutions/web/runner.py) draws each edge from the last node to finish, which is wrong when nodes run in parallel.
  - **Change:** the drawn edge's source becomes the most recently finished node that has an edge to the starting node in the topology.
  - **Effect on other demos:** none, because their graphs run one node at a time.
- **The run time limit:**
  - **Today:** it is a fixed 90 s.
  - **Change:** it becomes a per-pattern setting in `PatternSpec`. The swarm uses about 240 s.
- **The console:**
  - lane groups, handoff notes and the report card, drawn live from events and on restore from `turns`;
  - `b.active` in [app.js](../../../src/agentic_solutions/web/static/app.js) becomes a set of running nodes, so an error marks the right ones.
- **Offline mode:**
  - **Today:** a script matches only the latest user message.
  - **Change:** the swarm's script must also know which agent is asking, for example from the node name in the run's metadata or from the agent's system prompt.
  - **Coverage:** the full sample runs offline, including the fan-out, a Budget → Hotel handoff in a winter trip, an Itinerary → Activities rain swap, and one follow-up.
  - The mechanism is left to the builder.
- **Registry and catalog:**
  - `PatternSpec` "swarm", as a chat demo;
  - catalog `collaboration/swarm` gets `demo: swarm`;
  - the skeleton graph is replaced by the live one.

### 5.8 Samples and use case

**Sample prompts:**
1. "Plan a 5-day trip to Cape Town". Intake asks for the missing details.
2. "Plan a 5-day trip to Cape Town from Johannesburg for 2 people, 14–18 July 2027, budget R30,000". In winter this gives rain clashes, and the budget is tight enough to trigger a handoff.
3. "Plan a 4-day trip to Cape Town from London for 2, 10–13 February 2027, budget R60,000". This is the summer path.

**Use case text:** a draft `use_case` for the owner to edit, with `[diagram 1]` placing an architecture diagram. The diagram shows Intake → the five researchers in parallel → join → Budget ⇄ researchers, then Itinerary, with the travel MCP server and its six tools.

**Guide:** the Swarm guide's general sections stay. "How this Studio implements it" is rewritten for the live demo, covering:
- mapping, framework concepts and key code;
- `Command` handoffs and the deferred join;
- the custom stream;
- `langgraph-swarm` as the ready-made option;
- A2A as the step for agents in separate services.

## 6. Testing

- **TravelStore:**
  - the same inputs give the same results;
  - weekend and peak pricing;
  - winter rain is likelier;
  - errors for an unknown origin or a bad range;
  - `calculate_trip_cost` sums correctly.
- **MCP server:** each tool through the in-process client; errors are plain.
- **Graph:**
  - Intake asks when details are missing;
  - all five researchers run in one step;
  - the join waits for all five;
  - each agent can reach only its allowed peers;
  - the handoff limit redirects to Itinerary;
  - follow-ups route to `active_agent`;
  - a brief change re-runs the fan-out.
- **Runner:**
  - parallel nodes give correct edges;
  - `custom` events are forwarded;
  - the existing demos' event sequences are unchanged.
- **JS:** lane state from events, handoff notes, and the report card built from state.
- **Offline:** the full sample conversation runs end to end with the expected handoffs.
- **Browser at 1440 × 900:**
  - five lanes run together;
  - the graph lights all five;
  - handoffs are visible;
  - the report renders;
  - a follow-up re-lights only the right lanes;
  - there are no console errors.

## 7. Left to the builder

- **Offline matching:** how offline scripts know which agent is asking.
- **The join:** the exact barrier (deferred node or equivalent), as long as the join waits for all five researchers and no agent decides.
- **Prompts:** the wording of the system prompts, within §5.1.
- **Lane styling,** within the Studio's colours and the desktop width.
- **Data:** the exact hotel, activity and restaurant names (fictional) and the pricing formula.
