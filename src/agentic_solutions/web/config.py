"""Web app settings, read once from the environment (spec §10).

Only the settings milestone 1 and the approval demo need live here; Live
mode, budgets and the proxy settings arrive in later milestones.
"""
import os
import secrets
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    checkpoint_db: str = "./data/checkpoints.sqlite"
    worker_threads: int = 128
    # A random secret per start is fine for development: restarting just
    # invalidates the cookies. Production must set SESSION_SECRET.
    session_secret: str = field(default_factory=lambda: secrets.token_hex(32))
    offline_latency_scale: float = 1.0  # builder setting: 0 disables scripted delays
    max_input_chars: int = 2000  # longest message a run accepts (422 above it)
    # The approval demo's ERP (Approval spec §6, plan ruling 3). With no URL the
    # app runs the ERP server in-process; with one it connects over HTTP and
    # needs the secret that server was started with.
    erp_mcp_url: str | None = None
    erp_approval_secret: str | None = None  # None (in-process only): random per start
    erp_auto_approve_limit_zar: float = 5000
    erp_db: str = "./data/erp.sqlite"
    erp_tenant_ttl_hours: float = 168
    library_dir: str = "./data/library"  # the RAG demo's Qdrant index and embedding models
    ontology_file: str | None = None  # the Knowledge Graph demo's Turtle file; None: the shipped one
    # The paid research demo (x402, test USDC on Base Sepolia). The key is never shown: repr=False.
    x402_wallet_private_key: str | None = field(default=None, repr=False)
    x402_wallet_address: str | None = None
    x402_rpc_url: str = "https://sepolia.base.org"
    x402_sec_url: str = "https://api.stablecoingateways.com/v1/sec/company-facts"
    x402_ledger_db: str = "./data/x402.sqlite"
    x402_max_per_call_usd: float = 0.01
    x402_max_per_chat_usd: float = 0.05
    x402_max_per_day_usd: float = 1.00  # per UTC day, all users
    # Where the server listens (also read by ``python -m agentic_solutions.web``).
    host: str = "127.0.0.1"
    port: int = 8000
    # Model menu (model picker spec §3). STUDIO_MODELS is a JSON array that
    # replaces the default entries; the OpenRouter site URL and app title are
    # sent as HTTP-Referer and X-Title only when set.
    openrouter_zdr: bool = False
    studio_models: str | None = None
    openrouter_site_url: str | None = None
    openrouter_app_title: str | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        return cls(
            checkpoint_db=env.get("CHECKPOINT_DB", cls.checkpoint_db),
            worker_threads=int(env.get("WORKER_THREADS", cls.worker_threads)),
            session_secret=env.get("SESSION_SECRET") or secrets.token_hex(32),
            offline_latency_scale=float(env.get("OFFLINE_LATENCY_SCALE", cls.offline_latency_scale)),
            max_input_chars=int(env.get("MAX_INPUT_CHARS", cls.max_input_chars)),
            erp_mcp_url=env.get("ERP_MCP_URL") or None,
            erp_approval_secret=env.get("ERP_APPROVAL_SECRET") or None,
            erp_auto_approve_limit_zar=float(
                env.get("ERP_AUTO_APPROVE_LIMIT_ZAR") or cls.erp_auto_approve_limit_zar),
            erp_db=env.get("ERP_DB") or cls.erp_db,
            erp_tenant_ttl_hours=float(env.get("ERP_TENANT_TTL_HOURS") or cls.erp_tenant_ttl_hours),
            library_dir=env.get("LIBRARY_DIR") or cls.library_dir,
            ontology_file=env.get("ONTOLOGY_FILE") or None,
            x402_wallet_private_key=env.get("X402_WALLET_PRIVATE_KEY") or None,
            x402_wallet_address=env.get("X402_WALLET_ADDRESS") or None,
            x402_rpc_url=env.get("X402_RPC_URL") or cls.x402_rpc_url,
            x402_sec_url=env.get("X402_SEC_URL") or cls.x402_sec_url,
            x402_ledger_db=env.get("X402_LEDGER_DB") or cls.x402_ledger_db,
            x402_max_per_call_usd=float(env.get("X402_MAX_PER_CALL_USD") or cls.x402_max_per_call_usd),
            x402_max_per_chat_usd=float(env.get("X402_MAX_PER_CHAT_USD") or cls.x402_max_per_chat_usd),
            x402_max_per_day_usd=float(env.get("X402_MAX_PER_DAY_USD") or cls.x402_max_per_day_usd),
            host=env.get("HOST") or cls.host,
            port=int(env.get("PORT") or cls.port),
            openrouter_zdr=(env.get("OPENROUTER_ZDR") or "").strip().lower() in ("1", "true", "yes"),
            studio_models=env.get("STUDIO_MODELS") or None,
            openrouter_site_url=env.get("OPENROUTER_SITE_URL") or None,
            openrouter_app_title=env.get("OPENROUTER_APP_TITLE") or None,
        )
