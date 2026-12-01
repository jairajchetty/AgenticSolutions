// "View the ontology": a dialog that draws everything the ontology holds, one
// column per class (Knowledge Graph overview spec). The server sends each
// class's column and each entity's row; this module turns them into positions
// and draws them with Cytoscape. Nothing here names any particular ontology.

// The validated dark categorical palette, in class-column order. Each class
// also gets its own shape, so colour is never the only cue. Past six classes
// the last colour repeats with a new shape.
export const PALETTE = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#9887ef"];
export const SHAPES = ["ellipse", "round-rectangle", "rectangle", "barrel", "diamond", "hexagon",
                       "triangle", "pentagon", "octagon", "star", "vee", "tag"];
const LIMIT = 400;
const MARGIN = 16;         // px around the drawing
const LABEL_ROOM = 190;   // px to the right of the last column, for its names

const colourFor = (column) => PALETTE[Math.min(column, PALETTE.length - 1)];
const shapeFor = (column) => SHAPES[column % SHAPES.length];

// Columns spread across `width`; each column's entities spread evenly down
// `height`, each in the middle of its own band, so a short column still fills it.
export function positions(payload, { width, height }) {
  const at = new Map();
  if (payload.nodes.length === 0) return at;
  const column = new Map(payload.classes.map((c) => [c.id, c.column]));
  const size = new Map(payload.classes.map((c) => [c.id, c.count]));
  const columns = payload.classes.length;
  for (const n of payload.nodes) {
    const band = height / size.get(n.cls);
    at.set(n.id, { x: (column.get(n.cls) / Math.max(1, columns - 1)) * width, y: (n.row + 0.5) * band });
  }
  return at;
}

// The one-line note the dialog shows in place of (or above) the drawing; null
// when there is nothing to say.
export function overviewNote(payload) {
  if (payload.error) {
    return payload.nodes.length > 0
      ? `Showing the last version that loaded. ${payload.error}`
      : `The ontology could not be read: ${payload.error}`;
  }
  if (payload.too_large) {
    return `The ontology has ${payload.entities} entities, too many to draw (the limit is ${LIMIT}).`;
  }
  if (payload.nodes.length === 0) return "The ontology has no entities to draw.";
  return null;
}

// Each opening of the dialog gets a token; a fetch that lands after the dialog
// closed, or after it was opened again, finds its token stale and is dropped.
export class OverviewSession {
  #current = 0;
  #open = false;
  begin() { this.#open = true; return ++this.#current; }
  isCurrent(token) { return this.#open && token === this.#current; }
  end() { this.#open = false; }
}

// A click closes the dialog only when the press and the release were both on
// the backdrop: a pan released past the dialog's edge also "clicks" the dialog.
export const closesOnClick = (downTarget, clickTarget, dialog) => downTarget === dialog && clickTarget === dialog;

// Indices of the links whose two ends share a column: drawn straight, they
// would run through every entity between them.
export function sameColumnEdges(payload) {
  const cls = new Map(payload.nodes.map((n) => [n.id, n.cls]));
  return new Set(payload.edges.flatMap((e, i) => (cls.get(e.source) === cls.get(e.target) ? [i] : [])));
}

// ---------------------------------------------------------------- the dialog

const SVG = "http://www.w3.org/2000/svg";

function swatch(shape, colour) {
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("width", "14");
  svg.setAttribute("height", "14");
  svg.setAttribute("viewBox", "0 0 14 14");
  svg.setAttribute("aria-hidden", "true");
  const points = {
    diamond: "7,0 14,7 7,14 0,7", hexagon: "3.5,1 10.5,1 14,7 10.5,13 3.5,13 0,7",
    triangle: "7,0 14,14 0,14", pentagon: "7,0 14,5.5 11.5,14 2.5,14 0,5.5",
    octagon: "4,0 10,0 14,4 14,10 10,14 4,14 0,10 0,4", star: "7,0 9,5 14,5 10,8.5 11.5,14 7,10.5 2.5,14 4,8.5 0,5 5,5",
    vee: "0,0 7,5 14,0 7,14", tag: "0,1 10,1 14,7 10,13 0,13",
  }[shape];
  let mark;
  if (points) {
    mark = document.createElementNS(SVG, "polygon");
    mark.setAttribute("points", points);
  } else if (shape === "ellipse") {
    mark = document.createElementNS(SVG, "circle");
    mark.setAttribute("cx", "7"); mark.setAttribute("cy", "7"); mark.setAttribute("r", "6.5");
  } else {
    mark = document.createElementNS(SVG, "rect");
    mark.setAttribute("x", "0.5"); mark.setAttribute("y", "1.5");
    mark.setAttribute("width", "13"); mark.setAttribute("height", "11");
    mark.setAttribute("rx", { "round-rectangle": "3", barrel: "5" }[shape] ?? "0");
  }
  mark.setAttribute("fill", colour);
  svg.append(mark);
  return svg;
}

function renderLegend(el, classes) {
  el.replaceChildren(...classes.map((c) => {
    const item = document.createElement("span");
    item.className = "overview-legend-item";
    const count = document.createElement("b");
    count.textContent = String(c.count);
    item.append(swatch(shapeFor(c.column), colourFor(c.column)), ` ${c.label} `, count);
    return item;
  }));
}

// Laid out at zoom 1 to fill the dialog, so names show at their full size;
// scroll to zoom and drag to pan from there.
function draw(container, payload) {
  const width = Math.max(200, container.clientWidth - 2 * MARGIN - LABEL_ROOM);
  const height = Math.max(200, container.clientHeight - 2 * MARGIN);
  const at = positions(payload, { width, height });
  for (const p of at.values()) { p.x += MARGIN; p.y += MARGIN; }
  const same = sameColumnEdges(payload);
  const style = new Map(payload.classes.map((c) => [c.id, { colour: colourFor(c.column), shape: shapeFor(c.column) }]));
  const elements = [
    ...payload.nodes.map((n) => ({ data: { id: n.id, label: n.label, ...style.get(n.cls) }, position: at.get(n.id) })),
    ...payload.edges.map((e, i) => ({ data: { id: `e${i}`, source: e.source, target: e.target, label: e.label },
                                       classes: same.has(i) ? "same-column" : "" })),
  ];
  const cy = cytoscape({
    container, elements, layout: { name: "preset" }, zoom: 1, pan: { x: 0, y: 0 }, minZoom: 0.3, maxZoom: 4,
    style: [
      { selector: "node", style: {
        "background-color": "data(colour)", shape: "data(shape)", width: 9, height: 9,
        label: "data(label)", "font-family": "Public Sans", "font-size": 11, color: "#f3f6f8",
        "text-valign": "center", "text-halign": "right", "text-margin-x": 5 } },
      { selector: "edge", style: {
        width: 1, "line-color": "#9cc7e8", opacity: 0.35, "curve-style": "straight",
        "target-arrow-shape": "triangle", "target-arrow-color": "#9cc7e8", "arrow-scale": 0.6 } },
      { selector: "edge.same-column", style: { "curve-style": "unbundled-bezier", "control-point-distances": [-60],
        "control-point-weights": [0.5] } },
      { selector: ".faded", style: { opacity: 0.08 } },
      { selector: "edge.lit", style: { opacity: 0.95, width: 1.5, label: "data(label)", "font-family": "Public Sans",
        "font-size": 10, color: "#9cc7e8", "text-background-color": "#0f2b46", "text-background-opacity": 1 } },
    ],
  });
  cy.on("mouseover", "node", (evt) => {
    const near = evt.target.closedNeighborhood();
    cy.elements().not(near).addClass("faded");
    near.edges().addClass("lit");
  });
  cy.on("mouseout", "node", () => cy.elements().removeClass("faded lit"));
  return cy;
}

const fontsReady = () => Promise.all([document.fonts.load('400 12px "Public Sans"')]).catch(() => null);

// Wire the button and the dialog once; `getPatternId` names the open pattern.
export function setupOverview({ button, dialog, close, note, graph, legend, getPatternId }) {
  const session = new OverviewSession();
  let cy = null;

  const setNote = (text) => { note.textContent = text ?? ""; note.hidden = !text; };

  async function open() {
    const token = session.begin();
    cy?.destroy(); cy = null;
    legend.replaceChildren();
    setNote("Loading…");
    dialog.showModal();
    let payload;
    try {
      const resp = await fetch(`/api/patterns/${encodeURIComponent(getPatternId())}/overview`);
      if (!resp.ok) throw new Error(`the server answered ${resp.status}`);
      payload = await resp.json();
    } catch (err) {
      if (session.isCurrent(token)) setNote(`The ontology could not be loaded: ${err.message}`);
      return;
    }
    await fontsReady();
    if (!session.isCurrent(token)) return;
    setNote(overviewNote(payload));
    renderLegend(legend, payload.classes);
    if (payload.nodes.length > 0) cy = draw(graph, payload);
  }

  button.addEventListener("click", open);
  close.addEventListener("click", () => dialog.close());
  let pressedOn = null;
  dialog.addEventListener("pointerdown", (evt) => { pressedOn = evt.target; }, true);  // before the graph sees it
  dialog.addEventListener("click", (evt) => { if (closesOnClick(pressedOn, evt.target, dialog)) dialog.close(); });
  dialog.addEventListener("close", () => {
    session.end();
    cy?.destroy(); cy = null;
    button.focus();
  });
}
