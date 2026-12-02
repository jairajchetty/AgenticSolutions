// Lane groups, handoff notes and the trip report (travel swarm spec §5.5–5.6).
//
// Pure helpers for console.js: no DOM here, so node:test covers them.
//   emptyGroup(lanes)        -> {agents: {[agent]: {status, tool, summary}}, notes: []}
//   applyLane(group, evt)    -> a new group, after a `lane`, `handoff` or `error` event
//   showsSteps(lanes)        -> false when tool chips and tokens stay out of the chat
//   turnsFromState(values)   -> one entry per user message, from the state's logs
//   reportSections(report)   -> what the report card shows

const IDLE = { status: "idle", tool: "", summary: "" };

export const agentName = (id) => (id ? id.charAt(0).toUpperCase() + id.slice(1) : "");
export const rand = (n) => `R${Number(n).toLocaleString("en-US")}`;

// A pattern with lanes shows its agents' work as lanes, handoff notes and the
// report, so raw tool chips and stray tokens stay out of the chat (they would
// bury the report, and a reload has none). The state panel still lists them.
export const showsSteps = (lanes) => !lanes || lanes.length === 0;

export function emptyGroup(lanes) {
  return { agents: Object.fromEntries(lanes.map((a) => [a, { ...IDLE }])), notes: [] };
}

// A handoff note. A move no agent chose (a researcher returning its revision to
// Budget, Budget's default to Itinerary, the limit's redirect) is the quiet kind.
function note({ from, to, reason, request }, quiet) {
  return { from, to, reason: reason ?? "", request: request ?? "", quiet };
}

export function applyLane(group, evt) {
  const agents = { ...group.agents };
  let notes = group.notes;
  if (evt.type === "lane" && evt.agent in agents) {
    const { status, tool, summary } = evt;
    agents[evt.agent] = { status, tool: tool || agents[evt.agent].tool,
                          summary: summary || agents[evt.agent].summary };
  } else if (evt.type === "handoff") {
    notes = [...notes, note(evt, evt.chosen === false)];
  } else if (evt.type === "error") {
    for (const [a, lane] of Object.entries(agents)) {
      if (lane.status === "running") agents[a] = { ...lane, status: "error" };
    }
  }
  return { agents, notes };
}

// "Budget → Hotel: R4,000 over; find under R1,800 a night."
export function handoffText({ from, to, reason, request }) {
  const why = [reason, request].filter((s) => s && s.trim()).join("; ");
  return `${agentName(from)} → ${agentName(to)}${why ? `: ${why}` : ""}`;
}

// Group the state's logs (lane_log, handoffs, reports) by user message. Each
// entry's `at` is the index in `messages` of that message's user bubble.
// A lane still `running` in a saved state never finished: it shows as error.
export function turnsFromState(values) {
  const of = (key, turn) => (values[key] || []).filter((e) => e.turn === turn);
  return (values.turn_starts || []).map((at, turn) => {
    const lanes = {};
    for (const e of of("lane_log", turn)) {
      lanes[e.agent] = { status: e.status === "running" ? "error" : e.status, summary: e.summary ?? "" };
    }
    const handoffs = of("handoffs", turn).map((h) => note(h, h.chosen === false));
    const report = of("reports", turn).at(-1)?.report ?? null;
    return { at, lanes, handoffs, report };
  });
}

function weatherText(w) {
  if (!w) return "";
  const range = w.low != null && w.high != null ? `, ${w.low}–${w.high} °C` : "";
  return `${w.conditions ?? ""}${range}`;
}

function travelRows(flight, hotel) {
  const rows = [];
  if (flight) {
    const stops = flight.stops ? `${flight.stops} stop${flight.stops > 1 ? "s" : ""}` : "direct";
    rows.push({ label: "Flight",
                detail: `${flight.airline} · ${flight.depart} to ${flight.return} · ${stops} · ${rand(flight.fare_pp)} pp return` });
  }
  if (hotel) {
    rows.push({ label: "Hotel",
                detail: `${hotel.name}, ${hotel.area} · ${hotel.stars}-star · ${rand(hotel.total)} for ${hotel.nights} night${hotel.nights === 1 ? "" : "s"}` });
  }
  return rows;
}

// The report card's content. Every figure comes from `costs` (calculate_trip_cost),
// never from the model's text; "What changed and why" comes from the handoffs.
export function reportSections(report) {
  const costs = report.costs || null;
  return {
    summary: report.summary ?? "",
    travel: travelRows(report.flights, report.hotel),
    days: (report.days || []).map((d) => ({
      date: d.date, weather: weatherText(d.weather),
      morning: d.morning ?? "", afternoon: d.afternoon ?? "", evening: d.evening ?? "",
    })),
    costs: costs ? costs.lines : [],
    total: costs ? costs.total : null,
    budget: costs ? costs.budget : null,
    difference: costs ? costs.difference : null,
    changes: (report.changes || []).map(handoffText),
    notes: report.notes || [],
    unresolved: report.unresolved || [],
    limitReached: Boolean(report.limit_reached),
  };
}
