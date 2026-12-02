"""Run the travel MCP server on its own.

    python -m agentic_solutions.mcp_servers.travel           # streamable HTTP, 127.0.0.1:8768/mcp
    python -m agentic_solutions.mcp_servers.travel --stdio   # stdio, for MCP Inspector or desktop clients

Settings come from the environment: TRAVEL_HOST, TRAVEL_PORT.
"""
import argparse
import logging

from .config import TravelSettings
from .server import build_server
from .store import TravelStore


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m agentic_solutions.mcp_servers.travel",
                                     description="Serve Cape Town travel data over MCP.")
    parser.add_argument("--stdio", action="store_true", help="serve over stdio instead of streamable HTTP")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    settings = TravelSettings()
    build_server(TravelStore(), host=settings.host, port=settings.port).run(
        transport="stdio" if args.stdio else "streamable-http")


if __name__ == "__main__":
    main()
