import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from agentic_solutions.web.app import create_app
from agentic_solutions.web.config import Settings
from fakes import FakeEmbedder, make_guard

TEST_ERP_SECRET = "test-erp-approval-secret"


@pytest.fixture(scope="session")
def library_index(tmp_path_factory):
    """The real text, indexed once per session with the fake embedder (no model download)."""
    from agentic_solutions.mcp_servers.library.index import LibraryIndex
    from agentic_solutions.mcp_servers.library.text import TEXT_PATH

    index = LibraryIndex.open(tmp_path_factory.mktemp("library"), TEXT_PATH.read_text(encoding="utf-8"),
                              FakeEmbedder())
    yield index
    index.close()


@pytest.fixture(scope="session")
def ontology_store():
    """The shipped ontology, loaded and reasoned over once per session."""
    from agentic_solutions.mcp_servers.ontology.config import DEFAULT_FILE
    from agentic_solutions.mcp_servers.ontology.graph import OntologyStore

    store = OntologyStore(DEFAULT_FILE)
    store.refresh()
    return store


@pytest.fixture(autouse=True)
def _shared_ontology(monkeypatch, ontology_store):
    """Every app in the tests reuses the session's ontology instead of reasoning again."""
    import agentic_solutions.web.app as app_module

    monkeypatch.setattr(app_module, "_open_ontology_store", lambda settings: ontology_store)


@pytest.fixture(autouse=True)
def _shared_library(monkeypatch, library_index):
    """Every app in the tests uses the shared index: none builds the real one."""
    import agentic_solutions.web.app as app_module

    monkeypatch.setattr(app_module, "_open_library_index", lambda settings, stack: library_index)


@pytest.fixture(autouse=True)
def _private_ledger(monkeypatch, tmp_path_factory):
    """No test touches the developer's ledger: an app built with the default ledger path gets a temp file."""
    import agentic_solutions.economy.wallet as wallet_mod
    from agentic_solutions.web.config import Settings as _Settings

    default, real = _Settings().x402_ledger_db, wallet_mod.Ledger
    temp = str(tmp_path_factory.mktemp("ledger") / "x402.sqlite")

    class TempLedger(real):
        def __init__(self, path: str):
            super().__init__(temp if path == default else path)

    monkeypatch.setattr(wallet_mod, "Ledger", TempLedger)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def app(tmp_path):
    # Every app test runs the in-process ERP, on its own database file.
    settings = Settings(session_secret="test-secret", offline_latency_scale=0, checkpoint_db=":memory:",
                        erp_db=str(tmp_path / "erp.sqlite"), erp_approval_secret=TEST_ERP_SECRET,
                        x402_ledger_db=str(tmp_path / "x402.sqlite"))
    return create_app(settings, checkpointer=InMemorySaver(), guard=make_guard())


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c
