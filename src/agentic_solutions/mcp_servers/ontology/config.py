"""Where the ontology file is, and how to open it."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .graph import OntologyStore

DEFAULT_FILE = Path(__file__).with_name("ontologies") / "enterprise.ttl"


@dataclass(frozen=True)
class OntologySettings:
    file: Path = field(default_factory=lambda: Path(os.environ.get("ONTOLOGY_FILE") or DEFAULT_FILE))
    host: str = field(default_factory=lambda: os.environ.get("ONTOLOGY_HOST") or "127.0.0.1")
    port: int = field(default_factory=lambda: int(os.environ.get("ONTOLOGY_PORT") or 8767))


def open_store(settings: OntologySettings) -> OntologyStore:
    """Load the ontology now; edits to the file are picked up on later tool calls."""
    store = OntologyStore(settings.file)
    store.refresh()
    return store
