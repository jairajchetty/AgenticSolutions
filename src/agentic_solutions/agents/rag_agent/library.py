"""The Studio's side of the library: an in-process MCP client and the model's tools.

`InProcessLibraryClient` keeps one in-memory MCP session to the library server
open for the app's lifetime, like the ERP's in-process client. `library_tools`
wraps `search_book` and `read_passage` for the model; a tool error reaches the
model as text starting "Error:", so it can correct itself.
"""
from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field

from agentic_solutions.common.mcp_client import TIMEOUT_S, InProcessMcpClient, McpClient, UnavailableClient

UNAVAILABLE = "Error: the library is unavailable."
LibraryClient = McpClient


class InProcessLibraryClient(InProcessMcpClient):
    """The shared in-process MCP client, for the library server."""

    def __init__(self, server: FastMCP, *, timeout_s: float = TIMEOUT_S):
        super().__init__(server, unavailable=UNAVAILABLE, timeout_s=timeout_s)


class UnavailableLibrary(UnavailableClient):
    """The client the Studio uses when the library could not open (no network for the first
    model download, say): every call says so, and the other demos keep working."""

    def __init__(self):
        super().__init__(UNAVAILABLE)


class SearchArgs(BaseModel):
    query: str = Field(description="What to look for: a question, a phrase, a name or a theme.")
    limit: int = Field(5, description="How many passages to return, 1 to 10.")
    book: str | None = Field(None, description="Only search one Book, I to XII.")


class ReadArgs(BaseModel):
    book: str = Field(description="The Book, I to XII.")
    start_line: int = Field(description="First line to read, from 1.")
    end_line: int = Field(description="Last line to read. At most 80 lines are returned.")


SEARCH_DESCRIPTION = (
    "Search the text of Paradise Lost. Returns the passages that best match the query, by meaning "
    "and by exact words, each with its Book, start_line, end_line and text. Line numbers follow this edition."
)
READ_DESCRIPTION = (
    "Read lines of one Book of Paradise Lost by line number, to see around a passage or reach a known "
    "place such as the end of Book XII. At most 80 lines. Line numbers follow this edition."
)


def _tool(client: LibraryClient, name: str, schema: type[BaseModel], description: str) -> BaseTool:
    async def run(**kwargs: Any) -> str:
        result = await client.call(name, {k: v for k, v in kwargs.items() if v is not None})
        return result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, separators=(",", ":"))

    return StructuredTool.from_function(coroutine=run, name=name, description=description, args_schema=schema)


def library_tools(client: LibraryClient) -> list[BaseTool]:
    return [_tool(client, "search_book", SearchArgs, SEARCH_DESCRIPTION),
            _tool(client, "read_passage", ReadArgs, READ_DESCRIPTION)]
