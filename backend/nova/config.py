"""Runtime configuration.

Values come from environment variables, optionally loaded from a local `.env`
file at the project root. Secrets (API keys) are only ever read here and are
never returned by any API endpoint or written to logs.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader: KEY=VALUE lines, '#' comments, optional quotes.
    Existing environment variables win over the file."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv(ROOT / ".env")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


# Credits per 1M tokens (input, output) as published by Adaption.
# Used to estimate spend when the provider does not report a cost.
ADAPTION_PRICES: dict[str, tuple[float, float]] = {
    "gemma-4-26b-a4b-it": (0.077, 0.26),
    "qwen4-35b-a3b": (0.06, 0.36),
    "gemma-4-31b-it": (0.09, 0.34),
    "glm-5.3-flash": (0.15, 0.50),
    "nemotron-SEA-LION-v4.8-120b-a12b": (0.08, 0.45),
    "deepseek-v4.1-flash-1017": (0.30, 1.20),
    "qwen3.5-397b": (0.55, 3.50),
    "qwen-SEA-LION-v5-397b-a17b-plus": (0.55, 3.50),
    "glm-5.2": (1.40, 4.40),
}


def _bool(name: str, default: bool) -> bool:
    v = _env(name)
    return default if not v else v.lower() in ("1", "on", "true", "yes")


IS_PRODUCTION = _env("NOVA_ENV", "development").lower() == "production"

# Generative-AI providers. Base URLs and keys come only from the environment: the UI can
# switch between configured providers but can never point the server at an arbitrary URL.
PROVIDERS: dict[str, dict] = {
    "adaption": {"label": "Adaption (cloud)", "base_env": "ADAPTION_BASE_URL",
                 "base_default": "https://api.prod.adaptionlabs.ai/api/v1", "key_env": "ADAPTION_API_KEY",
                 "model_env": "ADAPTION_MODEL", "model_default": "qwen4-35b-a3b", "local": False, "needs_key": True},
    "ollama": {"label": "Ollama (local)", "base_env": "OLLAMA_BASE_URL", "base_default": "http://localhost:11434/v1",
               "key_env": "", "model_env": "OLLAMA_MODEL", "model_default": "qwen3:4b", "local": True, "needs_key": False},
    "openai": {"label": "OpenAI-compatible", "base_env": "NOVA_LLM_BASE_URL", "base_default": "", "key_env": "NOVA_LLM_API_KEY",
               "model_env": "NOVA_LLM_MODEL", "model_default": "", "local": False, "needs_key": False},
    "none": {"label": "Off (local extractive mode)", "base_env": "", "base_default": "", "key_env": "", "model_env": "",
             "model_default": "", "local": False, "needs_key": False},
}


def provider_base_url(provider: str) -> str:
    p = PROVIDERS.get(provider, PROVIDERS["none"])
    return (_env(p["base_env"]) if p["base_env"] else "") or p["base_default"]


def provider_default_model(provider: str) -> str:
    p = PROVIDERS.get(provider, PROVIDERS["none"])
    return (_env(p["model_env"]) if p["model_env"] else "") or p["model_default"]


def provider_api_key(provider: str) -> str:
    p = PROVIDERS.get(provider, PROVIDERS["none"])
    return _env(p["key_env"]) if p["key_env"] else ""


@dataclass
class Settings:
    env: str = field(default_factory=lambda: "production" if IS_PRODUCTION else "development")
    data_dir: Path = field(default_factory=lambda: Path(_env("NOVA_DATA_DIR") or ROOT / "data"))
    # PostgreSQL (e.g. Supabase) in production; empty -> local SQLite file in data_dir
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL"))
    db_schema: str = field(default_factory=lambda: _env("NOVA_DB_SCHEMA"))
    # Generative AI: adaption | ollama | openai | none
    llm_provider: str = field(default_factory=lambda: _env("NOVA_LLM_PROVIDER", "adaption").lower())
    llm_model: str = ""
    llm_timeout: float = field(default_factory=lambda: _float("NOVA_LLM_TIMEOUT", 60.0))
    allow_local_llm: bool = field(default_factory=lambda: _bool("NOVA_ALLOW_LOCAL_LLM", not IS_PRODUCTION))
    # Thinking-only local models (qwen3:4b): short reasoning plus token headroom for the answer
    ollama_reasoning_effort: str = field(default_factory=lambda: _env("OLLAMA_REASONING_EFFORT", "low"))
    ollama_reasoning_tokens: int = field(default_factory=lambda: int(_float("OLLAMA_REASONING_TOKENS", 2048)))
    # Spend control (credits). Calls are refused once the budget is reached.
    credit_budget: float = field(default_factory=lambda: _float("NOVA_CREDIT_BUDGET", 125.0))
    daily_credit_cap: float = field(default_factory=lambda: _float("NOVA_DAILY_CREDIT_CAP", 2.0 if IS_PRODUCTION else 0.0))
    price_in: float = field(default_factory=lambda: _float("NOVA_PRICE_IN", -1))
    price_out: float = field(default_factory=lambda: _float("NOVA_PRICE_OUT", -1))
    # Use the LLM during ingestion to extract knowledge units (one call per document)
    llm_extraction: bool = field(default_factory=lambda: _bool("NOVA_LLM_EXTRACTION", True))
    # Embedding backend: "auto" (fastembed if available), "fastembed" or "hashing"
    embedder: str = field(default_factory=lambda: _env("NOVA_EMBEDDER", "auto").lower())
    embed_model: str = field(default_factory=lambda: _env("NOVA_EMBED_MODEL", "BAAI/bge-small-en-v1.5"))
    # shared across data directories so the model is downloaded only once
    model_dir: Path = field(default_factory=lambda: Path(_env("NOVA_MODEL_DIR") or ROOT / "data" / "models"))
    # Original-file storage: "db" (inside the database) or "supabase" (Supabase Storage bucket)
    storage: str = field(default_factory=lambda: _env("NOVA_STORAGE", "db").lower())
    supabase_url: str = field(default_factory=lambda: _env("SUPABASE_URL").rstrip("/"))
    supabase_bucket: str = field(default_factory=lambda: _env("SUPABASE_BUCKET", "nova-documents"))
    # Public-demo protections
    max_upload_mb: float = field(default_factory=lambda: _float("NOVA_MAX_UPLOAD_MB", 5 if IS_PRODUCTION else 20))
    max_files_per_upload: int = field(default_factory=lambda: int(_float("NOVA_MAX_FILES_PER_UPLOAD", 10)))
    ai_rate_per_hour: int = field(default_factory=lambda: int(_float("NOVA_AI_RATE_PER_HOUR", 40 if IS_PRODUCTION else 0)))
    upload_rate_per_hour: int = field(default_factory=lambda: int(_float("NOVA_UPLOAD_RATE_PER_HOUR", 20 if IS_PRODUCTION else 0)))
    autoseed: bool = field(default_factory=lambda: _bool("NOVA_AUTOSEED", IS_PRODUCTION))
    enable_docs: bool = field(default_factory=lambda: _bool("NOVA_ENABLE_DOCS", not IS_PRODUCTION))

    def __post_init__(self):
        if self.llm_provider not in PROVIDERS:
            self.llm_provider = "none"
        if not self.llm_model:
            self.llm_model = provider_default_model(self.llm_provider)

    # ---- secrets: read lazily so they never sit in a serialisable object
    @property
    def api_key(self) -> str:
        return provider_api_key(self.llm_provider)

    @property
    def admin_token(self) -> str:
        return _env("NOVA_ADMIN_TOKEN")

    @property
    def supabase_service_key(self) -> str:
        return _env("SUPABASE_SERVICE_KEY")

    # ---- derived
    @property
    def production(self) -> bool:
        return self.env == "production"

    @property
    def llm_base_url(self) -> str:
        return provider_base_url(self.llm_provider)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "nova.db"

    def provider_allowed(self, provider: str) -> bool:
        if provider not in PROVIDERS:
            return False
        return not PROVIDERS[provider]["local"] or self.allow_local_llm

    def prices(self) -> tuple[float, float]:
        if self.price_in >= 0 and self.price_out >= 0 and self.llm_provider == "openai":
            return self.price_in, self.price_out
        if self.llm_provider == "adaption":
            return ADAPTION_PRICES.get(self.llm_model, (0.6, 3.5))
        return 0.0, 0.0

    def llm_enabled(self) -> bool:
        p = PROVIDERS.get(self.llm_provider)
        if not p or self.llm_provider == "none" or not self.provider_allowed(self.llm_provider):
            return False
        if p["needs_key"] and not self.api_key:
            return False
        return bool(self.llm_base_url and self.llm_model)

    def providers(self) -> list[dict]:
        out = []
        for name, p in PROVIDERS.items():
            if not self.provider_allowed(name):
                continue
            configured = name == "none" or (bool(provider_base_url(name)) and (not p["needs_key"] or bool(provider_api_key(name))))
            out.append({"id": name, "label": p["label"], "local": p["local"], "configured": configured,
                        "default_model": provider_default_model(name), "needs_key": p["needs_key"],
                        "key_configured": bool(provider_api_key(name)) if p["key_env"] else None})
        return out

    def public(self) -> dict:
        """Safe-to-display view. Never includes keys or tokens."""
        pin, pout = self.prices()
        local = PROVIDERS.get(self.llm_provider, {}).get("local", False)
        return {
            "env": self.env,
            "llm_provider": self.llm_provider,
            "llm_base_url": self.llm_base_url if (local or not self.production) else "",
            "llm_model": self.llm_model,
            "api_key_configured": bool(self.api_key),
            "llm_enabled": self.llm_enabled(),
            "providers": self.providers(),
            "credit_budget": self.credit_budget,
            "daily_credit_cap": self.daily_credit_cap,
            "price_per_million": {"input": pin, "output": pout},
            "llm_extraction": self.llm_extraction,
            "embedder": self.embedder,
            "storage": self.storage,
            "max_upload_mb": self.max_upload_mb,
            "admin_required": bool(self.production or self.admin_token),
            "admin_configured": bool(self.admin_token),
        }


settings = Settings()
