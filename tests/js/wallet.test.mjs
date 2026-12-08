// Unit tests for the wallet panel's pure line builder.
import { test } from "node:test";
import assert from "node:assert/strict";
import { walletLines } from "../../src/agentic_solutions/web/static/wallet.js";

const TX = "0x5b2e1111111111111111111111111111111111111111111111111111111111c7";

test("live payment links to basescan", () => {
  const [line] = walletLines([{ ticker: "MSFT", amount_usd: 0.003, tx: TX, simulated: false }]);
  assert.equal(line.text, "−0.003 · MSFT · tx 0x5b2e…c7");
  assert.equal(line.href, `https://sepolia.basescan.org/tx/${TX}`);
});

test("simulated payment has no link", () => {
  const [line] = walletLines([{ ticker: "MSFT", amount_usd: 0.003, tx: TX, simulated: true }]);
  assert.equal(line.text, "−0.003 · MSFT · simulated");
  assert.equal(line.href, null);
});

test("amounts show three decimals", () => {
  const lines = walletLines([{ ticker: "A", amount_usd: 0.01, tx: TX, simulated: true },
                             { ticker: "B", amount_usd: -0.0025, tx: TX, simulated: true }]);
  assert.match(lines[0].text, /^−0\.010 /);
  assert.match(lines[1].text, /^−0\.003 /);
});

import { createWalletPanel, latestOnly } from "../../src/agentic_solutions/web/static/wallet.js";

class Stub {
  constructor(tag) { this.tag = tag; this.kids = []; this.textContent = ""; this.hidden = true; }
  append(...k) { this.kids.push(...k); }
  replaceChildren(...k) { this.kids = k; }
  text() { return this.textContent + this.kids.map((k) => k.text()).join("|"); }
}
globalThis.document = { createElement: (t) => new Stub(t) };

const EVT = { type: "wallet", ticker: "MSFT", change_usdc: -0.003, tx: TX, simulated: true, balance_usdc: 19.997 };

test("only the newest request counts as current", () => {
  const next = latestOnly();
  const first = next();
  const second = next();
  assert.equal(first(), false);
  assert.equal(second(), true);
});

test("a payment before the wallet info arrives is kept and shown", () => {
  const el = new Stub("div");
  const panel = createWalletPanel(el);
  panel.onEvent(EVT);
  assert.equal(el.hidden, false);
  assert.match(el.text(), /−0\.003 · MSFT · simulated/);
  panel.show({ address: "0x7c80E6009d009c036BF93eF8416723d7C0D80775", simulated: true, balance_usdc: 20,
               policy: { per_call: 0.01, per_chat: 0.05, per_day: 1 }, spent_today_usdc: 0 });
  assert.match(el.text(), /−0\.003 · MSFT/);
  assert.match(el.text(), /Balance|USDC/);
});

test("a payment after a failed fetch still shows beside the message", () => {
  const el = new Stub("div");
  const panel = createWalletPanel(el);
  panel.showMessage("The live wallet isn't set up.");
  panel.onEvent(EVT);
  assert.match(el.text(), /isn't set up/);
  assert.match(el.text(), /MSFT/);
});

const INFO = { address: "0x7c80E6009d009c036BF93eF8416723d7C0D80775", network: "Base Sepolia", balance_usdc: 19.991,
               policy: { per_call: 0.01, per_chat: 0.05, per_day: 1 }, spent_today_usdc: 0 };

test("a simulated wallet says so, with no explorer link", () => {
  const el = new Stub("div");
  const panel = createWalletPanel(el);
  panel.show({ ...INFO, simulated: true });
  const links = [];
  (function walk(n) { if (n.tag === "a") links.push(n); n.kids.forEach(walk); })(el);
  assert.match(el.text(), /Simulated wallet \(offline\)\|0x7c80…0775\|Base Sepolia/);
  assert.match(el.text(), /balance is simulated and resets when the server restarts/);
  assert.equal(links.length, 0);
});

test("a live wallet header is unchanged", () => {
  const el = new Stub("div");
  const panel = createWalletPanel(el);
  panel.show({ ...INFO, simulated: false });
  assert.match(el.text(), /Wallet\|0x7c80…0775\|Base Sepolia/);
  assert.doesNotMatch(el.text(), /imulated/);
});

import { createWalletSync } from "../../src/agentic_solutions/web/static/wallet.js";

const OFF = { id: "offline", label: "Offline (scripted)" };
const LIVE = { id: "claude-haiku", label: "Claude Haiku 5.5" };

function rig() {
  const el = new Stub("div");
  const panel = createWalletPanel(el);
  const calls = [];
  const sync = createWalletSync(panel, async (mode) => {
    calls.push(mode);
    return { ...INFO, simulated: mode === "offline", balance_usdc: calls.length };
  });
  return { el, panel, calls, sync };
}

test("New chat clears the payments", async () => {
  const { el, panel, sync } = rig();
  await sync.refresh(OFF);
  panel.onEvent(EVT);
  assert.match(el.text(), /MSFT/);
  await sync.newChat(OFF);
  assert.doesNotMatch(el.text(), /MSFT/);
  assert.match(el.text(), /Used: \$0\.000 this chat/);
});

test("New chat fetches the wallet again even when the mode is unchanged", async () => {
  const { calls, sync } = rig();
  await sync.refresh(OFF);
  await sync.refresh(OFF);   // same mode: no new fetch
  assert.deepEqual(calls, ["offline"]);
  await sync.newChat(OFF);
  await sync.newChat(OFF);
  assert.deepEqual(calls, ["offline", "offline", "offline"]);
  await sync.newChat(LIVE);
  assert.equal(calls.at(-1), "live");
});

test("a model change without New chat fetches nothing and leaves the panel alone", async () => {
  const { el, panel, calls, sync } = rig();
  await sync.refresh(OFF);
  panel.onEvent(EVT);
  const before = el.text();
  // The menu changing is not an event the sync sees; the chat's own refreshes keep the chat's mode.
  await sync.refresh(OFF);
  assert.deepEqual(calls, ["offline"]);
  assert.equal(el.text(), before);
});

test("a slower earlier answer cannot overwrite a newer one", async () => {
  const el = new Stub("div");
  const panel = createWalletPanel(el);
  const waits = [];
  const sync = createWalletSync(panel, (mode) => new Promise((res) => waits.push(() => res({ ...INFO, simulated: mode === "offline", balance_usdc: mode === "live" ? 5 : 7 }))));
  const first = sync.refresh(OFF);
  const second = sync.newChat(LIVE);
  waits[1]();
  await second;
  waits[0]();
  await first;
  assert.match(el.text(), /5\.000 USDC/);
});
