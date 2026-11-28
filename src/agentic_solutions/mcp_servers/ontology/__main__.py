"""Run the ontology MCP server on its own.

    python -m agentic_solutions.mcp_servers.ontology           # streamable HTTP, 127.0.0.1:8767/mcp
    python -m agentic_solutions.mcp_servers.ontology --stdio   # stdio, for MCP Inspector or desktop clients

Settings come from the environment: ONTOLOGY_FILE, ONTOLOGY_HOST, ONTOLOGY_PORT.
"""
import argparse
import logging

from .config import OntologySettings, open_store
from .server import build_server


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m agentic_solutions.mcp_servers.ontology",
                                     description="Serve an OWL ontology, with its inferences, over MCP.")
    parser.add_argument("--stdio", action="store_true", help="serve over stdio instead of streamable HTTP")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    settings = OntologySettings()
    build_server(open_store(settings), host=settings.host, port=settings.port).run(
        transport="stdio" if args.stdio else "streamable-http")


if __name__ == "__main__":
    main()
