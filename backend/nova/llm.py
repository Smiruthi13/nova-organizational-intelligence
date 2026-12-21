"""Provider-agnostic LLM client with credit budgeting, caching and usage tracking.

Talks to any OpenAI-compatible `/chat/completions` endpoint. Adaption Labs is the
default provider; Ollama / LM Studio / other gateways work with
NOVA_LLM_PROVIDER=openai and NOVA_LLM_BASE_URL.

Credit-saving measures:
* every response is cached by a hash of (model, messages, params);
* a hard budget stops calls before they would exceed NOVA_CREDIT_BUDGET;
* callers pass small `max_tokens` caps and compact prompts;
* all call sites have a non-LLM fallback, so the app works with no key at all.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import httpx

from .config import PROVIDERS, Settings, provider_api_key, provider_base_url, provider_default_model
from .db import Database

log = logging.getLogger("nova.llm")


class LLMUnavailable(RuntimeError):
    pass


class BudgetExceeded(LLMUnavailable):
    pass


@dataclass
class LLMResult:
    text: str
    data: Any = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost: float = 0.0
    cached: bool = False
    model: str = ""
    extra: dict = field(default_factory=dict)


Transport = Callable[[str, dict, dict, float], dict]


def _http_transport(url: str, headers: dict, body: dict, timeout: float) -> dict:
    with httpx.Client(timeout=timeout) as client:
        r = client.post(url, headers=headers, json=body)
        if r.status_code >= 400:
            # Do not echo request headers; response text is safe to show (truncated).
            raise LLMUnavailable(f"Provider returned HTTP {r.status_code}: {r.text[:300]}")
        return r.json()


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def parse_json(text: str) -> Any:
    """Tolerant JSON extraction: strips <think> blocks and code fences, then
    falls back to the outermost {...} span."""
    t = re.sub(r"(?is)<think>.*?</think>", "", text).strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t.strip())
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    start, end = t.find("{"), t.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(t[start:end + 1])
        except json.JSONDecodeError:
            pass
    raise ValueError("Model did not return valid JSON")


class LLMClient:
    def __init__(self, settings: Settings, db: Database, transport: Transport | None = None):
        self.settings = settings
        self.db = db
        self.transport = transport or _http_transport

    # ------------------------------------------------------------ accounting
    def spent(self) -> float:
        return float(self.db.scalar("SELECT COALESCE(SUM(cost),0) FROM llm_usage") or 0.0)

    def spent_today(self) -> float:
        today = self.db.now()[:10]
        return float(self.db.scalar("SELECT COALESCE(SUM(cost),0) FROM llm_usage WHERE created_at >= ?", (today,)) or 0.0)

    def remaining(self) -> float:
        return max(0.0, self.settings.credit_budget - self.spent())

    def available(self) -> bool:
        s = self.settings
        if not s.llm_enabled() or self.remaining() <= 0:
            return False
        return not (s.daily_credit_cap > 0 and self.spent_today() >= s.daily_credit_cap)

    def status(self) -> dict:
        s = self.settings
        rows = self.db.one("""SELECT COUNT(*) n, COALESCE(SUM(prompt_tokens),0) pt, COALESCE(SUM(completion_tokens),0) ct,
                              COALESCE(SUM(cached),0) hits, COALESCE(SUM(CASE WHEN ok=0 THEN 1 ELSE 0 END),0) errors
                              FROM llm_usage""") or {}
        return {
            **s.public(),
            "spent": round(self.spent(), 6),
            "spent_today": round(self.spent_today(), 6),
            "remaining": round(self.remaining(), 6),
            "calls": rows.get("n", 0),
            "prompt_tokens": rows.get("pt", 0),
            "completion_tokens": rows.get("ct", 0),
            "cache_hits": rows.get("hits", 0),
            "errors": rows.get("errors", 0),
            "available": self.available(),
        }

    def _price(self, pt: int, ct: int) -> float:
        pin, pout = self.settings.prices()
        return (pt * pin + ct * pout) / 1_000_000

    def _log(self, purpose: str, model: str, pt: int, ct: int, cost: float, source: str,
             cached: bool, ok: bool, error: str, latency: int) -> None:
        with self.db.tx() as c:
            c.execute("""INSERT INTO llm_usage(purpose, model, prompt_tokens, completion_tokens, cost, cost_source,
                         cached, ok, error, latency_ms) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                      (purpose, model, pt, ct, cost, source, int(cached), int(ok), error[:300], latency))

    # ------------------------------------------------------------ calls
    def complete(self, messages: list[dict], *, purpose: str, max_tokens: int = 600,
                 temperature: float = 0.1, json_mode: bool = False, use_cache: bool = True) -> LLMResult:
        s = self.settings
        if not s.llm_enabled():
            raise LLMUnavailable("No LLM provider configured")
        body: dict[str, Any] = {"model": s.llm_model, "messages": messages,
                                "max_tokens": max_tokens, "temperature": temperature}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        key = hashlib.sha256(json.dumps([s.llm_provider, s.llm_base_url, body], sort_keys=True).encode()).hexdigest()

        if use_cache:
            hit = self.db.scalar("SELECT response FROM llm_cache WHERE key=?", (key,))
            if hit:
                payload = json.loads(hit)
                self._log(purpose, s.llm_model, 0, 0, 0.0, "cache", True, True, "", 0)
                return self._result(payload, json_mode, cached=True)

        prompt_est = sum(estimate_tokens(m.get("content", "")) for m in messages)
        worst = self._price(prompt_est, max_tokens)
        if worst > 0 and self.spent() + worst > s.credit_budget:
            raise BudgetExceeded(f"Credit budget reached ({self.spent():.4f}/{s.credit_budget})")
        if worst > 0 and s.daily_credit_cap > 0 and self.spent_today() + worst > s.daily_credit_cap:
            raise BudgetExceeded(f"Daily AI credit cap reached ({s.daily_credit_cap}); NOVA continues in local mode until tomorrow")
        if PROVIDERS.get(s.llm_provider, {}).get("local") and self._local_thinks(s.llm_model):
            # Thinking-only local models (e.g. qwen3:4b) reason before answering and cannot switch
            # that off: keep the reasoning short and leave token room for the actual answer.
            body["reasoning_effort"] = s.ollama_reasoning_effort
            body["max_tokens"] = max_tokens + s.ollama_reasoning_tokens

        headers = {"Content-Type": "application/json"}
        if s.api_key:
            headers["Authorization"] = f"Bearer {s.api_key}"
        url = s.llm_base_url.rstrip("/") + "/chat/completions"
        t0 = time.perf_counter()
        try:
            payload = self.transport(url, headers, body, self._timeout())
            if json_mode and "choices" in payload and not payload["choices"]:
                raise LLMUnavailable("Empty choices")
        except httpx.HTTPError as e:
            self._log(purpose, s.llm_model, 0, 0, 0.0, "none", False, False, type(e).__name__, int((time.perf_counter() - t0) * 1000))
            raise LLMUnavailable(f"Network error contacting provider: {type(e).__name__}") from e
        except LLMUnavailable as e:
            # json_object unsupported by some backends: retry once without it
            if json_mode and "response_format" in str(e):
                body.pop("response_format", None)
                payload = self.transport(url, headers, body, self._timeout())
            else:
                self._log(purpose, s.llm_model, 0, 0, 0.0, "none", False, False, str(e), int((time.perf_counter() - t0) * 1000))
                raise
        latency = int((time.perf_counter() - t0) * 1000)

        usage = payload.get("usage") or {}
        content = self._content(payload)
        if not content.strip():
            finish = ((payload.get("choices") or [{}])[0] or {}).get("finish_reason", "")
            self._log(purpose, s.llm_model, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0),
                      0.0, "none", False, False, f"empty answer ({finish})", latency)
            raise LLMUnavailable("The model returned no answer" + (" (it ran out of tokens while reasoning)" if finish == "length" else ""))
        pt = int(usage.get("prompt_tokens") or usage.get("input_tokens") or prompt_est)
        ct = int(usage.get("completion_tokens") or usage.get("output_tokens") or estimate_tokens(content))
        if isinstance(usage.get("cost"), (int, float)):
            cost, source = float(usage["cost"]), "provider"
        else:
            cost, source = self._price(pt, ct), "estimate"
        self._log(purpose, payload.get("model") or s.llm_model, pt, ct, cost, source, False, True, "", latency)

        try:
            result = self._result(payload, json_mode, cached=False)
        except ValueError:
            # do not cache malformed output; caller decides on fallback
            raise
        result.prompt_tokens, result.completion_tokens, result.cost = pt, ct, cost
        if use_cache:
            with self.db.tx() as c:
                c.execute("""INSERT INTO llm_cache(key, response) VALUES (?,?)
                             ON CONFLICT(key) DO UPDATE SET response=excluded.response""", (key, json.dumps(payload)))
        return result

    def _timeout(self) -> float:
        # small local models on a CPU need far longer than a hosted API
        return max(self.settings.llm_timeout, 600.0) if PROVIDERS.get(self.settings.llm_provider, {}).get("local") else self.settings.llm_timeout

    _thinks_cache: dict = {}

    def _local_thinks(self, model: str) -> bool:
        """Asks Ollama (once per model) whether the model has the 'thinking' capability."""
        base = self.settings.llm_base_url.rstrip("/")
        key = (base, model)
        if key not in self._thinks_cache:
            try:
                root = base[:-3] if base.endswith("/v1") else base
                r = httpx.post(root + "/api/show", json={"model": model}, timeout=10)
                self._thinks_cache[key] = "thinking" in (r.json().get("capabilities") or [])
            except (httpx.HTTPError, ValueError):
                self._thinks_cache[key] = False
        return self._thinks_cache[key]

    @staticmethod
    def _content(payload: dict) -> str:
        if payload.get("choices"):
            msg = payload["choices"][0].get("message") or {}
            return msg.get("content") or ""
        # Responses-API shaped payloads
        for item in payload.get("output", []) or []:
            for part in item.get("content", []) or []:
                if part.get("type") == "output_text":
                    return part.get("text", "")
        return payload.get("output_text", "") or ""

    def _result(self, payload: dict, json_mode: bool, cached: bool) -> LLMResult:
        text = self._content(payload)
        text_clean = re.sub(r"(?is)<think>.*?</think>", "", text).strip()
        data = parse_json(text_clean) if json_mode else None
        return LLMResult(text=text_clean, data=data, cached=cached, model=payload.get("model", self.settings.llm_model))

    def ping(self, provider: str | None = None, model: str | None = None) -> dict:
        """Tiny connectivity test (~20 tokens, not cached) for the current or a given provider."""
        s = self.settings
        saved = (s.llm_provider, s.llm_model)
        try:
            if provider:
                if not s.provider_allowed(provider):
                    raise LLMUnavailable(f"Provider '{provider}' is not allowed on this server")
                s.llm_provider, s.llm_model = provider, model or provider_default_model(provider)
            if not s.llm_enabled():
                raise LLMUnavailable("Provider is not configured (missing key, URL or model)")
            r = self.complete([{"role": "user", "content": "Reply with the single word: ready"}],
                              purpose="ping", max_tokens=16 if s.llm_provider != "ollama" else 64, use_cache=False)
            return {"ok": True, "provider": s.llm_provider, "reply": r.text[:60], "model": r.model, "cost": r.cost,
                    "tokens": r.prompt_tokens + r.completion_tokens}
        finally:
            s.llm_provider, s.llm_model = saved

    def list_models(self, provider: str) -> list[str]:
        """Model ids offered by a provider (free metadata call; never spends credits)."""
        s = self.settings
        if not s.provider_allowed(provider) or provider == "none":
            return []
        base = provider_base_url(provider)
        if not base:
            return []
        headers = {}
        key = provider_api_key(provider)
        if key:
            headers["Authorization"] = f"Bearer {key}"
        try:
            with httpx.Client(timeout=10) as client:
                r = client.get(base.rstrip("/") + "/models", headers=headers)
                r.raise_for_status()
                data = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise LLMUnavailable(f"Could not list models: {type(e).__name__}") from e
        items = data.get("data", data.get("models", [])) if isinstance(data, dict) else data
        ids = [str(m.get("id") or m.get("name")) for m in items if isinstance(m, dict) and (m.get("id") or m.get("name"))]
        return sorted(set(ids))
