"""Local embeddings — no API credits are spent on vectors.

* fastembed (ONNX, BAAI/bge-small-en-v1.5, 384-d): semantic quality, ~70 MB model,
  runs comfortably on a laptop CPU.
* hashing: dependency-free fallback (feature hashing of word uni/bi-grams and
  character trigrams). Lower quality but instant and deterministic; used in tests.
"""
from __future__ import annotations

import hashlib
import logging
import math
import threading

import numpy as np

from .text import STOPWORDS, stem, tokenize

log = logging.getLogger("nova.embed")


class HashingEmbedder:
    name = "hashing-768"
    dim = 768

    def _features(self, text: str) -> dict[int, float]:
        toks = [stem(t) for t in tokenize(text) if t not in STOPWORDS]
        feats: dict[int, float] = {}

        def add(key: str, w: float) -> None:
            h = int.from_bytes(hashlib.blake2b(key.encode(), digest_size=8).digest(), "little")
            idx = h % self.dim
            sign = 1.0 if (h >> 63) & 1 else -1.0
            feats[idx] = feats.get(idx, 0.0) + sign * w

        for t in toks:
            add("w:" + t, 1.0)
            padded = f"#{t}#"
            for i in range(len(padded) - 2):
                add("c:" + padded[i:i + 3], 0.25)
        for a, b in zip(toks, toks[1:]):
            add("b:" + a + "_" + b, 0.7)
        return feats

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, t in enumerate(texts):
            for idx, v in self._features(t).items():
                out[i, idx] = v
            # sublinear scaling dampens repeated words
            out[i] = np.sign(out[i]) * np.log1p(np.abs(out[i]))
        return _normalize(out)


class FastEmbedder:
    def __init__(self, model_name: str, cache_dir: str | None = None):
        from fastembed import TextEmbedding  # imported lazily: optional dependency
        self._model = TextEmbedding(model_name=model_name, cache_dir=cache_dir)
        self.name = f"fastembed:{model_name}"
        self.dim = len(next(iter(self._model.embed(["probe"]))))

    def embed(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        vecs = np.array(list(self._model.embed(texts, batch_size=32)), dtype=np.float32)
        return _normalize(vecs)


def _normalize(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return (m / norms).astype(np.float32)


_lock = threading.Lock()
_cache: dict[tuple, object] = {}


def get_embedder(kind: str = "auto", model_name: str = "BAAI/bge-small-en-v1.5", cache_dir: str | None = None):
    """Returns a process-wide embedder for (kind, model). Falls back to hashing
    when kind is 'auto' and fastembed cannot load."""
    key = (kind, model_name)
    with _lock:
        if key in _cache:
            return _cache[key]
        inst = None
        if kind in ("auto", "fastembed"):
            try:
                inst = FastEmbedder(model_name, cache_dir)
                log.info("Using %s (dim %s)", inst.name, inst.dim)
            except Exception as e:  # missing package, no network for first download, ...
                if kind == "fastembed":
                    raise
                log.warning("fastembed unavailable (%s); falling back to hashing embedder", e)
        if inst is None:
            inst = HashingEmbedder()
        _cache[key] = inst
        return inst


def to_blob(v: np.ndarray) -> bytes:
    return np.asarray(v, dtype=np.float32).tobytes()


def from_blob(b: bytes | None, dim: int) -> np.ndarray | None:
    if not b:
        return None
    v = np.frombuffer(b, dtype=np.float32)
    return v if v.shape[0] == dim else None


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    d = float(np.dot(a, b))
    return d if not math.isnan(d) else 0.0
