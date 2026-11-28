# Enterprise ontology: richer example data and business processes: design

Date: 2026-11-29
Status: draft for approval
Builds on: `2026-11-28-knowledge-graph-ontology-design.md`

## 1. Intent

The shipped ontology has 5 individuals, so every question has an obvious answer, and the demo can't show why a knowledge graph is worth building. This change makes the example realistic:
- **Example data:** a mid-size company's IT estate, with shared dependencies, aliases and a few deliberate gaps.
- **Business processes:** the owner's own question, "what business process is impacted by a database table change?", becomes answerable through the reasoner.

**Approach (owner's choice, option b):** data plus a small schema extension. Option (a), data only, would have left business processes unmodelled.

## 2. Goals, non-goals, anti-goals

**Goals**
- **Scale:** about 150–250 individuals, enough that impact and dependency questions need several hops and return several answers.
- **Business processes:** a business process class, linked so a change to a table, database or server reaches the processes that depend on it, transitively.
- **Aliases:** some entities have aliases, so entity resolution matters. The generic tools find entities by any of their names.
- **Gaps:** a few deliberate gaps that `validate` reports.
- **New samples** for the Studio that show the graph's value.

**Non-goals**
- No change to the reasoner, the store's limits or the agent.
- No new MCP tools.
- No graph database.

**Anti-goals**
- **Ontology-specific code.** The tool change is generic: `skos:altLabel` is a standard alias property.
- **Unrealistic or branded data presented as real.** The data uses generic system names (General Ledger, HR Core, Web Shop), except for `ex:OracleERP`, which the owner's original file already has.
- **Rewriting the owner's file.** The existing classes, properties, shapes and the five original individuals stay exactly as written. The changes are additions.

## 3. Schema extension (in the owner's style: OWL 2 RL only)

| Term | Definition |
|---|---|
| `ex:BusinessProcess` | A plain `owl:Class`, added to the existing `owl:AllDisjointClasses` list. |
| `ex:usedByApplication` | Table → application. A sub-property of `ex:supports`; the inverse of `ex:usesTable`. "If the table changes, the application is affected." |
| `ex:usesTable` | Application → table, declared as the inverse. |
| `ex:supportsProcess` | Application → business process. Domain `ex:EnterpriseApplication`, range `ex:BusinessProcess`. Deliberately **not** a sub-property of `ex:supports` (see the note below). A sub-property of `ex:impactsProcess`. |
| `ex:ownsProcess` | Business unit → business process. The inverse of `ex:processOwnedBy`. |
| `ex:processOwnedBy` | Business process → business unit. Functional. |
| `ex:impactsProcess` | Asset → business process: `owl:propertyChainAxiom ( ex:supports ex:supportsProcess )`. With `ex:supportsProcess` as its sub-property, an application also impacts its own processes directly. |
| `ex:ProcessShape` | SHACL: a business process needs exactly one owner. |

**Why `supportsProcess` stays out of `supports`:** `ex:supports` has the range `ex:ITAsset`. If `supportsProcess` were a sub-property of `supports`, OWL 2 RL's range rule would infer every business process to be an IT asset, which is wrong. So processes are reached only through the `impactsProcess` chain: a table change reaches an application through `usedByApplication`, which is under `supports`; the application then reaches its processes through `supportsProcess`. A test checks that no process is inferred to be an IT asset (§7).

## 4. Example data

**The company:** a fictional mid-size distributor. Counts are approximate.

| Kind | Count | Notes |
|---|---|---|
| Business units | 6 | Finance (existing), Human Resources, Sales, Operations, Procurement, IT |
| Business processes | 10 | Order to Cash, Procure to Pay, Record to Report, Payroll, Hire to Retire, Customer Support, Inventory Management, Financial Close, Expense Management, Access Management. Each has an owner unit. |
| Enterprise applications | 18 | Includes `ex:OracleERP` (existing). Each has an owner, a criticality (high, medium or low), and the processes it supports. |
| Servers | 24 | Production and test, with `ex:environment`. Some host several databases, which makes them single points of failure. |
| Databases | 14 | Includes `ex:FIN_DB` (existing). Each is hosted on a server; a few are shared by several applications. |
| Tables | about 60 | Includes `ex:AP_INVOICES` (existing). Some are used by several applications, so a table change crosses business units. |
| Aliases | 15–20 | `skos:altLabel` on servers (hostnames such as `dbsrv01.corp.local`) and applications (short names such as "GL"). |

**Deliberate gaps** that `validate` should report:
- one application with no owner;
- one database not hosted on a server;
- one business process with no owner.

**Facts the data must support,** each needing the reasoner:
- **Shared dependency:** a change to one shared table, such as the customer master, impacts at least 3 processes owned by 2 or more business units.
- **Single point of failure:** one database server failure impacts at least 4 business units.
- **Isolated asset:** at least one test server impacts no business process.

**Writing the data:** a one-off generator script in the scratchpad produces the additions as hand-readable Turtle, grouped by kind with comments. Only the resulting `.ttl` is committed. The owner will maintain the file by hand from then on.

## 5. Generic tool change

- **`find_entities`:** matches the text against every `rdfs:label` and `skos:altLabel` of an entity, not just the first label.
- **Name resolution** (`describe_entity` and `explain`): also accepts a `skos:altLabel`.
- **`describe_entity`:** includes the entity's aliases.
- **Tests:** these run on the family-tree fixture with an added alias, so the change stays generic.

## 6. Studio

**New samples,** replacing the current three:
1. "Which business processes are impacted if the customer master table changes?" Shows the owner's question working, across business units.
2. "Which business units are affected if dbsrv01 fails?" Uses an alias, and shows the blast radius of a single point of failure.
3. "Which high-criticality applications run on only one server?" A pure graph query, with no reasoning needed.
4. "What does the outage of the Web Shop cost per hour?" Not modelled: the ontology has no cost data.

**Offline script:** rewritten for the four samples. It follows the tool results, as now, so its answers stay right if the owner edits the data.

**Guide:** the "Try this" section is updated to match the new samples.

## 7. Testing

- **Reasoner checks** on the shipped file:
  - each of the three "facts the data must support" in §4 holds;
  - no business process is inferred to be an IT asset;
  - the disjointness causes no contradictions (there are no `owl:Nothing` members).
- **`validate`:** reports exactly the three deliberate gaps.
- **Aliases:** `find_entities` and `resolve` work on the family fixture and on the shipped file.
- **Offline:** the four samples run, every listed fact comes from that run's tool results, and the not-modelled sample says costs aren't modelled.
- **Live:** Claude Haiku and DeepSeek on the four samples, checking their facts against the inferred graph.
- **Size and speed:** the shipped file loads and reasons in under 2 s.
- **Browser at 1440 px:** the samples run offline, with no console errors.

## 8. Calls made in this design (for the owner to check)

- **Business processes are not IT assets.** `supportsProcess` is kept out of `supports`, so the reasoner never classes a process as an asset. Processes are reached through the `impactsProcess` chain instead.
- **`impactsProcess`** is defined as a property chain, matching the style of the owner's `impactsBusinessUnit`.
- **Aliases use `skos:altLabel`,** the standard alias property, and the tools read it generically.
- **Generic system names, except `Oracle ERP`,** which was already in the owner's file.
- **A generator writes the data once;** only the Turtle file is committed.
- **The samples change,** and the old business process sample becomes answerable.
