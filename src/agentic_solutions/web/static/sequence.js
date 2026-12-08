// The trace of a sequence pattern (Agent economy): a UML-style sequence
// diagram that grows as `seq` events arrive. It stands in for the graph, so it
// returns the same interface; the node calls are no-ops.
//
// Every piece of text is set with textContent on SVG elements, never as markup.

const SVG = "http://www.w3.org/2000/svg";
// About the width the column has on a desktop screen, so the text is shown near its set size.
const WIDTH = 900;
const MARGIN = 66;
const HEAD_H = 44;
const ROW_H = 40;
const LINE_H = 17;
const DIVIDER_H = 34;
const REPORTED_NOTE = "reported by the service";
const SUBTITLES = {
  agent: "the model", tools: "get_price · buy", wallet: "policy + key",
  seller: "x402 seller", facilitator: "verify · settle", chain: "USDC contract",
};

// Events -> rows. Steps are numbered within a turn; a new turn adds a divider.
// An event with no turn belongs to the turn of the one before it.
export function sequenceRows(events) {
  const rows = [];
  let turn = null;
  let n = 0;
  for (const e of events) {
    const t = e.turn ?? turn ?? 1;
    if (t !== turn) {
      if (turn !== null) rows.push({ divider: true, turn: t });
      turn = t;
      n = 0;
    }
    n += 1;
    rows.push({ n, from: e.from, to: e.to, label: e.label, kind: e.kind, detail: e.detail ?? null });
  }
  return rows;
}

function wrap(text, width) {
  const lines = [];
  let line = "";
  for (const word of String(text).split(/\s+/)) {
    if (line && line.length + word.length + 1 > width) {
      lines.push(line);
      line = word;
    } else {
      line = line ? `${line} ${word}` : word;
    }
  }
  if (line) lines.push(line);
  return lines.length ? lines : [""];
}

// Text that fits a span: cut with an ellipsis (the full text stays in the row's hover title).
export function fit(text, span, charWidth) {
  const max = Math.max(4, Math.floor(span / charWidth));
  const t = String(text);
  return t.length <= max ? t : `${t.slice(0, max - 1)}…`;
}

function el(name, attrs = {}, text) {
  const node = document.createElementNS(SVG, name);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (text !== undefined) node.textContent = text;
  return node;
}

export function createSequence(container, lifelines) {
  const xs = {};
  const step = lifelines.length > 1 ? (WIDTH - 2 * MARGIN) / (lifelines.length - 1) : 0;
  lifelines.forEach(([id], i) => { xs[id] = MARGIN + i * step; });

  let events = [];
  let runs = 0;  // runs started, for rows streamed without a turn

  function render() {
    const rows = sequenceRows(events);
    const body = el("g");
    let y = HEAD_H + 28;
    let inReported = false;
    for (const row of rows) {
      if (row.divider) {
        inReported = false;
        body.append(el("line", { class: "seq-divider", x1: 8, y1: y, x2: WIDTH - 8, y2: y }));
        body.append(el("text", { class: "seq-note-text", x: 12, y: y - 5 }, `Question ${row.turn}`));
        y += DIVIDER_H;
        continue;
      }
      const g = el("g", { class: `seq-row seq-${row.kind}` });
      g.append(el("title", {}, row.detail || row.label));
      const x1 = xs[row.from] ?? MARGIN;
      const x2 = xs[row.to] ?? MARGIN;
      if (row.kind === "reported" && !inReported) {
        g.append(el("text", { class: "seq-italic", x: (x1 + x2) / 2, y: y - 8, "text-anchor": "middle" }, REPORTED_NOTE));
        y += 14;
      }
      inReported = row.kind === "reported";
      if (row.kind === "note" || x1 === x2) {
        const lines = wrap(row.label, 34);
        const w = Math.min(330, Math.max(...lines.map((l) => l.length)) * 7.6 + 16);
        const h = lines.length * 18 + 8;
        const bx = Math.min(Math.max(x1 - 8, 4), WIDTH - w - 4);
        g.append(el("rect", { class: "seq-note", x: bx, y: y - 12, width: w, height: h, rx: 4 }));
        lines.forEach((l, i) => g.append(el("text", { class: "seq-note-text", x: bx + 8, y: y + 2 + i * 18 }, l)));
        g.append(el("circle", { class: "seq-step", cx: bx - 12, cy: y - 2, r: 10 }));
        g.append(el("text", { class: "seq-n", x: bx - 12, y: y + 2, "text-anchor": "middle" }, row.n));
        y += h + 12;
      } else {
        const dir = x2 > x1 ? 1 : -1;
        g.append(el("circle", { class: "seq-step", cx: Math.min(x1, x2) + 16, cy: y - 14, r: 10 }));
        g.append(el("text", { class: "seq-n", x: Math.min(x1, x2) + 16, y: y - 9, "text-anchor": "middle" }, row.n));
        g.append(el("line", {
          class: `seq-line seq-line-${row.kind}`,
          x1, y1: y, x2: x2 - dir * 4, y2: y,
          "marker-end": row.kind === "return" ? "url(#seq-ar)" : "url(#seq-ah)",
        }));
        const small = row.kind === "return";
        // The step number sits at the arrow's left end: the label starts to its right and stays clear of the next column.
        // A long label takes a second line (the full text stays in the hover title).
        const room = Math.abs(x2 - x1) - 40;
        const charWidth = small ? 7.4 : 7.6;
        const all = wrap(row.label, Math.max(4, Math.floor(room / charWidth)));
        const lines = all.slice(0, 2);
        if (all.length > 2) lines[1] += "…";
        lines.forEach((l, i) => {
          g.append(el("text", {
            class: small ? "seq-ret-text" : "seq-label",
            x: Math.min(x1, x2) + 32, y: y - 6 - (lines.length - 1 - i) * LINE_H,
          }, fit(l, room, charWidth)));
        });
        y += (lines.length - 1) * LINE_H;
        y += ROW_H;
      }
      body.append(g);
    }
    const height = Math.max(y + 12, 260);

    const top = HEAD_H + 20;  // the headers live in their own sticky strip, so they stay in view
    const make = (viewBox, cls) => {
      const svg = el("svg", { viewBox, class: cls, role: "img", "aria-label": "Sequence diagram of the calls in this run" });
      svg.setAttribute("preserveAspectRatio", "xMidYMin meet");
      return svg;
    };
    const svg = make(`0 ${top} ${WIDTH} ${height - top}`, "seq-svg");
    const defs = el("defs");
    for (const [id, cls] of [["seq-ah", "seq-head-solid"], ["seq-ar", "seq-head-soft"]]) {
      const m = el("marker", { id, viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto-start-reverse" });
      m.append(el("path", { class: cls, d: "M0,0 L10,5 L0,10 z" }));
      defs.append(m);
    }
    svg.append(defs);
    const strip = make(`0 0 ${WIDTH} ${top}`, "seq-svg seq-strip");
    strip.setAttribute("aria-hidden", "true");
    for (const [id, label] of lifelines) {
      const x = xs[id];
      svg.append(el("line", { class: "seq-lifeline", x1: x, y1: top, x2: x, y2: height }));
      strip.append(el("line", { class: "seq-lifeline", x1: x, y1: HEAD_H + 10, x2: x, y2: top }));
      strip.append(el("rect", { class: `seq-head seq-head-${id}`, x: x - 58, y: 10, width: 116, height: HEAD_H, rx: 5 }));
      strip.append(el("text", { class: "seq-head-name", x, y: 30, "text-anchor": "middle" }, label));
      if (SUBTITLES[id]) strip.append(el("text", { class: "seq-head-sub", x, y: 46, "text-anchor": "middle" }, SUBTITLES[id]));
    }
    svg.append(body);
    container.replaceChildren(strip, svg);
    container.scrollTop = container.scrollHeight;
  }

  container.classList.add("is-sequence");
  render();

  return {
    reset() { events = []; runs = 0; render(); },
    setNodeState() {},
    flashEdge() {},
    highlight() {},
    destroy() { container.replaceChildren(); container.classList.remove("is-sequence"); },
    onEvent(evt) {
      if (evt.type === "run_started") { runs += 1; return; }
      if (evt.type !== "seq") return;
      events.push({ ...evt, turn: evt.turn ?? (runs || 1) });
      render();
    },
    load(records) {
      events = [...(records ?? [])];
      runs = events.reduce((m, e) => Math.max(m, e.turn ?? 0), 0);
      render();
    },
  };
}
