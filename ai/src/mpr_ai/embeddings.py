"""Text embeddings for retrieval: sentence-transformers locally (CPU), unit-length vectors.

One model embeds both sides: the guidance passages (pipeline, once per new document) and the
questions (worker, per job). BGE models want an instruction prefix on queries only; MiniLM wants
none. HashingEmbedder is a deterministic stand-in for tests and CI: no model download.
"""

from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from typing import Any, Protocol

import numpy as np

# Chosen in M7 on the guidance and schema retrieval evals (docs/ai_eval.md): as good as
# bge-small-en-v1.5 on both, about 3x faster to embed, smaller.
DEFAULT_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
DIM = 384  # both candidate models (bge-small-en-v1.5, all-MiniLM-L6-v2) are 384-dimensional
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: list[str], *, query: bool = False) -> np.ndarray: ...


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str = DEFAULT_MODEL, *, batch_size: int = 32) -> None:
        self.name = model_name
        self.dim = DIM
        self.batch_size = batch_size
        self._model: Any = None

    @property
    def model(self) -> Any:
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.name, device="cpu")
            dimension = (
                getattr(self._model, "get_embedding_dimension", None)
                or self._model.get_sentence_embedding_dimension
            )  # renamed in sentence-transformers 6
            self.dim = int(dimension() or DIM)
        return self._model

    def embed(self, texts: list[str], *, query: bool = False) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        if query and "bge" in self.name.lower():
            texts = [BGE_QUERY_PREFIX + t for t in texts]
        vectors = self.model.encode(
            texts,
            batch_size=self.batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return np.asarray(vectors, dtype=np.float32)


TOKEN_RE = re.compile(r"[a-z0-9]+")


class HashingEmbedder:
    """Bag of words and word pairs hashed into DIM buckets, unit length. Deterministic and fast;
    for tests only (it matches shared words, not meaning)."""

    def __init__(self, dim: int = DIM) -> None:
        self.name = "hashing-test"
        self.dim = dim

    def _vector(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype=np.float32)
        tokens = TOKEN_RE.findall(text.lower())
        for gram in tokens + [f"{a} {b}" for a, b in zip(tokens, tokens[1:], strict=False)]:
            h = int.from_bytes(hashlib.blake2b(gram.encode(), digest_size=8).digest(), "little")
            v[h % self.dim] += 1.0 if (h >> 63) == 0 else -1.0
        n = float(np.linalg.norm(v))
        return v / n if n else v

    def embed(self, texts: list[str], *, query: bool = False) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return np.stack([self._vector(t) for t in texts])


@lru_cache(maxsize=4)
def get_embedder(model_name: str = DEFAULT_MODEL) -> Embedder:
    if model_name == "hashing-test":
        return HashingEmbedder()
    return SentenceTransformerEmbedder(model_name)


def to_pgvector(v: np.ndarray) -> str:
    """'[0.1,0.2,...]': pgvector's text input, also valid JSON for Snowflake PARSE_JSON."""
    return "[" + ",".join(f"{x:.6g}" for x in v.tolist()) + "]"


def top_k(query: np.ndarray, matrix: np.ndarray, k: int) -> list[tuple[int, float]]:
    """Indices and cosine scores of the k rows most similar to `query` (all unit length)."""
    if matrix.shape[0] == 0:
        return []
    scores = matrix @ query
    order = np.argsort(-scores)[:k]
    return [(int(i), float(scores[i])) for i in order]
