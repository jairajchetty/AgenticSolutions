# Payment on crypto rails

## What it is
The Payment on crypto rails pattern lets an agent pay for a service per call, in stablecoins, with a wallet that enforces a spending policy.

The agent can ask a service for its price, decide whether the data is worth it, and ask the wallet to pay. It cannot spend on its own authority. The wallet checks every purchase against its policy before it signs anything. A refused purchase signs nothing and moves no money.

The pattern uses the x402 protocol. A service answers a request with a price. The caller pays with a signed authorisation and repeats the request, and the service returns the data. No account, card or contract is needed.

This Studio pays in test USDC on Base Sepolia, a test network, so the money has no value. Offline runs use a stand-in seller and facilitator and need no network. The transaction hash is then marked as simulated.

## When to use it
- A service sells data or work per call, and an account or subscription is not practical for an agent.
- The amounts are small and frequent, so card fees and invoices would cost more than the purchase.
- The agent should choose what to buy, within limits that people set and the platform enforces.
- Spend must be capped per call, per conversation and per day, with a record of every payment.
- Not when a person must approve each purchase. Use [[governance/approval]] instead, or combine the two.
- Not when the service is already covered by a contract or an internal budget, where an ordinary key is simpler.

## How it works
Roles:
- **Agent**: reads the price, decides what to buy and explains the result, including any refusal.
- **Tools**: ask for a price, or request a purchase. They hold no money.
- **Wallet**: holds the signing key and the policy. It is the only part that can spend.
- **Seller**: the service. It quotes a price, then returns the data once payment is verified.
- **Facilitator**: verifies the signed payment and settles it on the chain, and pays the network fee.
- **Chain**: records the transfer, so every payment can be checked independently.

Flow:
1. The agent asks the seller for a price. The seller answers with the amount, the network and the asset. Nothing is signed.
2. The agent decides the data is worth the price and asks the wallet to pay up to a stated limit.
3. The wallet checks the quote against its policy. If any rule fails, it refuses and signs nothing.
4. If the policy passes, the wallet signs a payment authorisation and the request is repeated with it.
5. The seller has the facilitator verify and settle the payment. The chain records the transfer.
6. The seller returns the data and a receipt. The agent answers from the data and states what was paid.

## Design considerations
- **Who decides what:** The agent judges value; the wallet judges permission. Keep the policy in code the model cannot change or talk around.
- **The policy:** Limit the network and asset, the price per call, the spend per conversation and the spend per day. The daily limit protects the funds when many people use the agent.
- **Refusals:** Return a refusal as a plain result the agent can explain. A refusal is a normal outcome, not an error.
- **The key:** Keep it out of prompts, logs, events and tool results. Use a dedicated wallet that holds only what the agent may spend.
- **Settlement:** The agent sees a receipt only after settlement. If the paid request fails before then, record no spend and check the balance.
- **Records:** Log each payment with its conversation, amount and transaction. This is the audit trail, and it feeds the daily limit.
- **Testing:** Use a test network first. Real value should follow only when the policy and the records are proven.

## Trade-offs
- Services can be bought per call, without accounts or invoices.
- The cost of each answer is visible and capped.
- The agent may spend on data it did not need. Limits reduce the loss but do not remove it.
- The scheme depends on the seller and the facilitator being honest and available.
- Prices, networks and standards are still changing.
- A wallet key is a high-value secret and needs the same care as any payment credential.

## Related patterns
- The dividing line with [[governance/approval]]: Approval asks a person before each action. Payment on crypto rails lets the agent act alone inside limits set in advance, and refuses outside them. Use both when large amounts need a person.
- [[execution/tool-use]] is how the agent reaches the seller; here the tools sit behind the wallet.
- [[cognitive/react]] describes the loop the agent runs: price, decide, buy, answer.
- [[governance/audit]] fits naturally: the ledger of payments is the record an audit needs.

## How this Studio implements it
### Mapping
- **Agent** → `agent`: the model. It gets the price first, buys only what the question needs, answers from the purchased facts and ends with a "Paid:" line listing each purchase.
- **Tools** → `tools`: runs the model's calls to `get_price` (the unpaid request and the price) and `buy_company_facts` (asks the wallet to pay, then makes the paid request). It also emits the steps drawn in the sequence diagram.
- **Between questions** → `ask`: waits for your next message.
- **Wallet** → the wallet in the economy package. It checks five rules in order, then signs: Base Sepolia and USDC only, the agent's own limit, $0.01 per call, $0.05 per chat and $1.00 per day. All limits are settings.
- **Seller** → live, the SEC company facts service, about $0.003 a call. Offline, a stand-in with sample facts for six US companies.
- **Facilitator** → live, the service's own. Its calls are shown dashed as reported by the service. Offline, a stand-in that verifies the signature, and its calls are shown solid.
- **Chain** → live, Base Sepolia, with a link to the transaction on Basescan. Offline, a simulated balance that starts at 20.000.

### Framework concepts
- **Custom events:** the tools node writes each step as a `seq` event and each wallet change as a `wallet` event, as it happens. The sequence diagram and wallet panel draw from them.
- **State that travels:** each purchase is kept in the conversation's state, so the chat limit counts it. The daily total is kept in a small database.
- **One buyer, two modes:** the same buyer code runs live and offline. Only the seller address and the transport differ.
- **Tool-round cap:** the agent has at most six rounds of tool calls per question, then must answer.

### Key code
How the wallet checks a quote before any signature:
```python
        req = select_requirement(quote)          # Base Sepolia and USDC only
        if req is None:
            return None, "Refused: the wallet pays only in test USDC on Base Sepolia, ..."
        price = req.amount
        if price > _units(max_price_usd):        # the agent's own limit
            return None, f"Refused: the price {_usd(req.amount_usd)} is above your limit ..."
        if price > _units(self.policy.per_call_usd):
            return None, f"Refused: {_usd(req.amount_usd)} is above the wallet's limit ..."
        if _units(spent_chat_usd) + price > _units(self.policy.per_chat_usd):
            return None, f"Refused: this chat has spent {_usd(spent_chat_usd)} ..."
        spent_today = self.ledger.spent_today_usd(self.simulated)
        if _units(spent_today) + price > _units(self.policy.per_day_usd):
            return None, f"Refused: the wallet has spent {_usd(spent_today)} ..."
        return req, None                         # only now may the wallet sign
```

### Try this
- Send `How did Microsoft's revenue and net income move in its latest filing?`. The agent gets the price, buys once, and the wallet goes from 20.000 to 19.997. The diagram shows each step, and the answer ends with a "Paid:" line.
- Send `Compare Apple's and Nvidia's latest revenue.`. Two purchases in one chat. The second is allowed because this chat is still under its limit.
- Send `What's Tesla's cash position?`. A single purchase, answered from the balance sheet.
- Hover an arrow in the diagram to see the full detail of that step. The policy check appears as a note on the Wallet line, and no step shows the key or the signature.
- Compare with [[governance/approval]]: which of these purchases would you want a person to approve first?
