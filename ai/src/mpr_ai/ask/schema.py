"""The allow-listed views for "Ask the data", read from their dbt docs (dbt/models/agent/_agent.yml).

That one file is the allow-list (only these views may be queried), the schema shown to the LLM,
and the documents schema retrieval searches. By default each view is indexed by its description
(the M7 eval found this as good as adding one document per column, docs/ai_eval.md); with
columns=True a view scores as the best of its description and column documents.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
import yaml

from mpr_ai.embeddings import Embedder

AGENT_SCHEMA = "AGENT"
PREFIX = "agent_"


def default_schema_file() -> Path:
    env = os.environ.get("AGENT_SCHEMA_FILE")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[4] / "dbt" / "models" / "agent" / "_agent.yml"


@dataclass(frozen=True)
class Column:
    name: str
    data_type: str
    description: str


@dataclass(frozen=True)
class View:
    name: str  # the view name in MPR.AGENT (dbt model name without the agent_ prefix)
    description: str
    columns: tuple[Column, ...] = field(default_factory=tuple)

    def documents(self) -> list[str]:
        """Texts indexed for retrieval: the description, then one per column."""
        title = self.name.replace("_", " ")
        docs = [f"{title}: {self.description}"]
        docs += [f"{title} {c.name.replace('_', ' ')}: {c.description}" for c in self.columns]
        return docs

    def prompt_text(self) -> str:
        """How the LLM sees the view: a commented column list."""
        lines = [f"-- {self.description}", f"view {AGENT_SCHEMA}.{self.name.upper()} ("]
        for c in self.columns:
            lines.append(f"    {c.name} {c.data_type},  -- {c.description}")
        lines.append(")")
        return "\n".join(lines)


def load_views(path: Path | None = None) -> list[View]:
    doc = yaml.safe_load((path or default_schema_file()).read_text())
    views = []
    for model in doc.get("models", []):
        name = model["name"]
        name = name[len(PREFIX) :] if name.startswith(PREFIX) else name
        columns = tuple(
            Column(
                c["name"],
                str(c.get("data_type", "")),
                " ".join(str(c.get("description", "")).split()),
            )
            for c in model.get("columns", [])
        )
        views.append(View(name, " ".join(str(model.get("description", "")).split()), columns))
    return views


@lru_cache(maxsize=1)
def allowed_views() -> frozenset[str]:
    return frozenset(v.name for v in load_views())


class SchemaIndex:
    """Embedding search over the views' documents."""

    def __init__(self, views: list[View], embedder: Embedder, *, columns: bool = False) -> None:
        self.views = views
        self.embedder = embedder
        owners: list[int] = []
        texts: list[str] = []
        for i, v in enumerate(views):
            docs = v.documents() if columns else v.documents()[:1]
            texts += docs
            owners += [i] * len(docs)
        self.owners = np.array(owners)
        self.matrix = embedder.embed(texts)

    def search(self, question: str, k: int = 5) -> list[tuple[View, float]]:
        q = self.embedder.embed([question], query=True)[0]
        scores = self.matrix @ q
        best = np.full(len(self.views), -1.0, dtype=np.float32)
        np.maximum.at(best, self.owners, scores)
        order = np.argsort(-best)[:k]
        return [(self.views[i], float(best[i])) for i in order]
