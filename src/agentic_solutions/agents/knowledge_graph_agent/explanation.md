# Knowledge Graph - Ontology-Guided Graph Reasoning

## What it is
The Knowledge Graph pattern answers questions from a structured model of things and how they connect, such as systems, teams and the dependencies between them.

The model is held as facts linking entities, often defined by an ontology that also states rules, such as "a dependency is transitive". The agent finds the entities a question names and follows their connections, so it can join several facts that no single document states.

A reasoner can apply the ontology's rules to derive facts that were never written down. Each answer can then show the chain of facts behind it.

## When to use it
- Questions are about how things connect, such as people, teams, products, systems and dependencies.
- Answers need several hops along relations rather than one matching passage.
- The answer should come with the chain of facts that supports it.
- The agent should build up structured knowledge as it works.
- Not when answers live in prose and a matching paragraph is enough. Building and maintaining a graph costs far more than indexing documents.

## How it works
Roles:
- **Graph store**: holds entities, relations and, ideally, where each fact came from.
- **Entity linker**: finds the entities named in the question and resolves them to entries in the graph.
- **Graph query**: follows relations from those entries and returns the connected facts.
- **Agent**: answers from the returned facts.
- **Graph writer** (optional): adds new entities and relations learned during the interaction.

Flow:
1. The entity linker extracts the entities in the question and resolves each to a graph entry.
2. The graph query follows their relations, one or more hops out, and returns the facts it reached.
3. The agent answers from those facts.
4. If the graph grows at run time, the writer adds what was learned, after checks.

## Design considerations
- **Where the graph comes from:** Curated or loaded from structured data is accurate but slow to grow. Extracted by a model from documents is broad but noisy. Grown from conversations adapts over time but accumulates errors.
- **Schema:** A fixed set of entity and relation types keeps queries consistent. An open schema captures more but fragments, as "works at" and "employed by" become two relations. An ontology fixes the types and adds rules a reasoner can apply.
- **Entity resolution:** "Acme" and "Acme Inc" must become one entry, and the question's mention must link to it. This is the usual weak point: missed links give empty or wrong lookups.
- **How to query:** A model writing queries in the graph's query language is flexible but can write wrong ones. Fixed traversals, such as neighbours within two hops, are predictable but narrower. Bound the hops, because neighbourhoods grow fast.
- **Who reasons:** A reasoner applies the ontology's rules exactly and repeatably. A model asked to apply them itself makes mistakes once a conclusion needs several rules joined.
- **Storage:** A dedicated graph database suits large graphs and deep traversals. An in-memory graph suits small ones.
- **Writing back:** Validate before writing, and record the source and time of each fact, so a wrong one can be traced and removed.
- **Combine with passages:** Linking facts to the passages they came from lets answers cite them, and lets text search fill gaps the graph does not cover.

## Trade-offs
- Multi-hop and relationship questions become answerable, with an explainable path.
- Extraction and entity resolution limit quality; mistakes there give confident wrong answers.
- More effort to build and maintain than a document index.
- Wrong facts written into the graph persist and affect later answers.
- Nuance and context in prose are lost when text is reduced to triples.

## Related patterns
- The dividing line with [[memory/rag]]: Knowledge Graph retrieves entities and the relations between them. RAG retrieves passages of text that resemble the query, and cannot follow a chain of relations unless one passage happens to state it all.
- [[memory/episodic]] remembers what happened with a user; facts extracted from those episodes can feed a graph.
- [[cognitive/react]] fits when graph queries are one tool the agent calls in a loop, deciding how far to explore.

## How this Studio implements it

### Mapping
- **Graph store** → the `ontology` MCP server: an OWL ontology in a Turtle file, held in memory with RDFLib. Edit the file, or point `ONTOLOGY_FILE` at another one, and the next tool call reloads it.
- **Reasoner** → `owlrl`, applying the ontology's OWL 2 RL rules (inverse, transitive and sub-properties, property chains). Facts are marked stated in the file or inferred.
- **Entity linker** → the `find_entities` and `describe_entity` tools: match a name or label to an entity in the ontology.
- **Graph query** → the `query` tool (read-only SPARQL over the inferred facts) and `explain`, which shows the stated facts and rules behind an inferred one.
- **Agent** → `agent`: the model. It reads the schema with `describe_schema` first, maps the question to the ontology's own properties, and answers in a few sentences with a "Facts:" list. The graph is its only source of facts about the organisation. Where judgement helps, such as how risky a change usually is, it adds a separate "Assessment:" of general guidance, which it never presents as graph facts.
- **Tools** → `tools`: runs the model's calls on the ontology server over MCP.
- **Between questions** → `ask`: waits for your next message.
- **Graph writer** → not implemented: every tool is read-only. `validate` checks the data against the ontology's SHACL shapes instead.

### Framework concepts
- **Forced schema read:** the first model call of a conversation is bound with `tool_choice="describe_schema"`. If a model answers instead, `agent` reads the schema for it.
- **Generic tools:** no tool or prompt names any ontology term, so the file can change completely without code changes.
- **Prebuilt tool node:** `tools` is LangGraph's `ToolNode`. It runs the model's tool calls and returns each result as a message.
- **MCP client:** the ontology server runs in-process over MCP's in-memory transport. The same server runs on its own with `python -m agentic_solutions.mcp_servers.ontology`.

### Key code
How `agent` makes the schema the first step of a conversation:
```python
        must_read_schema = rounds == 0 and not _has_schema(state)
        llm = (llm_factory or get_llm)()
        if must_read_schema:
            llm = llm.bind_tools(tools, tool_choice=SCHEMA_TOOL)  # the schema comes first
        elif rounds >= MAX_TOOL_ROUNDS:
            llm = llm.bind_tools(tools, tool_choice=NO_TOOLS)
        else:
            llm = llm.bind_tools(tools)
        reply = declined_or(await llm.ainvoke([SystemMessage(SYSTEM_PROMPT), *state["messages"]], config))
        calls = reply.tool_calls
        if must_read_schema and not any(c["name"] == SCHEMA_TOOL for c in calls):
            # A model that ignored the forced choice: read the schema for it, and drop its reply.
            reply = AIMessage("", tool_calls=[{"name": SCHEMA_TOOL, "args": {}, "id": f"schema-{uuid4().hex[:12]}"}])
            calls = reply.tool_calls
```

### Try this
- Send `Which business processes are impacted if the customer master table changes?`. No line in the file links a table to a process: the reasoner follows which applications use the table and which processes they support.
- Send `Which business units are affected if dbsrv01 fails?`. `dbsrv01` is an alias, so the agent resolves it first. The server hosts several databases, which makes it a single point of failure.
- Send `Which high-criticality applications run on only one server?`. A plain graph query, with no reasoning needed.
- Send `What does the outage of the Web Shop cost per hour?`. The ontology has no cost data, so the agent says so instead of guessing.
- Compare with [[memory/rag]]: which of these questions could a passage search answer, given that no single sentence states the full chain?
