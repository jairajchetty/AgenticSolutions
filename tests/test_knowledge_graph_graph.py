"""The Knowledge Graph agent: ReAct over the ontology tools, schema read once per conversation."""
import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from agentic_solutions.agents.knowledge_graph_agent.graph import (
    EDGE_LABELS, LAYOUT, MAX_TOOL_ROUNDS, NO_TOOLS, SCHEMA_TOOL, build_graph)
from agentic_solutions.web.topology import graph_topology

pytestmark = pytest.mark.anyio


class FakeOntology:
    def __init__(self):
        self.calls = []

    async def call(self, tool, args):
        self.calls.append((tool, args))
        return {"classes": [], "properties": []} if tool == SCHEMA_TOOL else {"rows": []}


class RecordingModel:
    def __init__(self, replies):
        self.replies = list(replies)
        self.choices = []
        self._choice = None

    def bind_tools(self, tools, tool_choice=None, **_):
        bound = RecordingModel.__new__(RecordingModel)
        bound.__dict__ = self.__dict__.copy()
        bound._parent = self
        bound._choice = tool_choice
        return bound

    async def ainvoke(self, messages, config=None):
        parent = getattr(self, "_parent", self)
        parent.choices.append(self._choice)
        return parent.replies.pop(0)


def call(name, args=None, id_="c1"):
    return AIMessage("", tool_calls=[{"name": name, "args": args or {}, "id": id_}])


async def start(model, ontology=None):
    ontology = ontology or FakeOntology()
    g = build_graph(ontology=ontology, checkpointer=InMemorySaver(), llm_factory=lambda: model)
    cfg = {"configurable": {"thread_id": "t"}}
    await g.ainvoke({"messages": []}, cfg)
    return g, cfg, ontology


async def test_first_question_forces_describe_schema():
    model = RecordingModel([call(SCHEMA_TOOL), AIMessage("One."), call("query", {"sparql": "ASK {}"}, "c2"),
                            AIMessage("Two.")])
    g, cfg, onto = await start(model)
    await g.ainvoke(Command(resume="First?"), cfg)
    await g.ainvoke(Command(resume="Second?"), cfg)
    assert model.choices == [SCHEMA_TOOL, None, None, None]  # the schema is already in the thread
    assert [t for t, _ in onto.calls] == [SCHEMA_TOOL, "query"]


async def test_model_ignoring_forced_schema_still_reads_it():
    model = RecordingModel([AIMessage("I know already."), AIMessage("Answer.")])
    g, cfg, onto = await start(model)
    await g.ainvoke(Command(resume="Which units?"), cfg)
    assert [t for t, _ in onto.calls] == [SCHEMA_TOOL]
    ids = [c["id"] for m in (await g.aget_state(cfg)).values["messages"] if m.type == "ai" for c in m.tool_calls]
    assert ids[0].startswith("schema-")


async def test_round_cap():
    replies = [call(SCHEMA_TOOL)] + [call("query", {"sparql": "ASK {}"}, f"c{i}") for i in range(MAX_TOOL_ROUNDS - 1)]
    model = RecordingModel(replies + [AIMessage("Done.")])
    g, cfg, _ = await start(model)
    await g.ainvoke(Command(resume="Everything?"), cfg)
    assert model.choices[-1] == NO_TOOLS and len(model.choices) == MAX_TOOL_ROUNDS + 1


async def test_stop_and_empty_routing():
    g, cfg, _ = await start(RecordingModel([]))
    await g.ainvoke(Command(resume="  "), cfg)
    assert (await g.aget_state(cfg)).next == ("ask",)
    await g.ainvoke(Command(resume="stop"), cfg)
    assert (await g.aget_state(cfg)).next == ()


def test_edge_labels_cover_conditional_edges():
    t = graph_topology(build_graph(ontology=FakeOntology()))
    assert {(e["source"], e["target"]) for e in t["edges"] if e["conditional"]} == set(EDGE_LABELS)


def test_layout_places_every_node():
    nodes = {n["id"] for n in graph_topology(build_graph(ontology=FakeOntology()))["nodes"]}
    assert nodes == set(LAYOUT["positions"])


class FlakyOntology(FakeOntology):
    """Unavailable on the first schema read, then fine."""

    async def call(self, tool, args):
        self.calls.append((tool, args))
        if tool == SCHEMA_TOOL and len([t for t, _ in self.calls if t == SCHEMA_TOOL]) == 1:
            return "Error: the ontology is unavailable."
        return {"classes": [], "properties": []}


async def test_failed_schema_read_is_retried_next_question():  # review minor 8, raised
    model = RecordingModel([call(SCHEMA_TOOL), AIMessage("Unavailable."), call(SCHEMA_TOOL, id_="c2"),
                            AIMessage("Now fine.")])
    g, cfg, onto = await start(model, FlakyOntology())
    await g.ainvoke(Command(resume="First?"), cfg)
    await g.ainvoke(Command(resume="Second?"), cfg)
    assert model.choices[0] == SCHEMA_TOOL and model.choices[2] == SCHEMA_TOOL


def test_prompt_adds_labelled_judgement_after_the_graph_facts():
    from agentic_solutions.agents.knowledge_graph_agent.graph import SYSTEM_PROMPT
    assert "Do not use outside knowledge" not in SYSTEM_PROMPT
    assert "Assessment:" in SYSTEM_PROMPT and "Facts:" in SYSTEM_PROMPT
    assert SYSTEM_PROMPT.index("Facts:") < SYSTEM_PROMPT.index("Assessment:")
    assert "never state" in SYSTEM_PROMPT and "graph fact" in SYSTEM_PROMPT
