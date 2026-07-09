"""Lightweight embedding utilities for catalog semantic retrieval.

The default embedder is deterministic and local (hashing trick), so the
catalog can always compute vectors without external model dependencies.
If sentence-transformers is available and CATALOG_EMBEDDINGS_BACKEND is set
accordingly, we use it for higher-quality embeddings.
"""

from __future__ import annotations

import hashlib
import os
import re
from math import sqrt
from typing import Iterable, List

EMBED_DIM = 384

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOP_WORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "to",
    "with",
}


def _tokenize(text: str) -> List[str]:
    tokens = _TOKEN_RE.findall(str(text).lower())
    return [tok for tok in tokens if len(tok) > 1 and tok not in _STOP_WORDS]


def _normalize(vec: List[float]) -> List[float]:
    norm = sqrt(sum(v * v for v in vec))
    if norm == 0:
        return vec
    return [v / norm for v in vec]


def _hash_embed(text: str, dim: int = EMBED_DIM) -> List[float]:
    vec = [0.0] * dim
    for token in _tokenize(text):
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:2], "big") % dim
        sign = 1.0 if (digest[2] & 1) else -1.0
        weight = 1.0 + (digest[3] / 255.0)
        vec[idx] += sign * weight
    return _normalize(vec)


def _sentence_transformer_embed(texts: Iterable[str]) -> List[List[float]]:
    from sentence_transformers import SentenceTransformer  # type: ignore[import-not-found]

    model_name = os.getenv("CATALOG_EMBEDDINGS_MODEL", "all-MiniLM-L6-v2")
    model = SentenceTransformer(model_name)
    vectors = model.encode(list(texts), normalize_embeddings=True)
    return [list(map(float, row)) for row in vectors]


def embed_text(text: str, dim: int = EMBED_DIM) -> List[float]:
    backend = os.getenv("CATALOG_EMBEDDINGS_BACKEND", "hash").strip().lower()
    if backend == "sentence-transformers":
        try:
            vector = _sentence_transformer_embed([text])[0]
            if len(vector) == dim:
                return vector
        except Exception:
            # Deterministic fallback keeps seed and search functional.
            pass
    return _hash_embed(text, dim=dim)


def to_pgvector_literal(vector: List[float]) -> str:
    """Render a vector literal accepted by pgvector cast syntax."""
    return "[" + ",".join(f"{value:.8f}" for value in vector) + "]"
