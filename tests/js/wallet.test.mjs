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
