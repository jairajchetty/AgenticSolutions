"""An in-process MCP client the Studio's demos share.

`InProcessMcpClient(server)` keeps one in-memory MCP session to a FastMCP server
open for the app's lifetime (enter and exit it in the same task). `call` returns
the tool's result, or a string starting "Error:" when the tool failed or the
server could not be reached, so a model can read it and correct itself.
`UnavailableClient(message)` stands in when a server could not be opened.
"""
from __future__ import annotations

import json
from contextlib import AsyncExitStack
from datetime import timedelta
from typing import Any, Protocol

import anyio
from mcp import ClientSession
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session
from mcp.types import CallToolResult, TextContent

TIMEOUT_S = 30.0


class McpClient(Protocol):
    async def call(self, tool: str, args: dict) -> Any:
        """Call a tool. A tool error comes back as a str starting 'Error:'."""
        ...


def parse_result(result: CallToolResult) -> Any:
    text = next((c.text for c in result.content if isinstance(c, TextContent)), None)
    if result.isError:
        return f"Error: {text or 'the tool failed.'}"
    data = result.structuredContent
    if data is not None:
        return data["result"] if set(data) == {"result"} else data  # FastMCP wraps lists
    try:
        return json.loads(text) if text is not None else None
    except ValueError:
        return text


class InProcessMcpClient:
    """One in-memory MCP session to `server`. Enter and exit it in the same task."""

    def __init__(self, server: FastMCP, *, unavailable: str, timeout_s: float = TIMEOUT_S):
        self._server = server
        self.unavailable = unavailable
        self.timeout_s = timeout_s
        self._stack: AsyncExitStack | None = None
        self._session: ClientSession | None = None

    async def __aenter__(self):
        stack = AsyncExitStack()
        try:
            self._session = await stack.enter_async_context(create_connected_server_and_client_session(
                self._server._mcp_server, read_timeout_seconds=timedelta(seconds=self.timeout_s)))
        except BaseException:
            await stack.aclose()
            raise
        self._stack = stack
        return self

    async def __aexit__(self, *exc) -> None:
        stack, self._stack, self._session = self._stack, None, None
        if stack is not None:
            await stack.aclose()

    async def call(self, tool: str, args: dict) -> Any:
        if self._session is None:
            return self.unavailable
        try:
            with anyio.fail_after(self.timeout_s):
                return parse_result(await self._session.call_tool(tool, args))
        except Exception:
            return self.unavailable


class UnavailableClient:
    """Every call returns `message`: the demo says so, and the other demos keep working."""

    def __init__(self, message: str):
        self.message = message

    async def call(self, tool: str, args: dict) -> Any:
        return self.message
