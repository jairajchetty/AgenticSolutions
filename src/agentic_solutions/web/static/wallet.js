// The wallet panel (Agent economy): balance, policy use and one line per
// payment, under the sequence diagram. Text is set with textContent only.

import { walletMode } from "./models.js";

const EXPLORER = "https://sepolia.basescan.org";

const usd = (n) => Math.abs(Number(n) || 0).toFixed(3);
const shortHash = (h) => (h && h.length > 12 ? `${h.slice(0, 6)}…${h.slice(-2)}` : h ?? "");
const shortAddress = (a) => (a && a.length > 12 ? `${a.slice(0, 6)}…${a.slice(-4)}` : a ?? "");

// Payments -> display lines. A simulated payment has no transaction to link.
export function walletLines(payments) {
  return payments.map((p) => {
    const head = `−${usd(p.amount_usd)} · ${p.ticker}`;
    return p.simulated || !p.tx
      ? { text: `${head} · simulated`, href: null }
      : { text: `${head} · tx ${shortHash(p.tx)}`, href: `${EXPLORER}/tx/${p.tx}` };
  });
}

// Latest-wins guard for async fetches: `next()` starts a request and returns a
// function that says whether it is still the newest one.
export function latestOnly() {
  let current = 0;
  return () => {
    const mine = ++current;
    return () => mine === current;
  };
}

// Keeps the panel in step with the chat on screen. `fetchWallet(mode)` is the real API call;
// `isCurrent()` says whether the page is still the one that asked. A slower earlier answer
// never overwrites a newer one. A model change alone does nothing here: the chat keeps its mode.
export function createWalletSync(panel, fetchWallet, isCurrent = () => true) {
  const next = latestOnly();
  let shownMode = null;

  async function refresh(model, { force = false } = {}) {
    const mode = walletMode(model);
    if (!force && mode === shownMode) return;  // already showing (or fetching) this mode
    shownMode = mode;
    const latest = next();
    const fresh = () => isCurrent() && latest();
    try {
      const info = await fetchWallet(mode);
      if (fresh()) panel.show(info);
    } catch {
      if (fresh()) panel.showMessage(mode === "live" ? "The live wallet isn't set up." : "The wallet isn't available.");
    }
  }

  return {
    refresh,
    // New chat: drop the payments and ask the server again, whatever the mode was.
    newChat(model) {
      panel.load([]);
      return refresh(model, { force: true });
    },
  };
}

export function createWalletPanel(container) {
  let info = null;
  let payments = [];
  let balance = null;
  let message = null;

  function add(parent, tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    parent.append(node);
    return node;
  }

  function render() {
    container.replaceChildren();
    container.hidden = !info && !message && !payments.length;
    if (message) add(container, "p", "wallet-message", message);
    if (info) renderInfo();
    renderPayments();
  }

  function renderInfo() {
    const head = add(container, "div", "wallet-head");
    add(head, "span", "wallet-title", info.simulated ? "Simulated wallet (offline)" : "Wallet");
    if (info.address) {
      if (info.simulated) {
        add(head, "span", "wallet-addr", shortAddress(info.address));
      } else {
        const a = add(head, "a", "wallet-addr", shortAddress(info.address));
        a.href = `${EXPLORER}/address/${info.address}`;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
      }
    }
    add(head, "span", "wallet-net", info.network ?? "Base Sepolia");
    add(container, "p", "wallet-balance", balance == null ? "Balance unavailable" : `${Number(balance).toFixed(3)} USDC`);
    if (info.simulated) add(container, "p", "wallet-policy", "The balance is simulated and resets when the server restarts.");

    const policy = info.policy;
    if (policy) {
      const chat = payments.reduce((s, p) => s + Math.abs(p.amount_usd || 0), 0);
      add(container, "p", "wallet-policy",
        `Policy: $${usd(policy.per_call)} per call · $${usd(policy.per_chat)} per chat · ` +
        `$${usd(policy.per_day)} per day. Used: $${usd(chat)} this chat, $${usd(info.spent_today_usdc)} today.`);
    }
  }

  function renderPayments() {
    if (payments.length) {
      const list = add(container, "ul", "wallet-lines");
      for (const line of walletLines(payments)) {
        const li = add(list, "li");
        if (line.href) {
          const a = add(li, "a", null, line.text);
          a.href = line.href;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
        } else {
          li.textContent = line.text;
        }
      }
    }
  }

  return {
    show(next) {
      info = next;
      message = null;
      balance = next?.balance_usdc ?? null;
      render();
    },
    showMessage(text) {
      info = null;
      message = text;
      render();
    },
    onEvent(evt) {
      if (evt.type !== "wallet") return;
      balance = evt.balance_usdc ?? balance;
      if (info) info = { ...info, spent_today_usdc: evt.spent_today_usdc ?? info.spent_today_usdc, policy: evt.policy ?? info.policy };
      payments = [...payments, { ticker: evt.ticker, amount_usd: evt.change_usdc, tx: evt.tx, simulated: evt.simulated }];
      render();
    },
    load(saved) {
      payments = [...(saved ?? [])];
      render();
    },
    destroy() {
      info = null; message = null; payments = [];
      container.replaceChildren();
      container.hidden = true;
    },
  };
}
