// Unit tests for the swarm console's pure helpers: lane groups, the restore
// grouping and the report card's sections (travel swarm Task 7).
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  applyLane, emptyGroup, handoffText, reportSections, showsSteps, turnsFromState,
} from "../../src/agentic_solutions/web/static/lanes.js";

const LANES = ["flight", "hotel", "weather", "activities", "restaurants"];
const lane = (agent, status, tool = "", summary = "") => ({ type: "lane", agent, status, tool, summary });

test("emptyGroup draws every lane idle, with no notes", () => {
  const g = emptyGroup(LANES);
  assert.deepEqual(Object.keys(g.agents), LANES);
  for (const a of LANES) assert.deepEqual(g.agents[a], { status: "idle", tool: "", summary: "" });
  assert.deepEqual(g.notes, []);
});

test("applyLane tracks each agent's status, tool and summary", () => {
  let g = emptyGroup(LANES);
  g = applyLane(g, lane("flight", "running", "search_flights"));
  assert.deepEqual(g.agents.flight, { status: "running", tool: "search_flights", summary: "" });
  g = applyLane(g, lane("flight", "done", "search_flights", "SkyNorth, R2,450 pp return"));
  assert.deepEqual(g.agents.flight, { status: "done", tool: "search_flights", summary: "SkyNorth, R2,450 pp return" });
  assert.equal(g.agents.hotel.status, "idle");
  // A revision re-lights the lane; the last result stays until the new one arrives.
  g = applyLane(g, lane("flight", "running", "search_flights"));
  assert.equal(g.agents.flight.status, "running");
  assert.equal(g.agents.flight.summary, "SkyNorth, R2,450 pp return");
});

test("applyLane does not change the group it was given", () => {
  const g = emptyGroup(LANES);
  applyLane(g, lane("hotel", "running", "search_hotels"));
  applyLane(g, { type: "handoff", from: "budget", to: "hotel", reason: "r", request: "q" });
  assert.equal(g.agents.hotel.status, "idle");
  assert.deepEqual(g.notes, []);
});

test("applyLane adds a handoff note; an unchosen move is quiet, as after a reload", () => {
  let g = emptyGroup(LANES);
  g = applyLane(g, { type: "handoff", from: "budget", to: "hotel", reason: "R4,000 over", request: "Find under R1,800 a night.", chosen: true });
  g = applyLane(g, { type: "handoff", from: "hotel", to: "budget", reason: "Revised: Harbour Rest", request: "Recheck the cost.", chosen: false });
  g = applyLane(g, { type: "handoff", from: "budget", to: "itinerary", reason: "No handoff chosen.", request: "Build the days.", chosen: false });
  assert.deepEqual(g.notes, [
    { from: "budget", to: "hotel", reason: "R4,000 over", request: "Find under R1,800 a night.", quiet: false },
    { from: "hotel", to: "budget", reason: "Revised: Harbour Rest", request: "Recheck the cost.", quiet: true },
    { from: "budget", to: "itinerary", reason: "No handoff chosen.", request: "Build the days.", quiet: true },
  ]);
  const live = g.notes.map((n) => n.quiet);
  const saved = turnsFromState({ turn_starts: [0], handoffs: [
    { turn: 0, from: "budget", to: "hotel", chosen: true },
    { turn: 0, from: "hotel", to: "budget", chosen: false },
    { turn: 0, from: "budget", to: "itinerary", chosen: false },
  ] })[0].handoffs.map((n) => n.quiet);
  assert.deepEqual(live, saved);
});

test("showsSteps hides raw tool chips and tokens only in a pattern with lanes", () => {
  assert.equal(showsSteps([]), true);
  assert.equal(showsSteps(undefined), true);
  assert.equal(showsSteps(LANES), false);
});

test("applyLane marks every running lane as error on an error event", () => {  // Review Focus 5
  let g = emptyGroup(LANES);
  for (const a of LANES) g = applyLane(g, lane(a, "running", `t-${a}`));
  g = applyLane(g, lane("weather", "done", "t-weather", "2 of 5 days rainy"));
  g = applyLane(g, { type: "error", message: "The run timed out." });
  assert.deepEqual(LANES.map((a) => g.agents[a].status), ["error", "error", "done", "error", "error"]);
  assert.equal(g.agents.weather.summary, "2 of 5 days rainy");
});

test("applyLane ignores a lane event for an agent without a lane", () => {
  const g = applyLane(emptyGroup(LANES), lane("budget", "running"));
  assert.deepEqual(Object.keys(g.agents), LANES);
});

test("handoffText reads like the design's note", () => {
  assert.equal(handoffText({ from: "budget", to: "hotel", reason: "R4,000 over", request: "find under R1,800 a night." }),
    "Budget → Hotel: R4,000 over; find under R1,800 a night.");
  assert.equal(handoffText({ from: "budget", to: "itinerary", reason: "No handoff chosen.", request: "" }),
    "Budget → Itinerary: No handoff chosen.");
});

const REPORT_1 = { summary: "Five days in Cape Town", limit_reached: false };
const REPORT_2 = { summary: "Cheaper hotel", limit_reached: false };

test("turnsFromState groups logs by turn and places each after its user message", () => {  // Review Focus 4
  const values = {
    messages: [
      { role: "user", content: "Plan a 5-day trip to Cape Town" },
      { role: "assistant", content: "Where from, when, for how many, and what budget?" },
      { role: "user", content: "From JNB, 14 July 2027, 2 people, R30,000" },
      { role: "user", content: "Cheaper hotel please" },
      { role: "user", content: "Thanks" },
    ],
    turn_starts: [0, 2, 3],
    lane_log: [
      { turn: 1, agent: "flight", status: "done", summary: "SkyNorth" },
      { turn: 1, agent: "hotel", status: "done", summary: "Bay Lodge" },
      { turn: 2, agent: "hotel", status: "done", summary: "Harbour Rest" },
    ],
    handoffs: [
      { turn: 1, from: "budget", to: "itinerary", reason: "Within budget", request: "Plan the days.", chosen: true },
      { turn: 2, from: "itinerary", to: "hotel", reason: "Cheaper", request: "Under R1,500.", chosen: true },
      { turn: 2, from: "hotel", to: "budget", reason: "Revised: Harbour Rest", request: "Recheck the cost.", chosen: false },
    ],
    reports: [{ turn: 1, report: REPORT_1 }, { turn: 2, report: REPORT_2 }],
  };
  const turns = turnsFromState(values);
  assert.deepEqual(turns.map((t) => t.at), [0, 2, 3]);
  // Turn 0: only Intake's question, so nothing to draw.
  assert.deepEqual(turns[0], { at: 0, lanes: {}, handoffs: [], report: null });
  assert.deepEqual(turns[1].lanes, { flight: { status: "done", summary: "SkyNorth" }, hotel: { status: "done", summary: "Bay Lodge" } });
  assert.deepEqual(turns[1].handoffs, [
    { from: "budget", to: "itinerary", reason: "Within budget", request: "Plan the days.", quiet: false },
  ]);
  assert.equal(turns[1].report, REPORT_1);
  assert.deepEqual(turns[2].lanes, { hotel: { status: "done", summary: "Harbour Rest" } });
  assert.deepEqual(turns[2].handoffs.map((h) => [h.from, h.to, h.quiet]), [["itinerary", "hotel", false], ["hotel", "budget", true]]);
  assert.equal(turns[2].report, REPORT_2);
});

test("turnsFromState takes the latest entry per lane and the latest report per turn", () => {
  const turns = turnsFromState({
    turn_starts: [0],
    lane_log: [
      { turn: 0, agent: "hotel", status: "done", summary: "Bay Lodge" },
      { turn: 0, agent: "hotel", status: "done", summary: "Harbour Rest" },
    ],
    reports: [{ turn: 0, report: REPORT_1 }, { turn: 0, report: REPORT_2 }],
  });
  assert.deepEqual(turns[0].lanes.hotel, { status: "done", summary: "Harbour Rest" });
  assert.equal(turns[0].report, REPORT_2);
});

test("turnsFromState marks unfinished lanes as error", () => {
  const turns = turnsFromState({
    turn_starts: [0],
    lane_log: [
      { turn: 0, agent: "flight", status: "running", summary: "" },
      { turn: 0, agent: "hotel", status: "running", summary: "" },
      { turn: 0, agent: "hotel", status: "done", summary: "Bay Lodge" },
    ],
  });
  assert.equal(turns[0].lanes.flight.status, "error");
  assert.equal(turns[0].lanes.hotel.status, "done");
});

test("turnsFromState copes with a state that has no logs", () => {
  assert.deepEqual(turnsFromState({}), []);
  assert.deepEqual(turnsFromState({ turn_starts: [0] }), [{ at: 0, lanes: {}, handoffs: [], report: null }]);
});

const COSTS = {
  lines: [
    { label: "Flight SkyNorth", amount_zar: 2450, quantity: 2, subtotal: 4900 },
    { label: "Hotel Bay Lodge", amount_zar: 9000, quantity: 1, subtotal: 9000 },
  ],
  total: 13900,
  budget: 30000,
  difference: 16100,
  within_budget: true,
};

const REPORT = {
  summary: "Five days in Cape Town, R13,900 all in.",  // a number in the summary is never used for the table
  days: [
    { date: "2027-07-14", weather: { conditions: "Rain", high: 17, low: 9, rain_chance: 80, rainy: true },
      morning: "Arrive", afternoon: "Museum, City Bowl", evening: "Dinner, Waterfront" },
    { date: "2027-07-15", weather: null, morning: "Hike", afternoon: "", evening: "" },
  ],
  notes: ["Pack a rain jacket."],
  unresolved: [],
  flights: { id: "F1", airline: "SkyNorth", depart: "2027-07-14", return: "2027-07-18", stops: 0, fare_pp: 2450, total: 4900 },
  hotel: { id: "H1", name: "Bay Lodge", area: "Waterfront", stars: 4, nightly: 2250, nights: 4, total: 9000 },
  costs: COSTS,
  changes: [{ from: "budget", to: "hotel", reason: "R4,000 over" }],
  limit_reached: false,
};

test("reportSections builds the cost rows from costs, not the summary", () => {
  const s = reportSections(REPORT);
  assert.equal(s.summary, REPORT.summary);
  assert.deepEqual(s.costs, COSTS.lines);
  assert.equal(s.total, 13900);
  assert.equal(s.budget, 30000);
  assert.equal(s.difference, 16100);
  assert.deepEqual(s.changes, ["Budget → Hotel: R4,000 over"]);
  assert.deepEqual(s.unresolved, []);
  assert.equal(s.limitReached, false);
  assert.deepEqual(s.notes, ["Pack a rain jacket."]);
  assert.deepEqual(s.travel, [
    { label: "Flight", detail: "SkyNorth · 2027-07-14 to 2027-07-18 · direct · R2,450 pp return" },
    { label: "Hotel", detail: "Bay Lodge, Waterfront · 4-star · R9,000 for 4 nights" },
  ]);
  assert.deepEqual(s.days, [
    { date: "2027-07-14", weather: "Rain, 9–17 °C", morning: "Arrive", afternoon: "Museum, City Bowl", evening: "Dinner, Waterfront" },
    { date: "2027-07-15", weather: "", morning: "Hike", afternoon: "", evening: "" },
  ]);
});

test("reportSections shows the hotel's billed stay total, weekend uplift included", () => {
  // Store figures for a winter stay with a weekend: the nightly rate leaves out the uplift.
  const hotel = { id: "H2", name: "Harbour Rest", area: "Waterfront", stars: 4, nightly: 3740, nights: 4, total: 16456 };
  assert.equal(reportSections({ ...REPORT, hotel }).travel[1].detail,
    "Harbour Rest, Waterfront · 4-star · R16,456 for 4 nights");
  assert.equal(reportSections({ ...REPORT, hotel: { ...hotel, nights: 1, total: 3740 } }).travel[1].detail,
    "Harbour Rest, Waterfront · 4-star · R3,740 for 1 night");
});

test("reportSections lists what is unresolved when the handoff limit was reached", () => {
  const s = reportSections({ ...REPORT, limit_reached: true, unresolved: ["R2,000 over budget; not resolved"] });
  assert.equal(s.limitReached, true);
  assert.deepEqual(s.unresolved, ["R2,000 over budget; not resolved"]);
});

test("reportSections copes with a report missing costs and travel", () => {
  const s = reportSections({ summary: "Partial", days: [], notes: [], unresolved: [], flights: null, hotel: null,
                             costs: null, changes: [], limit_reached: false });
  assert.deepEqual(s.costs, []);
  assert.equal(s.total, null);
  assert.deepEqual(s.travel, []);
});
