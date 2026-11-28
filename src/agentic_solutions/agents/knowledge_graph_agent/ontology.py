"""The model's tools for the ontology MCP server: six generic, read-only tools.

Each wraps one MCP tool. Results reach the model as compact JSON; a tool error
reaches it as text starting "Error:", so it can correct itself. Nothing here
names any particular ontology.
"""
from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from agentic_solutions.common.mcp_client import McpClient

UNAVAILABLE = "Error: the ontology is unavailable."


class NoArgs(BaseModel):
    pass


class FindArgs(BaseModel):
    text: str = Field(description="Part of an entity's name or label, any case.")
    limit: int = Field(20, description="How many to return, 1 to 50.")


class EntityArgs(BaseModel):
    entity: str = Field(description="A prefixed name (as describe_schema shows them), a full IRI or a label.")


class QueryArgs(BaseModel):
    sparql: str = Field(description="A SPARQL SELECT or ASK query. The ontology's prefixes are predeclared.")
    inferred: bool = Field(True, description="true: include facts the reasoner inferred; false: stated facts only.")


class ExplainArgs(BaseModel):
    subject: str = Field(description="The fact's subject.")
    property: str = Field(description="The fact's property.")
    object: str = Field(description="The fact's object.")


ONTOLOGY_TOOLS = {
    "describe_schema": (NoArgs, "Read the ontology's schema: its classes and properties, with labels, "
                                "comments, domain and range, and characteristics such as transitive, inverse, "
                                "sub-properties and property chains. Use it to learn which properties express "
                                "what the question asks about."),
    "find_entities": (FindArgs, "Find individuals and classes whose name or label contains some text."),
    "describe_entity": (EntityArgs, "Everything known about one entity: its types and its outgoing and incoming "
                                    "facts, each marked inferred true (derived by the reasoner) or false (stated)."),
    "query": (QueryArgs, "Run a read-only SPARQL SELECT or ASK query over the ontology, including the facts the "
                         "reasoner inferred. At most 200 rows."),
    "explain": (ExplainArgs, "Explain a fact: whether it holds, whether it is stated or inferred, and for an inferred "
                             "fact the stated facts and property axioms that lead to it."),
    "validate": (NoArgs, "Check the data against the ontology's SHACL shapes and list any violations."),
}


def _tool(client: McpClient, name: str, schema: type[BaseModel], description: str) -> BaseTool:
    async def run(**kwargs: Any) -> str:
        result = await client.call(name, kwargs)
        return result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, separators=(",", ":"))

    return StructuredTool.from_function(coroutine=run, name=name, description=description, args_schema=schema)


def ontology_tools(client: McpClient) -> list[BaseTool]:
    return [_tool(client, name, schema, description) for name, (schema, description) in ONTOLOGY_TOOLS.items()]
