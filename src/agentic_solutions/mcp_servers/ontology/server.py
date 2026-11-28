"""The ontology as an MCP server: six generic, read-only tools over any Turtle ontology.

Each call first checks whether the file changed (and reloads it), then answers
from the stated graph or the OWL 2 RL inferred graph. Problems come back as MCP
tool errors with a plain message the model can act on. If the last reload hit a
parse error, results carry `ontology_status`, so the agent can say the answers
come from the last good version.
"""
from __future__ import annotations

import logging
from typing import Any

import anyio
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field, ValidationError

from .graph import OntologyStore

log = logging.getLogger(__name__)

INSTRUCTIONS = (
    "An OWL ontology with the facts a reasoner infers from it (OWL 2 RL). Read the schema first, "
    "then find, describe and query entities. Facts are marked stated or inferred; explain shows why an "
    "inferred fact holds. All tools are read-only."
)
READ_ONLY = ToolAnnotations(readOnlyHint=True)
INTERNAL_ERROR = "The ontology could not complete this request."


class OntologyServer(FastMCP):
    """FastMCP whose tool errors are plain: a ToolError keeps its message, a schema
    rejection keeps FastMCP's validation text, anything else is logged and generic."""

    async def call_tool(self, name: str, arguments: dict[str, Any]):
        try:
            return await super().call_tool(name, arguments)
        except ToolError as err:
            cause = err.__cause__
            if isinstance(cause, ToolError):
                raise ToolError(str(cause)) from cause
            if isinstance(cause, ValidationError):
                problems = "; ".join(f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}"
                                     for e in cause.errors())
                raise ToolError(f"Invalid arguments for {name}: {problems}.") from cause
            if cause is None:
                raise
            log.exception("ontology tool %s failed", name, exc_info=cause)
            raise ToolError(INTERNAL_ERROR) from cause


def build_server(store: OntologyStore, *, host: str = "127.0.0.1", port: int = 8767) -> FastMCP:
    server = OntologyServer("ontology", instructions=INSTRUCTIONS, host=host, port=port, stateless_http=True)

    async def run(fn, *args) -> Any:
        def call():
            store.refresh()
            if not store.available:
                raise ValueError(f"The ontology is unavailable: {store.status['error']}")
            return fn(*args)

        try:
            result = await anyio.to_thread.run_sync(call)
        except ValueError as err:
            raise ToolError(str(err)) from err
        degraded = store.status["error"] or store.status["reasoning"] != "owl2rl" or store.status["inconsistencies"]
        if degraded and isinstance(result, dict):
            result = {**result, "ontology_status": dict(store.status)}
        return result

    @server.tool(annotations=READ_ONLY)
    async def describe_schema() -> dict[str, Any]:
        """The ontology's classes and properties: names, labels, comments, domain and range, and
        characteristics (transitive, functional, inverse, sub-properties, property chains)."""
        return await run(store.schema)

    @server.tool(annotations=READ_ONLY)
    async def find_entities(
        text: str = Field(description="Part of an entity's name or label, any case."),
        limit: int = Field(20, description="How many to return, 1 to 50."),
    ) -> dict[str, Any]:
        """Individuals and classes whose name or label contains the text."""
        return await run(lambda: {"entities": store.find(text, limit)})

    @server.tool(annotations=READ_ONLY)
    async def describe_entity(
        entity: str = Field(description="A prefixed name, a full IRI or a label."),
    ) -> dict[str, Any]:
        """Everything known about one entity: its types and its outgoing and incoming facts,
        each marked inferred true or false."""
        return await run(store.describe, entity)

    @server.tool(annotations=READ_ONLY)
    async def query(
        sparql: str = Field(description="A SPARQL SELECT or ASK query. The file's own prefixes are predeclared."),
        inferred: bool = Field(True, description="Query the inferred graph (true) or only the stated facts (false)."),
    ) -> dict[str, Any]:
        """Run a read-only SPARQL SELECT or ASK query. At most 200 rows are returned."""
        return await run(store.query, sparql, inferred)

    @server.tool(annotations=READ_ONLY)
    async def explain(
        subject: str = Field(description="The fact's subject: a prefixed name, full IRI or label."),
        property: str = Field(description="The fact's property."),
        object: str = Field(description="The fact's object."),
    ) -> dict[str, Any]:
        """Whether a fact holds, whether it is stated or inferred, and for an inferred fact the
        chain of stated facts and the property axioms that make the reasoner infer it."""
        return await run(store.explain, subject, property, object)

    @server.tool(annotations=READ_ONLY)
    async def validate() -> dict[str, Any]:
        """Check the data against the ontology's SHACL shapes, if it has any."""
        return await run(store.validate)

    return server
