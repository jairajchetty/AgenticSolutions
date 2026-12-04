# Swarm

## What it is
A team of agents with no manager, who pass the conversation between them. The agent currently in charge either answers or hands over to a colleague better suited to the question, much like a phone call transferred between departments. The system usually remembers who has the conversation, so your next message goes straight to them.

## When to use it
- Distinct specialists should own the conversation in turn, such as refunds and then troubleshooting.
- Who acts next is best decided by the agent doing the work, not by a central planner.
- Fewer hops matter: there is no coordinator call between agents.
- Not when one place must decide and account for every step. Without a coordinator, the overall flow is harder to predict, constrain and audit.

## How it works
Roles:
- **Entry agent**: receives the first turn and answers it or hands it off. It is a peer, not a manager.
- **Specialist peers**: each with its own instructions and tools, and a list of peers it may hand off to.
- **Active-agent record**: notes who currently holds the conversation.

Flow:
1. The entry agent reads the request and answers it, or hands off to a peer.
2. A handoff updates the active-agent record and passes the conversation on.
3. The active peer works on the request, then answers or hands off to another peer.
4. The next user turn goes to whichever agent is active.

## Design considerations
- **Handoff targets:** letting any agent reach any other is flexible; listing each agent's allowed targets keeps the flow predictable and easier to test.
- **What moves with a handoff:** passing the full conversation keeps context; passing a summary keeps the receiver focused but can drop detail.
- **Handoff limit:** peers can bounce a request back and forth. Cap handoffs per turn, or detect repeats.
- **Peer descriptions:** each agent decides on its own when and to whom to hand off, so it needs a clear picture of what each peer handles.
- **Persisting the active agent:** save it with the conversation, or the next turn starts over at the entry agent.
- **Observability:** with no central view, log each handoff with its reason so the run can be followed afterwards.

## Trade-offs
- No central view: following who did what, and why, is harder than with a coordinator.
- Handoffs can loop between peers without a limit.
- Avoids a coordinator hop, so a simple handoff can be quicker and cheaper.
- Adding a peer means updating the handoff knowledge of every agent that should reach it.

## Related patterns
- The dividing line across the three multi-agent patterns: Swarm has no coordinator at all. [[collaboration/supervisor]] has one coordinator that routes every step, and [[collaboration/hierarchy]] stacks supervisors of supervisors.
- [[execution/routing]] makes one up-front choice of specialist; in a swarm the specialists keep choosing as the conversation goes on.
- [[collaboration/single-agent]] is the baseline: one agent, no handoffs.

## How this Studio implements it

### Mapping
- **User turn** → `ask`: waits for your message and sends it to the active agent: Intake until a plan exists, then Itinerary.
- **Entry agent** → `intake`: turns the request into a trip brief with `set_brief`, checked in code. A missing or invalid detail is asked for, never guessed.
- **Specialist peers, researching at once** → `flight`, `hotel`, `weather`, `activities` and `restaurants`: each runs one search on the travel MCP server and submits its choice.
- **Barrier** → `join`: runs once all five researchers have finished, then hands to Budget.
- **Specialist peer that checks cost** → `budget`: totals the chosen options with the server's `calculate_trip_cost`, called from code, then its model hands a cut to one researcher or passes to Itinerary.
- **Specialist peer that plans the days** → `itinerary`: writes the report, answers follow-up questions, and hands a change to a researcher or a changed brief to Intake.
- **Allowed handoffs** → `PEERS`: each agent's list of who it may hand to. Only Budget and Itinerary choose; a researcher given a task always returns to Budget.
- **Active-agent record** → the `active_agent` state key.
- **Handoff log** → `handoffs`, with each handoff's reason and request, shown as notes in the trace and listed in the report.
- **Travel data** → the `travel` MCP server: six read-only tools (`search_flights`, `search_hotels`, `get_forecast`, `search_activities`, `search_restaurants`, `calculate_trip_cost`) over fictional Cape Town data, priced in rand.

### Framework concepts
- **Fan-out with `Command`:** a valid brief makes Intake return `Command(goto=[...])` naming all five researchers, which run in the same step. Each writes only its own state key, so the parallel writes never collide. Each returns `Command(goto="join")`, and `join` runs once, in the next step.
- **Handoff tools:** Budget and Itinerary get one `transfer_to_<peer>` tool per peer, with a reason and a request. The node reads the call and returns `Command(goto=peer)` with the receiver's task, so the handoff and its state update happen in one step. Only the first transfer in a reply is taken.
- **Typed targets:** each node's return type is `Command[Literal[...]]` built from `PEERS`, which is how the Studio draws every allowed handoff.
- **Handoff limit:** at most 6 chosen handoffs per user message. After that any transfer goes to Itinerary, which must write the report and list what is unresolved.
- **Rules in code, not in the prompt:** the cost total comes only from `calculate_trip_cost`, and a report that puts an outdoor activity on a rainy day is refused, so Itinerary swaps it or hands off to Activities.
- **Checkpointing:** the SQLite checkpointer saves `active_agent` with the conversation, so a follow-up goes straight to Itinerary, and a reload redraws every turn from the saved logs.
- **Lanes:** each researcher reports its progress with `langgraph.config.get_stream_writer`; the page shows these events as five parallel lanes.
- **Ready-made option:** `langgraph-swarm` provides `create_swarm` and `create_handoff_tool` for the same handoff pattern when you need no fan-out or code-enforced rules.
- **Separate services:** here every agent is a node in one graph. When agents run as separate services owned by different teams, an agent-to-agent protocol such as A2A carries the same handoff between them.

### Key code
How a `transfer_to_<peer>` call becomes a handoff, with the limit enforced in code:
```python
def _handoff(state: State, sender: str, peer: str, args: dict, update: dict) -> Command:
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
```

### Try this
- Send `Plan a 5-day trip to Cape Town from Johannesburg for 2 people, 14–18 July 2027, budget R30,000`. Five lanes run at once. The trip is about R14,600 over budget, so Budget hands the hotel to `hotel`; rain is forecast, so Itinerary hands the outdoor days to `activities`. Each handoff shows as a note with its reason.
- Then send `Swap the hotel for something in the City Bowl`. The message goes to Itinerary, the active agent, which hands only the hotel on. Budget rechecks the cost and a new report follows.
- Then send `How much does the trip cost?`. Itinerary answers from the report, with no handoff.
- Send `Plan a 5-day trip to Cape Town`. Intake asks for the missing details instead of guessing them.
- Reload the page after two messages: each message's lanes, notes and report are redrawn in order.
- Compare with [[collaboration/supervisor]], where every one of these handoffs would pass through one coordinator.
