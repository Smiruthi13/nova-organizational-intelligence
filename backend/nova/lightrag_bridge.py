"""Optional HKUDS LightRAG integration (experimental, off by default).

LightRAG builds an LLM-extracted entity/relation graph over the same sources NOVA stores and
retrieves with graph + vector search. NOVA keeps full control of what reaches a user:

* **Credits:** every LightRAG model call goes through ``LLMClient.complete()``, so the global
  budget, daily cap, response cache and usage log apply. A per-bridge ``max_credits`` cap stops
  a runaway index build on top of that.
* **Embeddings:** NOVA's local embedder (free) is reused; no remote embedding calls.
* **Citations:** only verbatim *chunks* are used, mapped back to NOVA source ids. LightRAG's
  LLM-written entity/relation descriptions are never shown or cited.
* **Access:** results are filtered through ``retrieval.eligible_sources`` (persona visibility,
  as-of date, superseded versions) after retrieval, exactly like NOVA's own search.

The custom knowledge graph and the six discovery signals are untouched; this module only adds
an alternative ranking that can be benchmarked (scripts/bench_lightrag.py) or fused in.

Requires ``pip install -r requirements-lightrag.txt``; NOVA runs normally without it.
"""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .llm import BudgetExceeded
from .retrieval import Scope, eligible_sources

SOURCE_PREFIX = "nova-source-"


def available() -> bool:
    try:
        import lightrag  # noqa: F401
    except ImportError:
        return False
    return True


@dataclass
class BridgeStats:
    llm_calls: int = 0
    cached_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    credits: float = 0.0
    llm_seconds: float = 0.0
    by_purpose: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"llm_calls": self.llm_calls, "cached_calls": self.cached_calls, "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens, "credits": round(self.credits, 6),
                "llm_seconds": round(self.llm_seconds, 1), "by_purpose": self.by_purpose}


class LightRAGBridge:
    def __init__(self, nova, working_dir: Path, *, max_credits: float = 0.5, max_async: int = 2,
                 gleaning: int | None = None, storage: dict | None = None, extract_max_tokens: int = 6000):
        if not available():
            raise RuntimeError("LightRAG is not installed (pip install -r requirements-lightrag.txt)")
        self.nova = nova
        self.working_dir = Path(working_dir)
        self.working_dir.mkdir(parents=True, exist_ok=True)
        self.max_credits = max_credits
        self.max_async = max_async
        self.gleaning = gleaning
        self.storage = storage or {}  # e.g. {"kv_storage": "PGKVStorage", ...} for PostgreSQL backends
        self.extract_max_tokens = extract_max_tokens  # reasoning models spend part of the output budget thinking
        self.stats = BridgeStats()
        self.rag = None

    # ------------------------------------------------------------------ model hooks
    async def _llm(self, prompt, system_prompt=None, history_messages=None, keyword_extraction=False, **kwargs) -> str:
        if self.stats.credits >= self.max_credits:
            raise BudgetExceeded(f"LightRAG credit cap reached ({self.max_credits})")
        msgs = [{"role": "system", "content": system_prompt}] if system_prompt else []
        msgs += list(history_messages or []) + [{"role": "user", "content": prompt}]
        keywords = keyword_extraction or "high_level_keywords" in f"{system_prompt or ''} {prompt}"
        purpose = "lightrag_keywords" if keywords else "lightrag_extract"
        t0 = time.perf_counter()
        res = await asyncio.to_thread(self.nova.llm.complete, msgs, purpose=purpose,
                                      max_tokens=1500 if keywords else getattr(self, "extract_max_tokens", 6000),
                                      temperature=0.0)
        s = self.stats
        s.llm_seconds += time.perf_counter() - t0
        s.llm_calls += 1
        s.cached_calls += int(res.cached)
        s.prompt_tokens += res.prompt_tokens
        s.completion_tokens += res.completion_tokens
        s.credits += res.cost
        p = s.by_purpose.setdefault(purpose, {"calls": 0, "credits": 0.0})
        p["calls"] += 1
        p["credits"] = round(p["credits"] + res.cost, 6)
        return res.text

    async def _embed(self, texts, **_kw) -> np.ndarray:
        return np.asarray(await asyncio.to_thread(self.nova.embedder.embed, list(texts)), dtype=np.float32)

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> "LightRAGBridge":
        from lightrag import LightRAG
        from lightrag.utils import EmbeddingFunc

        # LightRAG deep-copies its config: hand it plain closures (copied by reference), not bound methods
        # that would drag NOVA's database connection into the copy.
        bridge = self

        async def llm_func(prompt, system_prompt=None, history_messages=None, keyword_extraction=False, **kwargs):
            return await bridge._llm(prompt, system_prompt, history_messages, keyword_extraction, **kwargs)

        async def embed_func(texts, **kwargs):
            return await bridge._embed(texts, **kwargs)

        kw = dict(working_dir=str(self.working_dir), llm_model_func=llm_func, llm_model_max_async=self.max_async,
                  embedding_func=EmbeddingFunc(embedding_dim=self.nova.embedder.dim, max_token_size=512, func=embed_func),
                  enable_llm_cache=True, **self.storage)
        if self.gleaning is not None:
            kw["entity_extract_max_gleaning"] = self.gleaning
        self.rag = LightRAG(**kw)
        await self.rag.initialize_storages()
        return self

    async def close(self) -> None:
        if self.rag is not None:
            await self.rag.finalize_storages()

    # ------------------------------------------------------------------ indexing
    @staticmethod
    def _doc_text(r) -> str:
        return f"# {r['title']}\nDate: {r['doc_date'] or 'undated'} | Type: {r['kind']} | Project: {r['project'] or '-'}\n\n{r['content']}"

    async def index_sources(self, source_ids: list[int] | None = None, retries: int = 2) -> dict:
        rows = self.nova.db.all("SELECT id, title, doc_date, kind, project, content FROM sources ORDER BY id")
        if source_ids is not None:
            wanted = set(source_ids)
            rows = [r for r in rows if r["id"] in wanted]
        texts = [self._doc_text(r) for r in rows]
        t0 = time.perf_counter()
        if texts:
            await self.rag.ainsert(texts, ids=[f"{SOURCE_PREFIX}{r['id']}" for r in rows],
                                   file_paths=[f"{SOURCE_PREFIX}{r['id']}" for r in rows])
        failed = await self._retry_failed(retries)
        return {"sources": len(rows), "failed": failed, "seconds": round(time.perf_counter() - t0, 1)}

    async def _retry_failed(self, retries: int) -> list[str]:
        """LightRAG does not re-run documents whose extraction failed (rate limits, a reasoning model running
        out of output tokens): purge and re-insert them, a bounded number of times."""
        from lightrag.base import DocStatus

        failed: list[str] = []
        for _ in range(retries + 1):
            failed = sorted(await self.rag.doc_status.get_docs_by_statuses([DocStatus.FAILED]))
            if not failed or _ == retries:
                break
            for doc_id in failed:
                await self.rag.adelete_by_doc_id(doc_id)
            ids = [int(d[len(SOURCE_PREFIX):]) for d in failed if d.startswith(SOURCE_PREFIX)]
            rows = self.nova.db.all(f"SELECT id, title, doc_date, kind, project, content FROM sources WHERE id IN ({','.join('?' * len(ids))})", ids)
            await self.rag.ainsert([self._doc_text(r) for r in rows], ids=[f"{SOURCE_PREFIX}{r['id']}" for r in rows],
                                   file_paths=[f"{SOURCE_PREFIX}{r['id']}" for r in rows])
        return failed

    async def graph_size(self) -> dict:
        g = getattr(self.rag.chunk_entity_relation_graph, "_graph", None)
        if g is not None:
            return {"entities": g.number_of_nodes(), "relations": g.number_of_edges()}
        return {}

    # ------------------------------------------------------------------ retrieval
    @staticmethod
    def _source_id(path: str) -> int | None:
        m = re.search(re.escape(SOURCE_PREFIX) + r"(\d+)", path or "")
        return int(m.group(1)) if m else None

    @staticmethod
    def _query_param(mode: str, top_k: int, chunk_top_k: int):
        try:
            from lightrag import QueryParam
        except ImportError:  # only reached with a stand-in rag object (tests)
            from types import SimpleNamespace
            return SimpleNamespace(mode=mode, top_k=top_k, chunk_top_k=chunk_top_k)
        return QueryParam(mode=mode, top_k=top_k, chunk_top_k=chunk_top_k)

    async def retrieve(self, query: str, scope: Scope | None = None, mode: str = "mix", top_k: int = 20,
                       chunk_top_k: int = 10) -> dict:
        """Ranked NOVA sources for a query, with the verbatim chunks LightRAG selected.

        Returns {"sources": [{"source_id", "title", "chunks": [...]}, ...], "entities": n, "relations": n, "ms": ...}.
        Only sources the scope may see (persona, as-of, history) are returned.
        """
        scope = scope or Scope()
        allowed = eligible_sources(self.nova, scope)
        t0 = time.perf_counter()
        out = await self.rag.aquery_data(query, param=self._query_param(mode, top_k, chunk_top_k))
        ms = int((time.perf_counter() - t0) * 1000)
        data = (out or {}).get("data") or {}
        ranked: dict[int, dict] = {}
        for ch in data.get("chunks") or []:
            sid = self._source_id(ch.get("file_path", ""))
            if sid is None or sid not in allowed:
                continue
            item = ranked.setdefault(sid, {"source_id": sid, "title": allowed[sid]["title"], "chunks": []})
            item["chunks"].append(ch.get("content", ""))
        # sources reached only through graph elements (entities/relations) rank after chunk hits
        for el in (data.get("entities") or []) + (data.get("relationships") or []):
            for path in str(el.get("file_path", "")).split("<SEP>"):
                sid = self._source_id(path)
                if sid is not None and sid in allowed and sid not in ranked:
                    ranked[sid] = {"source_id": sid, "title": allowed[sid]["title"], "chunks": []}
        return {"sources": list(ranked.values()), "entities": len(data.get("entities") or []),
                "relations": len(data.get("relationships") or []), "ms": ms, "status": (out or {}).get("status")}
