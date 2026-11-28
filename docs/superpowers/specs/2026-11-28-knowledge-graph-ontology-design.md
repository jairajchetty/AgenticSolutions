# Knowledge Graph demo: an ontology behind MCP, with a reasoner: design

Date: 2026-11-28
Status: draft for approval

## 1. Intent

Knowledge Graph is a Guide-only pattern. This design makes it live. The agent answers questions such as "Which business units are affected by a server outage?" from an OWL ontology. It reaches the ontology through an MCP server that runs a reasoner, so every answer rests on stated or inferred facts, not on the model's own reading of the axioms.

The owner will change the ontology, possibly completely, by editing the file. So nothing in the server or the agent may depend on this ontology's terms.

## 2. Goals, non-goals, anti-goals

**Goals**
- **An MCP server, `ontology`:** loads a Turtle file, materialises its OWL 2 RL inferences, and offers generic, read-only tools to discover the schema, find and describe entities, run SPARQL, explain an inferred fact, and validate SHACL shapes.
- **The owner's ontology:** `enterprise-improved.ttl` ships as the default. Pointing a setting at another file, or editing this one, changes what the agent knows. The server picks up edits without a restart.
- **A ReAct agent:** discovers the schema before answering, answers only from tool results, and says when the ontology doesn't model what was asked.
- **A Studio demo:** Knowledge Graph becomes live, with offline (scripted) and live models, samples, edge labels, a fixed layout and a rewritten Guide.

**Non-goals**
- No editing of the ontology through the agent: all tools are read-only.
- No OWL 2 DL reasoning, so no HermiT and no Java.
- No triple store or graph database. The graph lives in memory, in RDFLib.
- No support for formats other than Turtle in this version.

**Anti-goals**
- **Ontology-specific code.** No tool, prompt or script may name `ex:`, `supports`, `BusinessUnit` or any other term from the current file. The offline script is the one exception, and only in its fixed sample answers (§9).
- **The model reasoning over raw axioms.** The model never receives the ontology text, only tool results.
- **Answers that blur stated and inferred facts.** Every fact the agent reports can be traced to a tool result, and inferred facts can be explained.

## 3. Approaches considered

| Decision | Options | Chosen | Why |
|---|---|---|---|
| Who reasons | LLM reads the ontology; reasoner behind MCP | **Reasoner behind MCP** | Recent work recommends it: AWS 2026 semantic-layer guidance; ontology MCP servers such as owl-mcp and OLAF; benchmarks (OWL Proofs, WWW '26; OntoURL) show LLMs weak at derivations beyond transitive closure. |
| Reasoner | HermiT (OWL 2 DL, Java); **owlrl (OWL 2 RL, Python)** | **owlrl, plus pyshacl for SHACL** | No Java is installed. Every axiom in the ontology is in OWL 2 RL. The spike derived the expected facts in 0.05 s. |
| Tool design | **(A) generic discovery tools**; (B) SPARQL only; (C) generic plus a per-ontology config | **A** | The owner's choice. It stays generic without a config file, and `explain` shows the reasoner's work. |

**Spike (2026-11-28):**
- **Libraries:** `rdflib` 7.6, `owlrl` 7.6.2 and `pyshacl` 0.40.2 install on Python 3.14.
- **Inference:** the OWL 2 RL closure of `enterprise-improved.ttl` takes 0.05 s and grows it from 115 triples to 405. It infers `DBServer01 impactsBusinessUnit FinanceBU` and `FIN_DB impactsBusinessUnit FinanceBU`, exactly as the file's own comment expects, plus the transitive `supports` and the inverse `dependsOn` and `hosts`.
- **SHACL:** the shapes conform.

## 4. The ontology file

- **Default:** the owner's file is committed at `src/agentic_solutions/mcp_servers/ontology/ontologies/enterprise.ttl` and ships with the package.
- **Setting:** `ONTOLOGY_FILE` points the server at any other Turtle file.
- **Reloading:** before each tool call, the server checks the file's modification time and size. If either changed, it reparses the file and recomputes inferences before answering. A file that fails to parse keeps the last good graph, and the tools report the parse error in an `ontology_status` field, so a typo while editing never takes the demo down.
- **On startup:** if the file is missing or doesn't parse, the Studio still starts. The Knowledge Graph tools then say the ontology is unavailable, as the RAG demo does when its library is missing.

## 5. Inference

- **Reasoning:** `owlrl.DeductiveClosure(OWLRL_Semantics)` runs over a copy of the parsed graph. Both graphs are kept:
  - the **stated** graph: the file as written;
  - the **inferred** graph: the closure.
- **Stated or inferred:** a fact is "inferred" when it is in the closure but not in the stated graph.
- **Filtering:** the closure adds many trivial facts, such as reflexive `owl:sameAs`, `rdf:type owl:Thing` and datatype axioms. Tool results drop them. A fact is reported only if its predicate is defined in the ontology (it appears as the subject of a property declaration in the stated graph) or is `rdf:type` with a class defined in the ontology. `rdfs:label` and `rdfs:comment` are reported as annotations.
- **Limits:** if the closure takes longer than 30 s or yields more than 2,000,000 triples, the server falls back to the stated graph alone and says so in `ontology_status`.

## 6. The MCP server: `ontology`

**Location:** `src/agentic_solutions/mcp_servers/ontology/`, laid out like the library server (`server.py`, `graph.py` for the loader and reasoner, `config.py`, `__main__.py`). All tools are `readOnlyHint=True`, and errors come back as plain tool errors.

**How entities are named:** results use compact names (`ex:FIN_DB`) built from the file's own prefixes, with full IRIs where no prefix applies. Tools accept either form, or a label.

| Tool | Arguments | Returns |
|---|---|---|
| `describe_schema` | none | The ontology's label and version. Its classes, each with name, label, comment, superclasses and instance count. Its properties, each with name, label, comment, kind (object or datatype), domain, range, characteristics (transitive, functional, symmetric), inverse, superproperties and property chain. The prefixes, and `ontology_status`. |
| `find_entities` | `text` (1–200 characters), `limit` (1–50, default 20) | Individuals and classes whose name or label contains the text (case-insensitive), each with name, label and types. |
| `describe_entity` | `entity` | The entity's label, types (stated and inferred), outgoing and incoming facts. Each fact has a property, a value and `"inferred": true/false`. |
| `query` | `sparql` (SELECT or ASK only, at most 5,000 characters), `inferred` (default true) | The variables and up to 200 rows (`truncated` is true if there were more), with compact names. It runs against the inferred graph, or the stated graph when `inferred` is false. Anything other than SELECT or ASK, including any update, is rejected. The query has a 10 s limit. |
| `explain` | `subject`, `property`, `object` | Whether the fact holds, and whether it is stated or inferred. For an inferred fact, the shortest path of stated facts from subject to object (breadth-first, at most 6 steps, either direction), plus the axioms of every property on that path that justify it: inverse, sub-property, transitive or property chain. |
| `validate` | none | The SHACL result: whether the data conforms, and for each violation its focus node, path and message. It is computed from the stated graph, with RDFS inference. |

**Notes:**
- **`explain` is generic:** it doesn't reconstruct the reasoner's proof. It shows the stated facts that link the two entities, and the property axioms that let the reasoner join them. That is enough for "why is Finance affected?" on any ontology.
- **How the app starts it:** in-process over MCP's in-memory transport, the way the library and ERP servers start. `python -m agentic_solutions.mcp_servers.ontology` runs it standalone.

## 7. The agent: `knowledge_graph_agent`

**Folder:** the catalog's `knowledge_graph_agent`. The skeleton is replaced by a live graph, as was done for RAG.

**Graph:**
```
START → ask ─(question)→ agent ─(discover / query)→ tools → agent
         ↑  ─(stop)→ END   └─(answer)→ ask
         └─(empty)┘
```
- **Routing:** `Command` routing; the same `ask` as RAG and Approval.
- **Forced schema read:** if the thread has no `describe_schema` result yet, round 0 is bound with `tool_choice="describe_schema"`. Every question also starts with the round counter at 0, and the run is capped at 8 tool rounds per question.
- **Fallback:** if a model ignores the forced call, the agent inserts the `describe_schema` call itself, as RAG does for its forced search.

**System prompt (generic):**
- You answer questions about an organisation's knowledge graph using only the ontology tools. Do not use outside knowledge.
- Start from `describe_schema` to learn which classes and properties exist and what they mean, including their labels, comments and characteristics. Map the question's words to those properties, then use `find_entities`, `describe_entity` or `query` to get the facts.
- The graph includes facts inferred by a reasoner. When an answer rests on an inferred fact, say so, and use `explain` to show why.
- If the ontology has no class or property for what was asked, say that the ontology doesn't model it, and name the closest things it does model.
- Answer simply and concisely, then list the facts used under "Facts:", one per line, as `subject property object`, marking inferred ones "(inferred)".

**Samples:**
- "Which business units are affected if DBServer01 fails?"
- "What depends on the Finance database?"
- "What business process is impacted by a change to the AP invoices table?" This shows the "not modelled" answer.

## 8. Studio

- **Registry:** a new `PatternSpec`, id `knowledge_graph`, mode `chat`. Title: "Knowledge Graph: answers from an ontology and a reasoner". Edge labels from §7. A fixed layout, following the Approval and RAG standard.
- **Catalog** (`memory/knowledge-graph`):
  - gains `demo: knowledge_graph`;
  - `builds_on` becomes `[memory/session, cognitive/react, execution/tool-use]`. The demo doesn't use RAG, so the current `memory/rag` entry goes.
- **App:** opens the ontology client next to the library client and passes it in `BuildContext` (a new `ontology` field). Tests use the real committed file, which is small and fast, so no fake reasoner is needed.
- **Settings:** `ONTOLOGY_FILE` (default: the committed file).
- **Guide:** `knowledge_graph_agent/explanation.md`'s Studio section is rewritten for the live demo. Mapping:
  - the graph → the `ontology` MCP server;
  - the reasoner → `owlrl` (OWL 2 RL);
  - the validation → `pyshacl`;
  - `ask`, `agent` and `tools` as nodes.

  The generic sections stay, but get the same writing-guideline review given to RAG.

## 9. Offline (scripted) model

The scripted model is tool-bound, like RAG's:
1. It calls `describe_schema`.
2. Then `find_entities` with the sample's subject.
3. Then a SPARQL `query` for the answer.
4. For the impact sample, `explain`.
5. Then it answers in the §7 format from the tool results.

Its queries and answer wording are fixed per sample, and may name this ontology's terms. They are a teaching script for the shipped file; the live models remain generic. For questions outside the samples, the scripted model lists the samples. A test runs each sample against the real file and checks that every fact in the answer's "Facts:" list appears in a tool result from that run.

## 10. Dependencies

Runtime: `rdflib>=7.6`, `owlrl>=7.6` and `pyshacl>=0.40`. No Java.

## 11. Testing

**Loader and reasoner:**
- The stated and inferred graphs are separate.
- The file's expected inferences appear (`DBServer01 impactsBusinessUnit FinanceBU`).
- Trivial facts are filtered out.
- Changing the file reloads it.
- A broken file keeps the last good graph and reports the error.
- A missing file gives "unavailable".

**Tools:**
- `describe_schema` lists every class and property, with their characteristics, inverses and chains.
- `find_entities` matches labels case-insensitively.
- `describe_entity` marks stated and inferred facts.
- `query` rejects updates, caps rows at 200 and sets `truncated`.
- `explain` returns the stated path for `DBServer01 impactsBusinessUnit FinanceBU`: `FIN_DB hostedOn DBServer01` (walked in reverse, because the file states `hostedOn`, not `hosts`), then `FIN_DB supportsApplication OracleERP`, then `OracleERP ownedByBusinessUnit FinanceBU`. It also returns the axioms that join them: `hostedOn` is the inverse of `hosts`; `hosts` and `supportsApplication` are sub-properties of `supports`; `supports` is transitive; and `impactsBusinessUnit` is the chain of `supports` and `ownedByBusinessUnit`.
- `validate` reports a violation once one is introduced.

**Genericity:** a second, unrelated fixture ontology (a small family tree with a transitive `ancestorOf` and an inverse `parentOf` and `childOf`) runs through every tool without changes. A test also checks that no file under `mcp_servers/ontology` or `agents/knowledge_graph_agent` (prompt and tools) contains `enterprise` or `ex:`.

**Agent:**
- The forced `describe_schema` happens on the first question only.
- The fallback works if a model ignores it.
- The round cap holds.
- Every conditional edge has a label.

**Offline:** the three samples produce answers whose facts appear in their own tool results. The process sample says the ontology doesn't model business processes.

**Live check:** on Claude Haiku and DeepSeek, the three samples plus one free question. Both accept the forced call, and their answers' facts are checked against the inferred graph.

**Browser at 1440 px:** the layout, labels and a run, with no console errors.

## 12. Calls made in this design (for the owner to check)

- **OWL 2 RL with `owlrl`, not HermiT.** It is complete for this file. An ontology that later needs OWL 2 DL features would need HermiT and Java.
- **The ontology file ships with the package**, and `ONTOLOGY_FILE` points elsewhere. Edits take effect without a restart.
- **`explain` shows the stated path and the property axioms,** not the reasoner's internal proof.
- **The schema is read once per conversation, not per question.**
- **Knowledge Graph's "builds on" changes** from RAG and Tool Use to Session, ReAct and Tool Use, to match what the demo does.
- **The answer format** uses a "Facts:" list at the end, in the spirit of RAG's "Sources:".
- **The offline script names this ontology's terms.** It's the only place that does.
