"""Knowledge Graph: a ReAct agent that answers from an OWL ontology, through the ontology MCP server.

    START -> ask --(question)--> agent --(discover / query)--> tools -> agent
              ^  --(stop)--> END   \\--(answer)--> ask
              +--(empty)--+

The ontology server runs a reasoner (OWL 2 RL), so the graph holds both the
facts stated in the file and the facts they imply. The agent never reads the
ontology itself: it learns the schema from `describe_schema`, maps the question
to the ontology's own properties, then finds, describes, queries and explains.
Nothing here names any particular ontology, so the file can change completely.

The first question of a conversation always starts with the schema: round 0 is
bound to `describe_schema` until the thread has its result, and a model that
answers instead gets the schema read for it.
"""
from __future__ import annotations

from typing import Annotated, Literal, TypedDict
from uuid import uuid4

from langchain_core.messages import AIMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from langgraph.types import Command

from agentic_solutions.agents.chat_agent.graph import STOP_WORD
from agentic_solutions.agents.interrupt_chat_agent.graph import ask as ask_for_text
from agentic_solutions.common.llm import LLMFactory, declined_or, get_llm
from agentic_solutions.common.mcp_client import McpClient

from .ontology import ontology_tools

MAX_TOOL_ROUNDS = 8
SCHEMA_TOOL = "describe_schema"
# Anthropic's form; ChatAnthropic turns the bare string "none" into "force a tool named none".
NO_TOOLS = {"type": "none"}
STEP_LIMIT = "I've reached the step limit for this question. Here is what the ontology showed."

SYSTEM_PROMPT = "\n".join((
    "You answer questions about an organisation's IT estate. The knowledge graph, reached through the ontology "
    "tools, is the only source of facts about this organisation. You may add general engineering judgement "
    "to interpret those facts, but never state something as a graph fact unless a tool returned it.",
    "Start from describe_schema to learn which classes and properties exist and what they mean: read their "
    "labels, comments and characteristics (transitive, inverse, sub-properties, property chains). Map the "
    "question's words to those properties, then use find_entities, describe_entity or query to get the facts.",
    "The graph includes facts a reasoner inferred. When an answer rests on an inferred fact, say so, and use "
    "explain to show why it holds.",
    "If the ontology has no class or property for what was asked, say that the ontology doesn't model it, "
    "name the closest things it does model, and answer at that level.",
    "Answer simply and concisely, in two or three plain sentences that join what the graph shows with your "
    'judgement. Then list the facts you used under the heading "Facts:", one per line, as: - subject property '
    'object, adding "(inferred)" to inferred ones. Use the names exactly as the tools returned them.',
    'When judgement helps, finish with the heading "Assessment:" and one to three short points. Start with how '
    "this kind of change or failure usually behaves in practice, for example whether it typically breaks "
    "anything, then say what to check. These are general guidance, not facts from the graph: never present "
    "them as graph facts, and leave them out when the graph answers the question fully.",
))

# What the Studio draws on each conditional edge: (short label, full rule).
EDGE_LABELS = {
    ("ask", "__end__"): ("stop", 'You typed "stop": the conversation ends.'),
    ("ask", "ask"): ("empty", "Empty message: wait for the next one."),
    ("ask", "agent"): ("question", "Any other message goes to the agent."),
    ("agent", "tools"): ("discover / query",
                         f"The model called an ontology tool ({MAX_TOOL_ROUNDS} rounds per question at most). "
                         "The first call of a conversation is always describe_schema."),
    ("agent", "ask"): ("answer", "The model answered from the ontology, or said it doesn't model the question."),
}

# Fixed positions, as for Approval and RAG: the paired edges curve apart so their
# labels and run counts stay readable.
LAYOUT = {
    "positions": {
        "__start__": (300, 0), "ask": (300, 110), "__end__": (560, 110),
        "agent": (300, 300), "tools": (600, 300),
    },
    "bends": {
        ("ask", "agent"): 70, ("agent", "ask"): 70,
        ("agent", "tools"): 34, ("tools", "agent"): 34,
    },
}


class State(TypedDict):
    messages: Annotated[list, add_messages]
    tool_rounds: int


def _question(state: State) -> str:
    for message in reversed(state["messages"]):
        if message.type == "human":
            return message.content if isinstance(message.content, str) else str(message.content)
    return ""


def _has_schema(state: State) -> bool:
    """Whether the thread holds a schema the model can use (a failed read does not count)."""
    return any(m.type == "tool" and getattr(m, "name", None) == SCHEMA_TOOL
               and not str(m.content).startswith("Error") for m in state["messages"])


def build_graph(*, ontology: McpClient, checkpointer=None, llm_factory: LLMFactory | None = None):
    """Wire the Knowledge Graph agent. `ontology` is the MCP client for the ontology server."""
    tools = ontology_tools(ontology)

    def ask(state: State) -> Command[Literal["agent", "ask", "__end__"]]:
        """Wait for the visitor's next question (the reused interrupt `ask`)."""
        update = ask_for_text(state)
        text = str(update["messages"][0][1]).strip()
        if not text:
            return Command(goto="ask")
        if text.lower() == STOP_WORD:
            return Command(goto=END, update={**update, "tool_rounds": 0})
        return Command(goto="agent", update={**update, "tool_rounds": 0})

    async def agent(state: State, config: RunnableConfig) -> Command[Literal["tools", "ask"]]:
        rounds = state.get("tool_rounds", 0)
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
        if rounds >= MAX_TOOL_ROUNDS and calls:
            # Defence in depth: a model that ignores tool_choice still cannot pass the cap.
            reply = AIMessage(reply.text.strip() or STEP_LIMIT)
            calls = []
        if must_read_schema and not any(c["name"] == SCHEMA_TOOL for c in calls):
            # A model that ignored the forced choice: read the schema for it, and drop its reply.
            reply = AIMessage("", tool_calls=[{"name": SCHEMA_TOOL, "args": {}, "id": f"schema-{uuid4().hex[:12]}"}])
            calls = reply.tool_calls
        if calls:
            return Command(goto="tools", update={"messages": [reply], "tool_rounds": rounds + 1})
        return Command(goto="ask", update={"messages": [reply]})

    builder = StateGraph(State)
    builder.add_node("ask", ask)
    builder.add_node("agent", agent)
    builder.add_node("tools", ToolNode(tools))
    builder.add_edge(START, "ask")
    builder.add_edge("tools", "agent")
    return builder.compile(checkpointer=checkpointer)
