"""Where the travel MCP server listens."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class TravelSettings:
    host: str = field(default_factory=lambda: os.environ.get("TRAVEL_HOST") or "127.0.0.1")
    port: int = field(default_factory=lambda: int(os.environ.get("TRAVEL_PORT") or 8768))
