# Agent Economy: Payment on Crypto Rails Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the Agent economy category and its first pattern, **Payment on crypto rails**. In it, a chat agent reads a price, decides to buy SEC company facts over x402, and pays from a policy-guarded test wallet on Base Sepolia. The trace is a sequence diagram, with a wallet panel under it.

**Architecture:** A new package, `agentic_solutions/economy/`, holds four layers:
- the x402 protocol adapter;
- the Wallet (policy, signing, ledger, balance);
- an in-process stand-in seller and facilitator;
- a Buyer that runs `get_price` and `buy` over httpx and emits `seq` and `wallet` events.

A ReAct-style chat graph (`agents/paid_research_agent`) calls the Buyer from its tools node. The runner passes the new custom events through. The frontend draws them with a new `sequence.js` (in place of `graph.js` for this pattern) and a `wallet.js` panel.

**Tech Stack:**
- Python 3.12+ with LangGraph, FastAPI and httpx;
- `x402[httpx,evm]` 2.30.x and `eth-account` (a new optional extra, `economy`);
- ES modules and `node:test`;
- the Base Sepolia public RPC.

**Spec:** `docs/superpowers/specs/2026-12-08-agent-economy-paid-research-design.md`

## Global Constraints

**Pay only on the test network**
- Pay only on `eip155:84532`, in USDC `0x036CbD53842c5426634e7929541eC2318f3dCF7e` (6 decimals). Refuse every other network and asset, whatever the quote offers.
- The policy runs **before** any signature. A refusal signs nothing.

**Policy defaults** (each one is a setting)
- `X402_MAX_PER_CALL_USD=0.01`
- `X402_MAX_PER_CHAT_USD=0.05`
- `X402_MAX_PER_DAY_USD=1.00` (per UTC day, all users)

**Key safety**
- `X402_WALLET_PRIVATE_KEY` never appears in events, state, logs, errors, API responses or tool results.
- The raw signature is never shown either.

**Settings**
- `X402_WALLET_ADDRESS`
- `X402_RPC_URL=https://sepolia.base.org`
- `X402_SEC_URL=https://api.stablecoingateways.com/v1/sec/company-facts`
- `X402_LEDGER_DB=./data/x402.sqlite`

**Live and offline**
- Offline (the default) needs no network. A missing key only disables live runs of this pattern.
- One buyer code path serves both modes. Only the seller URL and transport differ.

**Lifeline ids, in order:** `agent`, `tools`, `wallet`, `seller`, `facilitator`, `chain`.

**Lifeline labels:** Agent, Tools, Wallet, SEC service, Facilitator, Base Sepolia.

**Refusal copy** (`$` amounts formatted `f"${x:.3f}"`):
- network: `Refused: the wallet pays only in test USDC on Base Sepolia, and this service asked for {networks}.`
- agent limit: `Refused: the price {price} is above your limit of {max}.`
- per call: `Refused: {price} is above the wallet's limit of {limit} per call.`
- per chat: `Refused: this chat has spent {spent} of its {limit} limit.`
- per day: `Refused: the wallet has spent {spent} of its {limit} limit today.`

**Platform and style**
- Desktop only (1440 px). Public Sans and the page's existing colours.
- Guide and copy style: plain, concise and professional, for architects.

## Review Focus

1. **A quote that lists Base mainnet first and Base Sepolia later** (the real service does this). The wallet must pick Base Sepolia, never the first entry: Task 2, `test_select_skips_mainnet_first_entry`.
2. **Two purchases in one chat that together cross $0.05.** The second is refused with the per-chat copy, and its signer is never called: Task 2, `test_chat_limit_counts_earlier_payments`.
3. **The paid request fails after signing** (HTTP 500 with no `PAYMENT-RESPONSE`). Nothing is recorded, and the result says no payment was taken: Task 4, `test_failed_paid_request_records_nothing`.
4. **A reload in the middle of a conversation.** The sequence diagram and the wallet lines are rebuilt from `state.sequence` and `state.payments`: Task 6 JS test `restore rebuilds rows and payments`.
5. **An unknown ticker** ("ZZZZ"). The stand-in returns 404 before any payment, and the agent says the ticker wasn't found: Task 3, `test_unknown_ticker_is_404_without_payment`.

---

### Task 1: x402 protocol adapter and recorded fixtures

**Files:**
- Modify: `pyproject.toml`: the optional extra `economy = ["x402[httpx,evm]>=2.30,<3", "eth-account>=0.13"]`.
- Create: `src/agentic_solutions/economy/__init__.py`, `src/agentic_solutions/economy/x402.py`
- Create: `tests/fixtures/x402/sec_402_payment_required.txt` (the real header value)
- Test: `tests/test_x402_adapter.py`

**Interfaces:**
- Produces, in `economy/x402.py`:
  - `BASE_SEPOLIA = "eip155:84532"`, `USDC_BASE_SEPOLIA = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"`, `USDC_DECIMALS = 6`.
  - `class X402Error(Exception)`.
  - `@dataclass(frozen=True) Requirement(scheme: str, network: str, asset: str, amount: int, pay_to: str, max_timeout_s: int, extra: dict, raw: dict)`, with the property `amount_usd -> float`.
  - `@dataclass(frozen=True) Quote(x402_version: int, resource: str, requirements: tuple[Requirement, ...], raw: dict)`.
  - `@dataclass(frozen=True) Settlement(success: bool, tx: str | None, network: str | None, payer: str | None, raw: dict)`.
  - `parse_payment_required(header: str) -> Quote`: a base64 JSON header. It raises `X402Error` on bad input.
  - `select_requirement(quote: Quote) -> Requirement | None`: the first entry whose scheme is `exact`, network is `BASE_SEPOLIA` and asset (compared case-insensitively) is `USDC_BASE_SEPOLIA`.
  - `encode_payment_signature(payload: dict) -> str` and `decode_payment_response(header: str) -> Settlement`.

- [ ] **Step 1: Install the extra and record the real quote.**
  - Run `.venv/bin/pip install -e ".[providers,economy]"`.
  - Record the 402 header (unpaid, so free): `curl -s -D - -o /dev/null "https://api.stablecoingateways.com/v1/sec/company-facts?ticker=MSFT" | grep -i '^payment-required:' | cut -d' ' -f2 | tr -d '\r' > tests/fixtures/x402/sec_402_payment_required.txt`
  - Read the installed SDK (`python -c "import x402, inspect; …"`). Ledger, as a ruling, the exact SDK names for:
    - header encode and decode helpers;
    - `ExactEvmScheme` payload creation from a requirement and an `eth_account` signer.

  Use the SDK's helpers where they exist; otherwise base64 JSON per x402 v2.
- [ ] **Step 2: Write the failing tests.**
  - `test_parse_real_quote`: the fixture parses to `x402_version == 2`, and its requirements include one with `network == BASE_SEPOLIA`, `amount == 3000` and `amount_usd == 0.003`.
  - `test_select_skips_mainnet_first_entry`: the fixture's first requirement is `eip155:8453`, yet `select_requirement` returns the `eip155:84532` one.
  - `test_select_none_when_only_mainnet`: on a quote with only `eip155:8453` and `xrpl:0` entries it returns `None`.
  - `test_bad_header_raises`: `"not-base64"` and base64 of `"[]"` raise `X402Error`.
  - `test_payment_response_round_trip`: base64 JSON of `{"success": true, "transaction": "0xabc", "network": "eip155:84532", "payer": "0x7c…"}` decodes to `Settlement(True, "0xabc", "eip155:84532", "0x7c…", …)`.
- [ ] **Step 3: Run the tests.** `pytest tests/test_x402_adapter.py -q`. Expected: FAIL (`ModuleNotFoundError: agentic_solutions.economy`).
- [ ] **Step 4: Implement `economy/x402.py`.**
- [ ] **Step 5: Run the tests.** `pytest tests/test_x402_adapter.py -q`. Expected: PASS.
- [ ] **Step 6: Commit.** "Economy: x402 adapter and the recorded SEC quote".

### Task 2: Wallet, policy, ledger and balance

**Files:**
- Create: `src/agentic_solutions/economy/wallet.py`
- Test: `tests/test_economy_wallet.py`

**Interfaces:**
- Consumes: Task 1's `Requirement`, `Quote`, `select_requirement`, `BASE_SEPOLIA`, `USDC_BASE_SEPOLIA`.
- Produces:
  - `@dataclass(frozen=True) Policy(per_call_usd: float = 0.01, per_chat_usd: float = 0.05, per_day_usd: float = 1.00)`.
  - `class Ledger(path: str)`:
    - `record(thread_id: str, ticker: str, amount: int, tx: str | None, network: str, simulated: bool) -> None`;
    - `spent_today_usd(simulated: bool) -> float`.

    It uses SQLite table `payments(ts REAL, day TEXT, thread_id, ticker, amount INTEGER, tx, network, simulated INTEGER)`, with `day` as the UTC date. Simulated and live spends are counted separately.
  - `class ChainBalance(rpc_url: str, address: str)`: `async read() -> float`. It uses JSON-RPC `eth_call` of `balanceOf` (selector `0x70a08231`) on `USDC_BASE_SEPOLIA`, returning USDC.
  - `class SimulatedBalance(start: float = 20.0)`: `async read() -> float` and `spend(amount_usd: float) -> None`.
  - `class Wallet(key: str | None, address: str, policy: Policy, ledger: Ledger, balance: ChainBalance | SimulatedBalance, simulated: bool)`:
    - `check(quote: Quote, max_price_usd: float, spent_chat_usd: float) -> tuple[Requirement | None, str | None]`: the chosen requirement, or the refusal copy. The checks run in the spec's order: network, agent limit, per call, per chat, per day.
    - `sign(quote: Quote, req: Requirement) -> dict`: the x402 payment payload, made with the SDK `ExactEvmScheme` for `BASE_SEPOLIA` only.
    - `__repr__` never shows the key.
  - `Wallet.from_key(key, …)`: derives the address. Offline with no key, it uses `eth_account.Account.create()`.

- [ ] **Step 1: Write the failing tests.** Build quotes from the Task 1 fixture, with amounts changed where needed.
  - `test_network_refusal_lists_networks`: on a mainnet-only quote, `check` returns `(None, "Refused: the wallet pays only in test USDC on Base Sepolia, and this service asked for eip155:8453, xrpl:0.")`.
  - `test_agent_limit`: `max_price_usd=0.002` against `0.003` gives `"Refused: the price $0.003 is above your limit of $0.002."`.
  - `test_per_call_limit`: an amount of `20000` with `max_price_usd=1` gives `"Refused: $0.020 is above the wallet's limit of $0.010 per call."`.
  - `test_chat_limit_counts_earlier_payments`: `spent_chat_usd=0.048` and price `0.003` give `"Refused: this chat has spent $0.048 of its $0.050 limit."`. A spy signer is not called.
  - `test_day_limit`: after the ledger records 333 × 3000 for today, `check` gives the per-day copy with `$0.999` of `$1.000`.
  - `test_sign_produces_payload_for_base_sepolia`: `sign` returns a dict whose `accepted` or `payload` names `eip155:84532`. Its authorisation `from` is the wallet address and its `to` is `pay_to`.
  - `test_key_never_in_repr_or_payload`: the key hex is absent from `repr(wallet)` and `json.dumps(payload)`.
  - `test_chain_balance_parses_rpc`: an httpx `MockTransport` answering `{"result": "0x" + format(20_000_000, "064x")}` reads `20.0`.
- [ ] **Step 2: Run the tests.** `pytest tests/test_economy_wallet.py -q`. Expected: FAIL (`ImportError`).
- [ ] **Step 3: Implement `economy/wallet.py`.**
- [ ] **Step 4: Run the tests.** `pytest tests/test_economy_wallet.py -q`. Expected: PASS.
- [ ] **Step 5: Commit.** "Economy: wallet, spending policy, ledger and balance".

### Task 3: Stand-in seller and facilitator (offline)

**Files:**
- Create: `src/agentic_solutions/economy/standin.py`, `src/agentic_solutions/economy/sample_facts.json`
- Test: `tests/test_economy_standin.py`

**Interfaces:**
- Consumes: Task 1's types, `encode_payment_signature` and `decode_payment_response`; Task 2's `SimulatedBalance`.
- Produces:
  - `build_standin(facts: dict[str, dict], pay_to: str, balance: SimulatedBalance, price_atomic: int = 3000) -> FastAPI`.

    It serves `GET /v1/sec/company-facts?ticker=`:
    - An unknown ticker gets 404 `{"error": "unknown ticker"}`, without a 402.
    - No `PAYMENT-SIGNATURE` gets 402, with a `PAYMENT-REQUIRED` header offering **only** `exact` on `BASE_SEPOLIA` / `USDC_BASE_SEPOLIA`. Its `extra` is `{"name": "USDC", "version": "2"}`.
    - A valid signature gets 200: the facts JSON with `"sample": true`, plus a `PAYMENT-RESPONSE` header (success, `tx`, network, payer).

      The `tx` is `"0x" + keccak(signature)`. The header has the extension `"standin_steps": [{"from","to","label","kind"}…]` for verify, valid, settle, `transferWithAuthorization`, tx and settled.
  - The stand-in facilitator really **verifies the EIP-3009 typed-data signature** with `eth_account`:
    - the recovered signer is `from`;
    - `to == pay_to`;
    - `value >= price_atomic`;
    - `validBefore` is in the future.

    Otherwise it returns 402 with `{"error": "invalid payment"}`. Settling calls `balance.spend(price)`.
  - `sample_facts.json` holds MSFT, AAPL, NVDA, TSLA, AMZN and GOOGL in the same shape as Task 4's recorded live response, with plausible values. Until Task 4 records the live response, use keys `ticker, name, period, revenue, net_income, total_assets, total_liabilities, equity, cash, eps_diluted, shares_outstanding`; Task 4 reconciles the shapes.

- [ ] **Step 1: Write the failing tests.** Use `httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://standin")` and a Task 2 offline wallet.
  - `test_unpaid_request_gets_base_sepolia_only_quote`: 402, and `parse_payment_required` gives one requirement with amount 3000 on `BASE_SEPOLIA`.
  - `test_valid_payment_returns_sample_facts_and_settlement`: sign with `Wallet.sign`, then GET with `PAYMENT-SIGNATURE`. The result is 200, `body["sample"] is True`, `decode_payment_response` gives success with a `0x` tx of 66 chars, and the simulated balance drops by 0.003.
  - `test_tampered_signature_is_rejected`: one changed hex character in the signature gives 402 `invalid payment`, and the balance is unchanged.
  - `test_unknown_ticker_is_404_without_payment`.
  - `test_standin_steps_present`: the settlement raw has `standin_steps` labels `["POST /verify", "valid", "POST /settle", "transferWithAuthorization", …]`.
- [ ] **Step 2: Run the tests.** `pytest tests/test_economy_standin.py -q`. Expected: FAIL (`ImportError`).
- [ ] **Step 3: Implement `economy/standin.py` and `sample_facts.json`.**
- [ ] **Step 4: Run the tests.** `pytest tests/test_economy_standin.py -q`. Expected: PASS.
- [ ] **Step 5: Commit.** "Economy: in-process stand-in seller and facilitator".

### Task 4: Buyer with sequence events, and one recorded live purchase

**Files:**
- Create: `src/agentic_solutions/economy/buyer.py`
- Create: `tests/fixtures/x402/sec_paid_msft.json` (recorded)
- Test: `tests/test_economy_buyer.py`

**Interfaces:**
- Consumes: Tasks 1–3.
- Produces:
  - `Emit = Callable[[dict], None]`.
  - `class Buyer(seller_url: str, http: httpx.AsyncClient, wallet: Wallet, simulated: bool)`.
  - `async get_price(ticker: str, emit: Emit) -> dict`. It returns `{"ticker", "price_usd", "network", "asset", "pay_to"}` or `{"error": str}`.

    It emits, as `seq` events:
    - `tools→seller call "GET company-facts?ticker=T"`;
    - `seller→tools return "402 · $0.003 USDC · Base Sepolia"` (or the HTTP status on failure).
  - `async buy(ticker: str, max_price_usd: float, spent_chat_usd: float, thread_id: str, emit: Emit) -> dict`. It returns `{"status": "bought"|"refused"|"failed", "facts": dict | None, "payment": {"amount_usd", "tx", "network", "simulated"} | None, "message": str}`.

    It emits, in order:
    1. `tools→wallet call "authorise $0.003"`;
    2. `wallet note` "policy ✓ …" or "policy ✗ <refusal>";
    3. `wallet→tools return "signed authorisation (EIP-3009)"`;
    4. `tools→seller call "GET … + PAYMENT-SIGNATURE"`;
    5. the facilitator rows:
       - **Live:** `reported` rows seller→facilitator `POST /verify`, facilitator→seller `valid`, seller→facilitator `POST /settle`, facilitator→chain `transferWithAuthorization`, chain→facilitator `tx 0x…`, facilitator→seller `settled`.
       - **Offline:** the stand-in's `standin_steps`, with kind `call` or `return`.
    6. `seller→tools return "200 · company facts + PAYMENT-RESPONSE (tx 0x…)"`;
    7. `tools→wallet call "record spend"`;
    8. one `wallet` event `{"type": "wallet", "address", "balance_usdc", "change_usdc": -0.003, "ticker", "tx", "simulated", "spent_chat_usdc", "spent_today_usdc", "policy": {"per_call", "per_chat", "per_day"}}`.

    Every `seq` event has the shape `{"type": "seq", "from", "to", "label", "kind", "detail": str | None}`. `detail` holds decoded headers, with the signature replaced by `"<signature>"`.

- [ ] **Step 1: Record one live purchase.** This is a manual step, costing $0.003 in test USDC.
  - Run a short script with `Buyer(X402_SEC_URL, httpx.AsyncClient(), live wallet, simulated=False).buy("MSFT", 0.01, 0, "record", print)`, with the `.env` key.
  - Save the facts and the decoded settlement to `sec_paid_msft.json`, with no key or signature.
  - Check the tx on `https://sepolia.basescan.org/tx/<tx>`.
  - Reconcile `sample_facts.json` to the live shape (amend Task 3) and ledger the shape as a ruling.
- [ ] **Step 2: Write the failing tests.** Use the stand-in from Task 3 over `ASGITransport`, and a list as `emit`.
  - `test_get_price_emits_two_rows`: labels and kinds as above, and `price_usd == 0.003`.
  - `test_buy_offline_full_sequence`:
    - the order of `(from, to, kind)` tuples matches the list above, with solid facilitator rows;
    - status `bought`, `payment.simulated is True`, and the last event is `wallet` with `change_usdc == -0.003`;
    - the ledger records one simulated payment.
  - `test_buy_refused_signs_nothing_and_requests_nothing_paid`: with `max_price_usd=0.001`, status is `refused`, the message is the copy, no `PAYMENT-SIGNATURE` request reaches the stand-in (count the requests), and there's no `wallet` event.
  - `test_live_rows_are_reported`: an httpx `MockTransport` replays the recorded 402 and then a 200 with the recorded `PAYMENT-RESPONSE`. The facilitator rows have `kind == "reported"`.
  - `test_failed_paid_request_records_nothing`: the mock returns 500 without `PAYMENT-RESPONSE`. Status is `failed`, the message says "No payment was taken.", and the ledger is empty.
  - `test_events_never_contain_key_or_signature`: across all events, the key hex and the signature hex are absent.
- [ ] **Step 3: Run the tests.** `pytest tests/test_economy_buyer.py -q`. Expected: FAIL (`ImportError`).
- [ ] **Step 4: Implement `economy/buyer.py`.**
- [ ] **Step 5: Run the tests.** `pytest tests/test_economy_buyer.py tests/test_economy_standin.py -q`. Expected: PASS.
- [ ] **Step 6: Commit.** "Economy: buyer with sequence events; recorded live purchase".

### Task 5: The agent, offline script, registry, app wiring and wallet API

**Files:**
- Create: `src/agentic_solutions/agents/paid_research_agent/{__init__.py,graph.py,prompts.py}`
- Modify:
  - `src/agentic_solutions/web/registry.py`: `BuildContext.economy` and `.live`; `PatternSpec.trace_view`; the spec `paid_research`.
  - `src/agentic_solutions/web/app.py`:
    - `_open_economy`, with `build_context(llm_factory, live=False)`;
    - `graph_for` passes `live=True`;
    - `trace_view` in the pattern detail;
    - the wallet endpoint.
  - `src/agentic_solutions/web/config.py`: the X402 settings.
  - `src/agentic_solutions/web/runner.py`: `_CUSTOM_EVENTS |= {"seq", "wallet"}`.
  - `src/agentic_solutions/web/offline/scripts.py`: the `PAID_RESEARCH` script.
- Test: `tests/test_paid_research_graph.py`, `tests/test_paid_research_offline.py`; update `tests/test_registry.py` and `tests/test_runner.py`.

**Interfaces:**
- Consumes: Task 4's `Buyer`.
- Produces:
  - `build_graph(*, buyer: Buyer | None, checkpointer=None, llm_factory=None)`.

    The nodes are `ask`, `agent` and `tools`; `MAX_TOOL_ROUNDS = 6`; `EDGE_LABELS`; `LIFELINES = (("agent","Agent"), ("tools","Tools"), ("wallet","Wallet"), ("seller","SEC service"), ("facilitator","Facilitator"), ("chain","Base Sepolia"))`.

    `State`:
    - `messages`;
    - `tool_rounds: int`;
    - `turn: int` (incremented per question);
    - `payments: Annotated[list[dict], operator.add]` (one per bought: `{ticker, amount_usd, tx, network, simulated, turn}`);
    - `sequence: Annotated[list[dict], operator.add]` (every emitted `seq` event, with `turn`).

    Tools: `get_price(ticker: str)` and `buy_company_facts(ticker: str, max_price_usd: float)`.
    - The tools node emits `agent→tools call "<tool>(args)"` and `tools→agent return "<short result>"`.
    - The agent's final answer emits `agent note "answers"`.
    - `spent_chat_usd` is the sum of this thread's `payments`.
    - The thread id comes from the run config.
    - With `buyer is None` (live but no key), both tools return `"The live wallet isn't set up: add X402_WALLET_PRIVATE_KEY to .env."`.
  - Prompt rules: the spec's agent bullets, ending with a `Paid:` line of `- TICKER $0.003 tx 0x5b2e…c7`, or `- none`.
  - `BuildContext.economy: EconomyServices | None`, where `EconomyServices(offline_buyer: Buyer, live_buyer: Buyer | None, wallet_info: Callable[[bool], Awaitable[dict]])`, and `BuildContext.live: bool = False`.
  - `PatternSpec.trace_view: Literal["graph", "sequence"] = "graph"`. The pattern detail JSON gains `"trace_view"` and `"lifelines"` (a list of `[id, label]`; empty for graph patterns).
  - `GET /api/patterns/paid_research/wallet?mode=offline|live` returns `{"address", "network": "Base Sepolia", "balance_usdc", "simulated", "policy", "spent_today_usdc", "explorer": "https://sepolia.basescan.org/address/<addr>" | None}`.
    - `live` requires `may_choose_model`; otherwise 403.
    - `live` with no key returns 404, `"live wallet not configured"`.
  - Registry entry: `_spec("paid_research", "Payment on crypto rails: the agent buys data per call", "The agent reads a price, decides to buy SEC company facts, and pays per call in test USDC over x402.", "chat", _build_paid_research, "paid_research_agent", samples, trace_view="sequence", timeout_s=120)`. The samples are the spec's three.
  - The offline script `PAID_RESEARCH`, keyed `"paid_research"` in `SCRIPTS`:
    - `get_price` for each ticker named;
    - then `buy_company_facts(ticker, 0.01)` for each;
    - then an answer built from the tool results, ending with `Paid:`.

    Ticker words map Microsoft→MSFT, Apple→AAPL, Nvidia→NVDA, Tesla→TSLA, Amazon→AMZN, Google/Alphabet→GOOGL. Free text falls back to MSFT.

- [ ] **Step 1: Write the failing tests.**
  - `test_paid_research_graph.py`, reusing the fake-model style of `tests/test_knowledge_graph_graph.py` with a stand-in Buyer:
    - `test_price_then_buy_records_payment_and_sequence`: `payments` has one entry and `sequence` contains `agent→tools`, the wallet note and the `wallet` event's row.
    - `test_second_purchase_over_chat_limit_is_refused`: the policy per chat is set to 0.005, and the second buy's tool result is the per-chat copy.
    - `test_no_buyer_says_wallet_not_set_up`.
    - `test_tool_round_cap`: after 6 rounds the tools are unbound.
  - `test_paid_research_offline.py`: each sample runs to `paused` with a `Paid:` line naming the right tickers, and every `seq` event's `from` and `to` are in `LIFELINES`.
  - `test_registry.py`: `paid_research` exists with `trace_view == "sequence"`, and others default to `"graph"`.
  - `test_runner.py`: `seq` and `wallet` custom events are yielded.
  - API (`tests/test_api.py`):
    - the offline wallet endpoint returns `simulated: true` and `balance_usdc == 20.0`;
    - the live endpoint from a non-local request is 403;
    - the response never contains the key.
- [ ] **Step 2: Run the tests.** `pytest tests/test_paid_research_graph.py tests/test_paid_research_offline.py tests/test_registry.py tests/test_runner.py tests/test_api.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
  - Build the agent mirroring `agents/knowledge_graph_agent/graph.py`. Emit through `get_stream_writer()` and also return the events in the node's `sequence` update.
  - Wire it in the app. `_open_economy` builds:
    - the Ledger;
    - an offline `Wallet`, with a throwaway key if none is set, `SimulatedBalance(20.0)` and `simulated=True`;
    - the stand-in, behind `httpx.AsyncClient(transport=ASGITransport(standin), base_url="http://standin")`;
    - a live `Wallet` with `ChainBalance` and a live `Buyer` (`httpx.AsyncClient(timeout=30)`) only when `X402_WALLET_PRIVATE_KEY` is set.

    It closes the clients on shutdown. If the `economy` extra isn't installed, it logs once and the pattern's tools say the economy package is missing. App startup must not fail.
- [ ] **Step 4: Run the tests.** Run the Step 2 command, then `pytest -q`. Expected: all PASS.
- [ ] **Step 5: Commit.** "Agent economy: paid research agent, offline script and wallet API".

### Task 6: Sequence diagram and wallet panel (frontend)

**Files:**
- Create: `src/agentic_solutions/web/static/sequence.js`, `src/agentic_solutions/web/static/wallet.js`
- Modify:
  - `static/index.html`: `<div class="trace-wallet" id="trace-wallet" hidden></div>` directly after `#trace-graph`.
  - `static/app.js`:
    - `openBench` chooses `createSequence` when `pattern.trace_view === "sequence"`;
    - `onEvent` forwards to `b.graph.onEvent?.(evt)` and `b.wallet?.onEvent(evt)`;
    - `restoreBench` calls `b.graph.load?.(saved.values?.sequence ?? [])` and `b.wallet?.load(saved.values?.payments ?? [])`;
    - the wallet info is fetched for the chosen model's mode on open and on model change.
  - `static/api.js`: `getWallet(patternId, mode)`.
  - `static/styles.css`: the sequence and wallet styles.
- Test: `tests/js/sequence.test.mjs`, `tests/js/wallet.test.mjs`

**Interfaces:**
- Consumes: the pattern detail's `trace_view` and `lifelines`, and the `seq` and `wallet` events from Task 5.
- Produces:
  - `createSequence(el, lifelines)`. It returns the graph interface `{reset(), setNodeState(), flashEdge(), highlight(), destroy()}`, where the last four are no-ops, plus `onEvent(evt)` and `load(records)`.
  - `sequenceRows(events) -> Array<{n, from, to, label, kind, detail, divider?}>`: a pure function. Steps are numbered per turn, and a turn change inserts `{divider: true}`.
  - `createWalletPanel(el)`: `{show(info), onEvent(evt), load(payments), destroy()}`.
  - `walletLines(payments) -> Array<{text, href|null}>`: a pure function. The text is `"−0.003 · MSFT · tx 0x5b2e…c7"`, with href `https://sepolia.basescan.org/tx/<tx>`. When simulated, the text is `"−0.003 · MSFT · simulated"` with a null href.

- [ ] **Step 1: Write the failing tests.**
  - `sequence.test.mjs`:
    - `rows number per turn and add a divider`;
    - `reported rows keep kind reported`, which the renderer draws dashed;
    - `restore rebuilds rows and payments`: `load` of a saved `sequence` gives the same rows as live events.
  - `wallet.test.mjs`:
    - `live payment links to basescan`;
    - `simulated payment has no link`;
    - `amounts show three decimals`.
- [ ] **Step 2: Run the tests.** `node --test tests/js/sequence.test.mjs tests/js/wallet.test.mjs`. Expected: FAIL (module not found).
- [ ] **Step 3: Implement.**
  - The SVG follows the approved mockup (`.superpowers/brainstorm/*/content/sequence-and-wallet.html`):
    - lifeline heads with id-scoped classes;
    - solid `call` arrows and dotted `return` arrows;
    - `reported` arrows dashed and labelled "reported by the service" once per block;
    - `note` drawn as a yellow box on the lifeline;
    - numbered steps.
  - Rows append live and the height grows. Hovering a row shows `detail`.
  - The wallet panel is layout A, under the diagram.
- [ ] **Step 4: Run the tests.** `node --test tests/js/*.test.mjs`. Expected: all PASS.
- [ ] **Step 5: Commit.** "Agent economy: sequence diagram trace and wallet panel".

### Task 7: Catalog, Guide, use case, README and browser check

**Files:**
- Modify:
  - `src/agentic_solutions/web/catalog.yaml`: the category `economy` after `governance`, and the pattern `crypto-rails` as in the spec, with a `use_case` draft and `[diagram 1]`.
  - `README.md`: a "Test wallet for the Agent economy pattern" section covering the wallet script, the Circle faucet, the `.env` names and the `economy` extra.
- Create: `src/agentic_solutions/agents/paid_research_agent/explanation.md` and `src/agentic_solutions/web/static/diagrams/crypto-rails-architecture.svg`.
- Test: the existing catalog, guide and skeleton tests (`tests/test_catalog.py`, `tests/test_guides.py`, `tests/test_skeletons.py`), plus `test_economy_category_listed` in `tests/test_catalog_api.py`.

- [ ] **Step 1: Write the failing test.** `test_economy_category_listed`: the `/api/catalog` categories end with `economy`, named "Agent economy" with description "How does the agent pay for what it uses?". Its first pattern is `crypto-rails`, named "Payment on crypto rails", with demo `paid_research`.
- [ ] **Step 2: Run the tests.** `pytest tests/test_catalog_api.py -q`. Expected: FAIL.
- [ ] **Step 3: Write the catalog entries, the Guide, the use case SVG and the README section.**
  - The SVG is drawn in the knowledge-graph diagram style, with scoped `cra-` ids: Agent → Tools → Wallet (policy) → SEC service → Facilitator → Base Sepolia.
  - The Guide uses the generic Guide sections and the owner's style: plain, concise, for architects.
- [ ] **Step 4: Run the tests.** `pytest -q` and `node --test tests/js/*.test.mjs`. Expected: all PASS.
- [ ] **Step 5: Browser check.** Start the app on port 8010 and use Chrome at 1440 × 900 through CDP, as in earlier work.
  - **Offline:** run the Microsoft sample. Expected:
    - the diagram builds step by step, with solid facilitator rows;
    - the wallet goes 20.000 → 19.997, with a "simulated" line;
    - no console errors.
  - **Live**, with claude-haiku and the real key: the same sample. Expected:
    - dashed "reported" facilitator rows;
    - the on-chain balance drops by 0.003;
    - the Basescan link opens the real tx.
  - **Reload mid-chat:** the diagram and the wallet lines are restored.
- [ ] **Step 6: Commit.** "Agent economy: catalog, Guide, use case diagram and README".
