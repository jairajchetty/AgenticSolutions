# Agent economy: paid research over x402 — design

Date: 2026-12-08
Status: draft for approval

## Intent

The Studio gains a sixth category, **Agent economy** ("How does the agent pay for what it uses?"). Its first pattern is an agent that **buys the data it needs, per call, from a paid service**. The service is a real x402 seller, paid in test money on a test network.

The audience is solution and enterprise architects. After watching one run, an architect should understand **the sequence of calls between the agent, its tools, its wallet, the paid service, the facilitator and the chain**, and see the **wallet balance change** with each payment. As in the Approval pattern, the agent chooses, but code stops it overspending.

## Goals

- A live run against the real paid service: **Stablecoin Gateways SEC EDGAR company facts**, `GET https://api.stablecoingateways.com/v1/sec/company-facts?ticker=<T>`. It costs $0.003 in test USDC on **Base Sepolia** (`eip155:84532`, USDC contract `0x036CbD53842c5426634e7929541eC2318f3dCF7e`). A live check on 2026-12-08 returned a valid x402 v2 402 quote.
- **The agent decides to pay.** It reads the price first, then chooses to buy (approach B below).
- **The wallet enforces a spending policy in code,** before any signature is made.
- **This pattern's trace is a sequence diagram,** in place of the graph drawing. The facilitator's calls are shown too, marked as reported by the service.
- **A wallet panel** under the diagram shows the balance, the policy, and every change with a link to the transaction on Basescan.
- **An offline mode,** the default as for every pattern. It uses a local stand-in seller and facilitator, so the demo never depends on a third party and costs nothing.

## Non-goals

- Real money, or any mainnet network.
- Selling: the agent earning money. That's a later pattern in this category.
- Discovering services at run time (the Bazaar). The service is fixed in configuration.
- Per-user wallets or user accounts. Every user shares one test wallet, as today's logins share the API keys.
- Other payment protocols (L402, AP2).

## Anti-goals

These would make it a failure even if it works:

- **A payment on a mainnet network.** The quote from the service also offers Base mainnet and XRPL. The wallet must refuse every network except Base Sepolia, and every asset except test USDC.
- **A signature before the policy check.**
- **A diagram that draws calls that didn't happen,** or reported calls drawn as if we saw them.
- **The private key appearing anywhere:** logs, traces, state, the page or errors.

## Constraints

- **Existing stack:** LangGraph, FastAPI, the Studio's runner events and the console. Static ES modules with no build step. Desktop only (1440 px).
- **x402:** the official Python SDK, `x402` (2.30.0, x402 v2 headers `PAYMENT-REQUIRED`, `PAYMENT-SIGNATURE` and `PAYMENT-RESPONSE`). It's added as an optional extra, as the OpenRouter `providers` extra is.
- **The "exact" EVM scheme** uses an EIP-3009 signed authorisation. The facilitator submits it and pays the gas, so the wallet needs only test USDC. The wallet `0x7c80E6009d009c036BF93eF8416723d7C0D80775` holds 20 test USDC.
- **Secrets:** `.env` holds `X402_WALLET_PRIVATE_KEY` and `X402_WALLET_ADDRESS`. The deploy copies both to the server's `.env`.
- **Coverage:** the service only covers US-listed companies, by ticker or CIK.

## Approaches

| Option | Trade-off |
|---|---|
| A. Payment hidden in one tool (`get_company_facts`) | Simplest, but the agent never sees a price or decides to spend; payment looks like plumbing. |
| **B. The agent decides; the wallet enforces** (chosen) | Two tools: `get_price` (the free 402 quote), then `buy_company_facts`. Every purchase passes a wallet with a code-enforced policy. Shows judgement and guarantee together. |
| C. A fixed pipeline (quote → policy → pay → fetch as graph nodes) | Predictable, but nothing agentic: a payment workflow, not an agent in an economy. |

The owner chose **B**.

## Design

### Catalog
- **New category:** id `economy`, name **Agent economy**, description "How does the agent pay for what it uses?". It's placed after Governance.
- **First pattern:**
  - id `crypto-rails`;
  - name **Payment on crypto rails** (named by the owner);
  - description "Pay per call in stablecoins over x402";
  - aliases `[x402, pay-per-call, agent payments, micropayments, stablecoin payments]`;
  - demo `paid_research`;
  - folder `paid_research_agent`;
  - builds_on `[cognitive/react, execution/tool-use, governance/approval]`.

  The id, description and aliases are my call.
- **A use case draft,** for the owner to edit, plus a use case diagram drawn in the existing diagram style.

### The agent (`agents/paid_research_agent/`)
- **Graph:** a chat-mode ReAct loop, `ask → agent ⇄ tools → ask`, shaped like the Knowledge Graph agent, with a cap on tool rounds.
- **Prompt rules:**
  - Find the price before buying.
  - Buy only data the question needs.
  - Say what was paid.
  - Answer from the purchased facts.
  - A "Paid:" line at the end lists each purchase as ticker, price and short transaction hash.
- **Tools:**
  - `get_price(ticker)`: an unpaid request to the service. It returns the price, network, asset and pay-to address, read from the 402 `PAYMENT-REQUIRED` header. Nothing is signed.
  - `buy_company_facts(ticker, max_price_usd)`: asks the Wallet to pay up to `max_price_usd` and makes the paid request. It returns the company facts and the settlement receipt, or a plain refusal from the policy.
- **The offline script** (`web/offline/scripts.py`) covers each sample. It calls `get_price`, then `buy_company_facts`, then answers from the stand-in's facts. Free text falls back to one MSFT purchase.
- **Samples:**
  - "How did Microsoft's revenue and net income move in its latest filing?"
  - "Compare Apple's and Nvidia's latest revenue."

    This one makes two purchases; the second is covered by the chat budget.
  - "What's Tesla's cash position?"

### The Wallet (shared code, e.g. `common/wallet.py` or `economy/wallet.py`)
- **It holds** the signer, built from `X402_WALLET_PRIVATE_KEY`, and the **policy**.
- **Policy, checked in this order** before any signature (the defaults are my call; each is a setting):
  1. The network is `eip155:84532` and the asset is the Base Sepolia USDC contract. Anything else is refused, whatever the quote offers.
  2. The price is at most the agent's `max_price_usd`.
  3. The price is at most **$0.01 per call**.
  4. This conversation's spend plus the price is at most **$0.05**.
  5. Today's spend across all users plus the price is at most **$1.00** (UTC day). This protects the faucet money on the public site.
- **A refusal** is a tool result in plain words, for example "Refused: this chat has spent $0.048 of its $0.05 limit." The model can explain it to the user, and nothing is signed.
- **Signing** uses the SDK's `ExactEvmScheme`, registered **only** for `eip155:84532`. The builder picks the lowest-level SDK call that lets the policy run between reading the 402 and signing.
- **The ledger** records, for each payment: thread, ticker, amount, transaction hash, network and time. It's kept in the agent state, so it travels with the conversation, and in a small SQLite table for the daily total.
- **Balance:**
  - **Live:** read from the chain with an `eth_call` of `balanceOf(address)` on the USDC contract, through a public Base Sepolia RPC (`https://sepolia.base.org`, a setting). No web3 library is needed.
  - **Offline:** a simulated balance that starts at 20.000 and goes down with each simulated payment.

### Live and offline
| | Live (a real model is chosen) | Offline (default) |
|---|---|---|
| Seller | The real SEC service | A local stand-in x402 seller with sample facts for about 6 tickers (MSFT, AAPL, NVDA, TSLA, AMZN, GOOGL), clearly labelled as sample data |
| Facilitator | The service's own; its calls are reported, not seen | A local stand-in that really verifies the signature and simulates settle; its calls are observed |
| Wallet key | From `.env` | From `.env` if set, else a throwaway key made at start |
| Chain | Base Sepolia (real transaction) | None. The transaction hash is labelled "simulated" and has no Basescan link |
| Balance | On-chain | Simulated |

- **Without a key:** if `X402_WALLET_PRIVATE_KEY` isn't set, live runs of this pattern are refused with a plain message. Offline still works.
- **Offline needs no network.** The stand-in seller runs in-process, like the travel and ontology MCP servers. The builder decides between a FastAPI sub-app reached over an in-process transport and calling handler code directly. The buyer code path must be the same in both modes.

### Events and the sequence diagram
- **New runner custom events,** passed through like `lane`, `handoff` and `report`:
  - `seq`: `{from, to, label, kind}`, where `kind` is `call`, `return` or `reported`. Each is emitted when the call happens.
  - `wallet`: `{balance, change, spent_chat, spent_today, policy, tx, network, simulated}`.
- **Lifelines,** fixed for this pattern: **Agent**, **Tools**, **Wallet**, **SEC service**, **Facilitator**, **Base Sepolia**.
- **Drawn calls:**
  - The model's tool calls (Agent → Tools).
  - The unpaid request and the 402 quote.
  - The policy check, drawn as a note on the Wallet lifeline: ✓ or ✗ with the figures.
  - The signature.
  - The paid request.
  - `PAYMENT-RESPONSE` and the data.
  - The recorded spend.
- **The facilitator's calls** (verify, settle, `transferWithAuthorization`, the transaction) are drawn **dashed, as "reported by the service"**. They're inferred from the protocol and confirmed by the settlement response's transaction hash. In offline mode the stand-in makes them, so they're drawn solid.
- **The diagram builds up live** as events arrive. Each step is numbered, and a new question adds to the same diagram under a divider. Hovering an arrow shows the full detail: headers decoded and amounts in USDC. The private key and the raw signature are never shown.
- **The registry gains `trace_view: "graph" | "sequence"`;** this pattern uses `sequence`. Other patterns are unchanged.
- **The timeline and state view stay** below the diagram, as on every pattern.

### Wallet panel (layout A)
- **Placement:** in the trace column, under the diagram.
- **Contents:**
  - the address (shortened, with a Basescan link);
  - the balance in USDC;
  - the policy and how much of it this chat and today have used;
  - one line per payment: amount, ticker, and the transaction hash linked to `https://sepolia.basescan.org/tx/<hash>` (live only).
- **Page load:** a new `GET /api/patterns/paid_research/wallet` shows the balance before any run. It returns the address, balance, network, policy and today's spend; never the key.

### Failure handling
- **Service unreachable, or no 402 on `get_price`:** a plain tool error. Nothing is paid, and the agent says the service is unavailable.
- **The paid request fails before settlement** (no `PAYMENT-RESPONSE`): nothing is recorded as spent. The balance is re-read to confirm.
- **Settled, but the data is bad:** the spend is recorded with its hash. The agent reports that it paid but got no usable data.
- **An unknown ticker:** whether the service charges for it is unknown. `get_price` comes first, and any spend is recorded truthfully from the response.

### Guide and docs
- **`explanation.md`,** in the generic Guide style: what the pattern is; when to use it; the roles (agent, tool, wallet and policy, seller, facilitator, chain); the flow; a mapping to this implementation; trade-offs; and related patterns (Approval, Tool use).
- **The README** gains how to create the test wallet and fund it from the Circle faucet: the steps used on 2026-12-08.

## Testing

- **Wallet policy:** each rule refuses with its plain message, and nothing is signed. A mainnet-only quote is refused. A quote offering several networks picks Base Sepolia.
- **Key safety:** the key never appears in events, state, logs, errors or the wallet endpoint.
- **Offline end to end:** a sample question produces the expected `seq` events in order, solid facilitator calls, a simulated balance change and an answer.
- **Live adapter:** the 402 header parsing and the `PAYMENT-RESPONSE` decoding, tested against a recorded real response. There are no network calls in tests.
- **The sequence diagram's JS:** events turn into rows, `reported` calls are dashed, and a new question adds a divider.
- **The catalog** with the new category.
- **One manual live run** against the real service, checked on Basescan.

## Building against the real service

The paid response's shape isn't documented. The builder may make a few real paid calls (at $0.003 test USDC each) to record a response for the adapter tests and the stand-in's sample data. Recordings keep the facts and the decoded settlement response. Any key material is stripped.

## Left to the builder

- The x402 SDK call level that puts the policy between reading the quote and signing.
- How the stand-in seller runs in-process.
- The SVG and CSS details of the diagram and the panel, within the page's colours and fonts.
- Error wording, the tool-round cap, and the SQLite table for daily spend.
