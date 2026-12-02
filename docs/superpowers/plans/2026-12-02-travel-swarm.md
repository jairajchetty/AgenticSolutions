# Travel Swarm Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the Swarm skeleton with a live travel-planning swarm.
- Intake asks for any missing details.
- Five researchers run in parallel, each shown in its own live lane.
- Budget and Itinerary hand work to peers, within a limit of handoffs per message.
- Itinerary writes one report, and follow-up messages go to whichever agent is active.

**Architecture:**
- **The graph:** a hand-built LangGraph `StateGraph`, with one node per agent.
  - The fan-out is a `Command(goto=[five names])` from Intake.
  - The wait is a `join` node.
  - Handoffs are `transfer_to_<peer>` tools, which the node turns into `Command(goto=peer)`.
- **Data:** a new deterministic travel MCP server, reached in-process.
- **The page:** the runner forwards LangGraph `custom` stream events (`lane`, `handoff`, `report`), and the console draws them as lanes, notes and a report card. Append-only state logs let a reload redraw them.

**Tech Stack:** Python 3.14, LangGraph 1.2.16, FastMCP (`mcp`), FastAPI, ES modules and `node:test`, Cytoscape.

**Spec:** `docs/superpowers/specs/2026-12-02-travel-swarm-design.md`

## Global Constraints

- **Agents:** `AGENTS = ("intake", "flight", "hotel", "weather", "activities", "restaurants", "budget", "itinerary")`. `RESEARCHERS` is the middle five, in that order.
- **Allowed next steps:**

  ```
  PEERS = {"intake": RESEARCHERS + ("ask",),
           "flight": ("join", "budget"), "hotel": ("join", "budget"), "activities": ("join", "budget"),
           "restaurants": ("join", "budget"), "weather": ("join",),
           "budget": ("flight", "hotel", "activities", "restaurants", "itinerary"),
           "itinerary": ("activities", "restaurants", "hotel", "flight", "intake", "ask")}
  ```

  - Only Budget and Itinerary get `transfer_to_<peer>` tools, one tool per peer in their row (except `ask`).
- **Limits:**
  - `MAX_HANDOFFS = 6` per user message. Only `transfer_to_*` calls count.
  - `MAX_ROUNDS = 3` tool rounds per agent per visit.
  - The swarm's run `timeout_s` is `240`.
- **Prices:** all in ZAR, rounded to whole rand.
- **Data:** destination Cape Town only; origins `JNB`, `DUR` and `LON`. Place, hotel and airline names are fictional.
- **Platform and writing:** desktop only (1440 px). Guide text is plain and concise, for architects.
- **No guessing:** Intake asks for missing details and never invents them.
- **No model arithmetic:** costs come only from `calculate_trip_cost`.
- **Commits:** `git -c user.name=jairajchetty -c user.email=72214094+jairajchetty@users.noreply.github.com commit`, ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

**Plan rulings on the spec** (recorded here, so executors don't relitigate them):
- **R1. Logs keyed by message instead of a `turns` list.**
  - **What the spec says:** `turns`, with `handoffs` cleared per message.
  - **What the plan does:** three append-only logs keyed by message (§ State in Task 4): `lane_log`, `handoffs` and `reports`, plus `turn_starts`.
  - **Why:** five researchers can't all write one `turns` value in the same step without a conflict. Appending with a reducer is safe, and the page groups entries by message. The same information is kept.
- **R2. The report text is not added to `messages`.**
  - **What the spec says:** Itinerary adds a short plain-text version of each report to `messages`.
  - **What the plan does:** Itinerary's prompt includes the latest report from `reports`, and the page redraws report cards from `reports`.
  - **Why:** the serializer drops message names and ids, so the console couldn't tell a report message from a chat answer, and the report would show twice.
- **R3. Budget gets its total by calling `calculate_trip_cost` from code**, built from the chosen options. The model only decides who works next. This enforces the "no model arithmetic" rule.
- **R4. Itinerary's rain check is enforced in code.** A `write_report` call that puts an outdoor activity on a rainy day is refused with a plain message naming the day and the activity. Itinerary must then swap it, or hand off to Activities. This makes the spec's rain handoff reliable rather than left to chance.

## Review Focus

1. **Parallel writes to one key:** two researchers writing the same non-reducer key in one step would raise `InvalidUpdateError`. The fan-out must finish with all five keys set (Task 4 test).
2. **A model that misbehaves:**
   - it calls no tool: Budget defaults to Itinerary, and a researcher keeps its search results' first option;
   - it calls two transfers at once: the first is taken and the rest ignored;
   - it calls a tool that doesn't exist: a plain error is shown, and the call counts as a round.

   The result must be a report, never a crash (Task 5 tests).
3. **The handoff limit reached during the Budget ↔ Hotel loop:** Itinerary writes the report with the cost listed as unresolved (Task 5 test).
4. **A reload after two messages:** each message's lanes, notes and report are redrawn after its own user bubble, and Intake's questions stay in order (Task 7 JS test).
5. **A timeout or error during the fan-out:** every lane still running shows ✕, and every running graph node is marked as an error, not just one (Task 3 runner test, Task 7 JS test).

---

### Task 1: TravelStore (deterministic data)

**Files:**
- Create: `src/agentic_solutions/mcp_servers/travel/__init__.py`, `.../travel/store.py`
- Test: `tests/test_travel_store.py`

**Interfaces:**
- Produces:
  - `class TravelError(ValueError)`, whose message is plain;
  - `class TravelStore` (no constructor arguments), with these methods. Each returns a `dict` that serialises to JSON, and dates are ISO `YYYY-MM-DD` strings:
    - `search_flights(origin, depart_date, return_date, travellers) -> {"flights": [...]}`. Each flight has `id`, `airline`, `depart`, `return`, `stops`, `fare_pp`, `total`.
    - `search_hotels(check_in, check_out, travellers, max_price_per_night=None, area=None) -> {"hotels": [...]}`. Each hotel has `id`, `name`, `area`, `stars`, `nightly`, `nights`, `total`, `amenities`.
    - `get_forecast(start_date, days) -> {"days": [...]}`. Each day has `date`, `conditions`, `high`, `low`, `rain_chance`, `rainy`.
    - `search_activities(area=None, indoor=None, kind=None, date=None) -> {"activities": [...]}`. Each activity has `id`, `name`, `area`, `kind`, `indoor`, `price_pp`, `hours`, `closed`.
    - `search_restaurants(area=None, cuisine=None, price_level=None) -> {"restaurants": [...]}`. Each restaurant has `id`, `name`, `area`, `cuisine`, `price_level`, `price_pp`, `meals`.
    - `calculate_trip_cost(items, budget_zar) -> {"lines": [...], "total", "budget", "difference", "within_budget"}`.
  - `ORIGINS = {"JNB": "Johannesburg", "DUR": "Durban", "LON": "London"}`.

- [ ] **Step 1: Write the failing tests** in `tests/test_travel_store.py`:
  - `test_same_inputs_same_results`: each search called twice with the same arguments returns equal dicts.
  - `test_flights_by_origin`: `LON` fares are more than 4× `JNB` fares for the same dates. There are at most 5 options, sorted by `fare_pp`, and `total == fare_pp * travellers`.
  - `test_peak_and_weekend_cost_more`: the same JNB trip costs more in 2027-12-20..24 than in 2027-03-08..12. A hotel's Friday and Saturday nights cost more than its Monday night.
  - `test_winter_is_wetter`: over 2027, the share of `rainy` days from June to August is at least 3 times the share from December to February. For the 2027-07-14 trip of 5 days, at least one day is `rainy` (the winter sample relies on this).
  - `test_filters`: `search_activities(indoor=True)` returns only indoor activities. `search_hotels(..., area="Camps Bay")` returns only Camps Bay hotels. `max_price_per_night` is respected.
  - `test_errors_are_plain`:
    - an unknown origin `"CPT"` raises `TravelError` matching `JNB, DUR or LON`;
    - a return date before the departure raises `TravelError`;
    - `days=0` and `days=15` both raise;
    - travellers `0` and `9` both raise.
  - `test_trip_cost`: items `[{"label": "Flights", "amount_zar": 2450, "quantity": 2}, {"label": "Hotel", "amount_zar": 7200, "quantity": 1}]` with a budget of `10000` give `total == 12100`, `difference == -2100` and `within_budget is False`.
- [ ] **Step 2: Run the tests.** `.venv/bin/pytest tests/test_travel_store.py -q`. Expected: FAIL (`ModuleNotFoundError`).
- [ ] **Step 3: Implement `store.py`.**
  - **Fixed data:** 12 hotels, 20 activities (at least 6 indoor) and 20 restaurants, across City Bowl, Waterfront, Camps Bay, Constantia, Muizenberg, Woodstock, Sea Point and Hout Bay. There are 4 fictional airlines.
  - **Determinism:** `int(hashlib.sha256(key.encode()).hexdigest(), 16)`, never `random` or `hash()`.
  - **Season factors:** December and January 1.35; June to August 0.85.
  - **Weekends:** a weekend departure (Friday or Sunday) +15%; Friday and Saturday hotel nights +20%.
  - **Monthly rain chance (%):** `[10, 10, 15, 30, 50, 65, 65, 60, 40, 25, 15, 10]`. A day is rainy when the hash of its date, modulo 100, is below that month's chance.
  - **Limits:** at most 14 days per forecast; travellers from 1 to 8.
- [ ] **Step 4: Run the tests.** Same command. Expected: PASS.
- [ ] **Step 5: Commit.** "Travel: deterministic Cape Town data store".

### Task 2: Travel MCP server, client and app wiring

**Files:**
- Create: `src/agentic_solutions/mcp_servers/travel/server.py`, `.../travel/config.py`, `.../travel/__main__.py`
- Modify:
  - `src/agentic_solutions/web/registry.py` (`BuildContext.travel: McpClient | None = None`);
  - `src/agentic_solutions/web/app.py` (an `_open_travel` beside `_open_ontology`, passed into `build_context`).
- Test: `tests/test_travel_server.py`

**Interfaces:**
- Consumes: `TravelStore` and `TravelError` (Task 1).
- Produces:
  - `build_server(store, *, host="127.0.0.1", port=8768) -> FastMCP`, with tools named exactly as the Task 1 methods, all `READ_ONLY`;
  - `TRAVEL_UNAVAILABLE = "Error: the travel service is unavailable."`;
  - `BuildContext.travel`.

- [ ] **Step 1: Write the failing tests** in `tests/test_travel_server.py`, through `InProcessMcpClient(build_server(TravelStore()), unavailable=TRAVEL_UNAVAILABLE)`:
  - `test_lists_the_six_tools`: the tool names are the set of six.
  - `test_tool_returns_store_result`: `search_flights` with JNB, 2027-07-14, 2027-07-18 and 2 travellers equals the store's own result.
  - `test_tool_error_is_plain`: `search_flights` with origin `"CPT"` returns a str starting with `"Error:"` that contains `JNB, DUR or LON`, with no "Error executing tool".
  - `test_bad_arguments_are_plain`: `get_forecast` with `days="x"` returns a str starting with `"Error:"`.
- [ ] **Step 2: Run the tests.** `.venv/bin/pytest tests/test_travel_server.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement the server.**
  - It follows `mcp_servers/ontology/server.py`'s `OntologyServer.call_tool` error mapping, with `TravelError` as the plain error.
  - `items` in `calculate_trip_cost` is a list of a pydantic `CostItem(label: str, amount_zar: float, quantity: int = 1)`.
  - `config.py` holds `TravelSettings` (`TRAVEL_HOST`, `TRAVEL_PORT`).
  - `__main__` mirrors the ontology server's, with `--stdio`.
  - In the app, `_open_travel` sets `app.state.travel_store` and opens `InProcessMcpClient`. On failure, it logs and returns `UnavailableClient(TRAVEL_UNAVAILABLE)`.
- [ ] **Step 4: Run the tests.** Run them, then `.venv/bin/pytest -q`. Expected: PASS, with the full suite green.
- [ ] **Step 5: Commit.** "Travel: MCP server and the Studio's in-process client".

### Task 3: Runner and spec changes for parallel demos

**Files:**
- Modify:
  - `src/agentic_solutions/web/runner.py`;
  - `src/agentic_solutions/web/registry.py` (`PatternSpec.timeout_s: float = 90.0`, `PatternSpec.lanes: tuple[str, ...] = ()`, and `_spec(...)` keywords);
  - `src/agentic_solutions/web/app.py` (pass `timeout_s=spec.timeout_s` and `edges=` to `run_events`; `pattern_detail` adds `"lanes": list(spec.lanes)`);
  - `src/agentic_solutions/web/static/app.js` (`b.active` becomes a `Set`).
- Test: `tests/test_runner.py`, `tests/test_api.py`

**Interfaces:**
- Produces:
  - `run_events(..., edges: Collection[tuple[str, str]] | None = None)`;
  - the event `{"type": "lane"|"handoff"|"report", ...}` passed through unchanged from `custom` stream payloads whose `type` is one of those three (anything else is dropped);
  - `tool_result` events gain `"node"`.

- [ ] **Step 1: Write the failing tests** in `tests/test_runner.py`. Use a tiny test graph: `START → a → (b, c in parallel via Command(goto=["b", "c"])) → d`, where `b` calls `get_stream_writer()({"type": "lane", "agent": "b", "status": "done"})` and also emits `{"type": "other"}`.
  - `test_parallel_edges_follow_the_topology`: with `edges={("__start__","a"),("a","b"),("a","c"),("b","d"),("c","d")}`, the edge events are exactly `("__start__","a")`, `("a","b")`, `("a","c")`, and one or both of `("b","d")`/`("c","d")`. There is no `("b","c")`.
  - `test_custom_events_are_forwarded`: one `lane` event with `agent == "b"`, and no event of type `other`.
  - `test_tool_result_names_its_node`: run the existing `rag` offline sample, and every `tool_result` has `"node"`.
  - `test_existing_sequences_unchanged`: the existing `test_trigger_run_event_sequence` assertions still hold when `edges` is passed from the `qa` topology.
  - In `tests/test_api.py`, `test_pattern_detail_has_lanes`: `/api/patterns/qa` has `"lanes": []`.
- [ ] **Step 2: Run the tests.** `.venv/bin/pytest tests/test_runner.py tests/test_api.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
  - **Streaming:** `stream_mode=["tasks", "messages", "custom"]`.
  - **Edge source:** when a node starts, the source is the most recently finished node `s` with `(s, node)` in `edges`. If `edges` is None or no such node exists, keep today's `last_node` rule.
  - **app.js:** `node_started` adds the node to `b.active`; `node_finished` removes it; `error` marks every node in `b.active` as an error, then clears the set.
- [ ] **Step 4: Run the tests.** Run them, then the full suite and `node --test tests/js/*.test.mjs`. Expected: PASS.
- [ ] **Step 5: Commit.** "Runner: parallel edges, custom events, per-pattern timeout and lanes".

### Task 4: Swarm graph, part 1: state, Intake, researchers, join

**Files:**
- Replace: `src/agentic_solutions/agents/swarm_agent/graph.py`
- Create:
  - `src/agentic_solutions/agents/swarm_agent/tools.py` (model-facing tools);
  - `.../swarm_agent/prompts.py`.
- Modify: `tests/test_skeletons.py` (remove the `swarm_agent` row).
- Test: `tests/test_swarm_graph.py`

**Interfaces:**
- Consumes: an `McpClient` for travel (Task 2), and the `custom` events (Task 3).
- Produces: `build_graph(*, travel: McpClient, checkpointer=None, llm_factory=None)`, plus `AGENTS`, `RESEARCHERS`, `PEERS`, `MAX_HANDOFFS`, `MAX_ROUNDS`, `EDGE_LABELS`, `LAYOUT` and the state below.

**State:** a `TypedDict`. Where a reducer is named, the key uses it.

| Key | Type and reducer |
|---|---|
| `messages` | `add_messages` |
| `brief` | `dict | None` |
| `flights`, `hotel`, `forecast`, `activities`, `restaurants` | `dict | None`; each holds `{"chosen": ..., "options": [...], "summary": str}` |
| `costs` | `dict | None` |
| `tasks` | `dict[str, dict]`, replaced wholesale |
| `work` | `dict[str, list]`, merged by key (`lambda a, b: {**a, **b}`) |
| `lane_log` | `list[dict]`, `operator.add`; each entry is `{turn, agent, status, summary}` |
| `handoffs` | `list[dict]`, `operator.add`; each entry is `{turn, from, to, reason, request, chosen: bool}` |
| `reports` | `list[dict]`, `operator.add`; each entry is `{turn, report}` |
| `turn_starts` | `list[int]`, `operator.add`; the index in `messages` of each turn's user message |
| `active_agent` | `str` |

- [ ] **Step 1: Write the failing tests** in `tests/test_swarm_graph.py`.
  - **Fakes:** a fake travel client backed by a real `TravelStore`, and a `RecordingModel` like `test_knowledge_graph_graph.py`'s. Its replies are routed by the `Agent: <name>` first line of the system prompt, so each agent's replies come from its own queue.
  - **Tests:**
    - `test_topology_draws_allowed_moves_only`: the topology's edges out of each agent equal `PEERS[agent]` (with `ask` for `ask`). `join → budget` exists, and `__start__ → ask` exists.
    - `test_intake_asks_when_details_are_missing`: Intake replies with text and no tool. The run pauses at `ask`, `active_agent == "intake"`, and no researcher ran.
    - `test_intake_brief_starts_all_five_in_one_step`: Intake calls `set_brief(origin="JNB", start_date="2027-07-14", nights=4, travellers=2, budget_zar=30000, interests=[])`. All five researcher nodes start in the same superstep (check `tasks` stream events by step). All five result keys are set after `join`, and `join` runs once.
    - `test_bad_brief_is_refused_plainly`: `set_brief(origin="CPT", ...)` gives a tool message naming the allowed origins. The model's next reply is used.
    - `test_researcher_keeps_first_option_when_model_submits_nothing`: Hotel's model makes no tool calls. `hotel.chosen` is the first option of its search, which the node runs itself if the model never searched.
    - `test_lane_events`: the custom stream holds `running` then `done` for each researcher, with a non-empty `summary` on `done`.
    - `test_researcher_work_stays_out_of_messages`: after the fan-out, `messages` holds only user, Intake and Itinerary messages, and `work["flight"]` holds Flight's tool exchange.
- [ ] **Step 2: Run the tests.** `.venv/bin/pytest tests/test_swarm_graph.py tests/test_skeletons.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - **System prompts:** each agent's system prompt starts with `Agent: <name>`. The human message holds `TRIP FILE (JSON):` followed by the state's brief, the result keys, costs, the agent's task and the latest report.
  - **`ask`:**
    - it reuses `interrupt_chat_agent.ask`, appends `turn_starts`, and routes to `active_agent` (`intake` if unset);
    - an empty message goes back to `ask`;
    - `stop` ends the conversation.
  - **Intake:**
    - its tool is `set_brief`, validated against `ORIGINS`, ISO dates, nights 1–14, travellers 1–8 and a budget above 0;
    - a text reply goes to `ask` and sets `active_agent = "intake"`;
    - a valid brief gives `Command(goto=list(RESEARCHERS))` and clears `tasks`.
  - **Researchers:**
    - **Tools:** each researcher is bound to its one search tool and `submit(option_ids: list[str], summary: str)`, for at most `MAX_ROUNDS` rounds.
    - **Results:** the chosen records are looked up by id from that visit's tool results. Weather's choice is the whole forecast.
    - **Lane events:** each researcher emits `lane` events through `get_stream_writer()`.
    - **Next step:** it goes to `join` when it has no task, and to `budget` when `tasks` holds one for it; it then clears its task.
    - **Lane log:** it writes `lane_log` entries.
  - **`join`:** a plain node with a static edge to `budget`.
  - **Budget and Itinerary:** in this task, stubs that go to `ask` (Task 5 replaces them).
  - **Layout and labels:** `LAYOUT` positions are `ask (500,0)`, `__start__ (500,-90)`, `__end__ (760,0)`, `intake (500,110)`, the researchers at y 250 and x 100, 300, 500, 700, 900, `join (500,380)`, `budget (300,500)` and `itinerary (700,500)`. Choose `bends` so paired edges separate. `EDGE_LABELS` gives every conditional edge a short label and a rule.
- [ ] **Step 4: Run the tests.** Run them, then the full suite. Expected: PASS.
- [ ] **Step 5: Commit.** "Swarm: travel state, Intake and the parallel researchers".

### Task 5: Swarm graph, part 2: Budget, Itinerary, handoffs, report, follow-ups

**Files:**
- Modify: `src/agentic_solutions/agents/swarm_agent/graph.py`, `.../tools.py`, `.../prompts.py`
- Test: `tests/test_swarm_graph.py`

**Interfaces:**
- Produces:
  - **The handoff:** `transfer_to_<peer>(reason: str, request: str)`. It appends `handoffs` (`chosen=True`), sets `tasks[peer]` and emits a `handoff` event.
  - **The report tool:** `write_report(summary: str, days: list[{date, morning, afternoon, evening}], notes: list[str], unresolved: list[str])`.
  - **The report record** (in `reports` and the `report` event): `{summary, days: [{date, weather, morning, afternoon, evening}], notes, unresolved, flights, hotel, costs, changes: [{from, to, reason}], limit_reached: bool}`. Its `weather`, `flights`, `hotel`, `costs` and `changes` come from state, not from the model.

- [ ] **Step 1: Write the failing tests** (same fakes as Task 4):
  - `test_budget_hands_off_when_over_and_hotel_returns_to_budget`: Budget's model calls `transfer_to_hotel`. Hotel runs alone with its task, then Budget runs again. `handoffs` holds Budget → Hotel (`chosen`) and Hotel → Budget (not chosen). Only Budget → Hotel counts toward the limit.
  - `test_budget_total_comes_from_the_tool`: `costs.total` equals `TravelStore().calculate_trip_cost(...)` for the chosen items. Budget's model never receives an arithmetic task; check that its bound tools are only transfers.
  - `test_rainy_outdoor_report_is_refused`: Itinerary's `write_report` puts an outdoor activity on a rainy day. The tool message names the day and the activity, and no report is recorded. Its next reply, `transfer_to_activities`, runs Activities, then Budget, then Itinerary.
  - `test_limit_forces_a_report_with_unresolved`: Budget calls `transfer_to_hotel` 7 times in a row. The 7th is redirected to Itinerary, which is bound to `write_report` only (`tool_choice` forced). The report has `limit_reached` true and `unresolved` non-empty.
  - `test_two_transfers_take_the_first`, `test_no_transfer_defaults_to_itinerary`, `test_unknown_tool_is_a_plain_error_and_a_round`.
  - `test_report_event_and_log`: one `report` custom event, `reports[-1]["turn"]` equal to the current turn, and `active_agent == "itinerary"` at the pause.
  - **Follow-ups:**
    - `test_followup_question_answered_without_handoff`: after a report, "What's the weather on day 2?" makes Itinerary reply with text. No handoff, no researcher.
    - `test_followup_narrow_change`: "Swap the hotel for something near the beach" runs Itinerary → Hotel → Budget → Itinerary, and gives a new report.
    - `test_followup_brief_change_reruns_fanout`: "Make it 7 days" runs Itinerary → Intake → all five researchers.
- [ ] **Step 2: Run the tests.** `.venv/bin/pytest tests/test_swarm_graph.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** Follow the rulings R3 and R4 and the Global Constraints.
  - **Counting handoffs:** the count is the number of `handoffs` with `chosen` set and the current `turn`.
  - **The limit:** at the limit, any transfer is redirected to Itinerary with `tasks["itinerary"] = {"forced": True, ...}`.
  - **Itinerary's text answers:** a text reply goes to `ask` with `active_agent = "itinerary"`.
- [ ] **Step 4: Run the tests.** Run them, then the full suite. Expected: PASS.
- [ ] **Step 5: Commit.** "Swarm: Budget, Itinerary, handoffs, the report and follow-ups".

### Task 6: Offline script, registry and catalog

**Files:**
- Modify:
  - `src/agentic_solutions/web/offline/scripts.py` (`SWARM` script, `SCRIPTS["swarm"]`);
  - `src/agentic_solutions/web/registry.py` (spec `"swarm"`);
  - `src/agentic_solutions/web/catalog.yaml` (`collaboration/swarm` gets `demo: swarm`).
- Test: `tests/test_swarm_offline.py`, `tests/test_registry.py` (existing tests must pass)

**Interfaces:**
- Consumes: `build_graph` (Tasks 4 and 5), the `BuildContext.travel` field and the `PatternSpec.lanes` and `timeout_s` fields (Tasks 2 and 3).
- Produces:
  - **The spec:** `PATTERNS["swarm"]`, with:
    - title "Swarm: a travel-planning team with no manager";
    - mode `chat`;
    - `lanes=RESEARCHERS`, `timeout_s=240`;
    - the layout and edge labels from Task 4.
  - **The samples:**
    1. `"Plan a 5-day trip to Cape Town"`;
    2. `"Plan a 5-day trip to Cape Town from Johannesburg for 2 people, 14–18 July 2027, budget R30,000"`;
    3. `"Plan a 4-day trip to Cape Town from London for 2, 10–13 February 2027, budget R60,000"`.

- [ ] **Step 1: Write the failing tests** in `tests/test_swarm_offline.py`, using the real `TravelStore` through `InProcessMcpClient`, `offline_factory("swarm", 0)` and the full graph:
  - `test_sample_1_asks_then_plans`: sample 1 pauses with Intake asking for origin, dates, travellers and budget. The reply "From Johannesburg, 2 people, 14–18 July 2027, budget R30,000" gives a report.
  - `test_winter_sample_shows_both_handoffs`: sample 2's chosen handoffs are exactly `[("budget","hotel"), ("budget","itinerary"), ("itinerary","activities"), ("budget","itinerary")]`. That is 4, under the limit. The report has no day with an outdoor activity on a rainy day, and `costs.within_budget` is true.
  - `test_summer_sample_has_no_rain_swap`: sample 3 has no Itinerary → Activities handoff.
  - `test_followup_offline`: after sample 2, "Swap the hotel for something near the beach" gives a report whose hotel `area == "Camps Bay"`.
- [ ] **Step 2: Run the tests.** `.venv/bin/pytest tests/test_swarm_offline.py tests/test_registry.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement the `SWARM` script.**
  - **Structure:** one rule, `match=lambda _t: True`, whose reply function reads the `Agent: <name>` line and the `TRIP FILE (JSON)` block from the messages, then returns that agent's next scripted step.
  - **Intake:** it recognises the samples' and the reply's origin, dates, travellers and budget with regexes. Anything else gets a question.
  - **Choices:**
    - Hotel first picks its highest-rated option, so the winter budget is exceeded.
    - After a task, it picks the cheapest option that meets the request (Camps Bay when the request names the beach).
    - Itinerary first places the outdoor activities on day 1 onwards. That trips the rain check in winter, so the swap follows from R4.
  - **The registry test:** `test_every_sample_hits_a_specific_rule` must pass. Make sure sample 1 matches a rule and doesn't fall through to the fallback.
  - **Registry and catalog:** register the spec and add the catalog `demo:` line.
- [ ] **Step 4: Run the tests.** Run them, then the full suite. Expected: PASS.
- [ ] **Step 5: Commit.** "Swarm: offline script and the live demo registered".

### Task 7: Console lanes, handoff notes, report card, restore

**Files:**
- Create: `src/agentic_solutions/web/static/lanes.js` (pure helpers)
- Modify: `src/agentic_solutions/web/static/console.js`, `.../static/app.js` (pass `lanes: pattern.lanes` to `createConsole`), `.../static/styles.css`
- Test: `tests/js/lanes.test.mjs`

**Interfaces:**
- Consumes: the `lane`, `handoff` and `report` events (Task 3), and the state logs (Task 4).
- Produces, in `lanes.js`:
  - `applyLane(group, evt) -> group`, where `group` is `{agents: {[agent]: {status, tool, summary}}, notes: [...]}`;
  - `turnsFromState(values) -> [{at, lanes: {[agent]: {status, summary}}, handoffs: [...], report}]`;
  - `reportSections(report) -> {summary, travel: [...rows], days: [...rows], costs: [...rows], total, changes: [...], unresolved: [...]}`.

- [ ] **Step 1: Write the failing tests** in `tests/js/lanes.test.mjs`:
  - `applyLane tracks each agent's status, tool and summary`: `running` with tool `search_flights`, then `done` with a summary. The latest event wins, and a second `running` after `done` re-lights the lane.
  - `turnsFromState groups logs by turn and places each after its user message`: two turns, with `turn_starts` `[0, 4]`, give `at` values 0 and 4, with each turn's lanes, handoffs and report. A turn with only an Intake question has empty lanes and a null report.
  - `turnsFromState marks unfinished lanes as error`: a `running` entry with no later `done` comes back as `error`.
  - `reportSections builds the cost rows from costs, not the summary`: the rows equal `costs.lines`, and the total equals `costs.total`. `changes` comes from the report, and `unresolved` shows when `limit_reached` is set.
- [ ] **Step 2: Run the tests.** `node --test tests/js/lanes.test.mjs`. Expected: FAIL.
- [ ] **Step 3: Implement `lanes.js` and the console.**
  - **`createConsole({..., lanes = []})`:**
    - on a pattern with lanes, the first `lane` event of a run draws a lane group, with all five cards idle, then updated;
    - a `handoff` event adds a note under the group;
    - a `report` event adds the report card.
  - **Chips and tokens:** `token`, `tool_call` and `tool_result` events whose `node` is in `lanes` are not drawn in the chat.
  - **Errors:** an `error` event marks the group's running lanes as `error`.
  - **Restore:** `restore()` draws the messages, and after the user message at each turn's `at`, it draws that turn's group, notes and report from `turnsFromState`.
  - **Styling:** the cards sit five across the chat column, and the report card uses the sheet styles. Desktop only.
- [ ] **Step 4: Run the tests.** `node --test tests/js/*.test.mjs`, then the full Python suite. Expected: PASS.
- [ ] **Step 5: Commit.** "Console: live lanes, handoff notes and the trip report".

### Task 8: Guide, use case, diagram and browser check

**Files:**
- Modify:
  - `src/agentic_solutions/agents/swarm_agent/explanation.md` (rewrite "How this Studio implements it");
  - `src/agentic_solutions/web/catalog.yaml` (a draft `use_case` with `[diagram 1]` and `use_case_diagrams: [swarm-architecture.svg]`).
- Create: `src/agentic_solutions/web/static/diagrams/swarm-architecture.svg`
- Test: the existing `tests/test_guides.py` and `tests/test_catalog.py`

- [ ] **Step 1: Rewrite the guide section** in the format `test_guides.py` enforces (Mapping, Framework concepts, Key code). It covers:
  - each agent's node;
  - `Command(goto=[...])` for the fan-out and `join`;
  - `transfer_to_*` tools turned into `Command(goto=peer)`;
  - the handoff limit;
  - `active_agent` saved by the checkpointer;
  - `get_stream_writer` for lanes;
  - `langgraph-swarm` as the ready-made option;
  - A2A as the step for agents in separate services.

  Update the guide's "Related patterns" only if `test_guides.py` requires it. Draft the `use_case` (3 short paragraphs and the diagram tag).
- [ ] **Step 2: Draw `swarm-architecture.svg`** in the style of `knowledge-graph-architecture.svg`:
  - scoped `.swa` classes and `swa-` ids;
  - Intake → the five researchers → join → Budget ⇄ researchers → Itinerary;
  - the travel MCP server with its six tools.
- [ ] **Step 3: Run the tests.** `.venv/bin/pytest -q` and `node --test tests/js/*.test.mjs`. Expected: all pass.
- [ ] **Step 4: Browser check.** Server on port 8010, headless Chrome at 1440 × 900 over CDP, offline mode:
  - sample 2 shows five lanes running at once and the graph lighting all five;
  - the Budget → Hotel and Itinerary → Activities notes appear;
  - the report card renders with the cost table;
  - a follow-up re-lights only the Hotel lane;
  - a reload redraws both turns;
  - the use case diagram shows;
  - there are no console errors.
- [ ] **Step 5: Commit.** "Swarm: guide, use case and architecture diagram".
