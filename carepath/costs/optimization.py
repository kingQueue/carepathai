from __future__ import annotations

import hashlib
import math
from collections import OrderedDict
from threading import RLock


def deduplicate_evidence(matches: list[dict], *, limit: int) -> list[dict]:
    """Keep the best unique citation/content pair and enforce the retrieval cap."""
    seen: set[tuple[str, str]] = set()
    unique: list[dict] = []
    for item in sorted(matches, key=lambda value: value.get("score", 0), reverse=True):
        content_hash = hashlib.sha256(item.get("content", "").strip().encode()).hexdigest()
        key = (item.get("citation_key", ""), content_hash)
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
        if len(unique) >= limit:
            break
    return unique


def compact_tool_results(results: dict) -> dict:
    """Remove transport telemetry and truncate verbose strings before prompting.

    Lists are never shortened: a dropped condition or medication would be invisible to the model.
    """

    def compact(value):
        if isinstance(value, dict):
            return {
                key: compact(item)
                for key, item in value.items()
                if key not in {"telemetry", "raw", "request_id", "attempts"}
            }
        if isinstance(value, list):
            return [compact(item) for item in value]
        if isinstance(value, str) and len(value) > 1200:
            return value[:1200] + "…"
        return value

    return compact(results)


class LocalEmbeddingCache:
    """Small dependency-free local embedding cache for development and tests."""

    def __init__(self, max_entries: int = 2048, dimensions: int = 64):
        self.max_entries = max_entries
        self.dimensions = dimensions
        self._items: OrderedDict[str, tuple[float, ...]] = OrderedDict()
        self._lock = RLock()
        self.hits = 0
        self.misses = 0

    def embed(self, text: str) -> tuple[float, ...]:
        key = hashlib.sha256(text.encode()).hexdigest()
        with self._lock:
            if key in self._items:
                self.hits += 1
                self._items.move_to_end(key)
                return self._items[key]
            self.misses += 1
            values = [0.0] * self.dimensions
            for token in text.casefold().split():
                digest = hashlib.sha256(token.encode()).digest()
                values[int.from_bytes(digest[:2], "big") % self.dimensions] += 1
            norm = math.sqrt(sum(value * value for value in values)) or 1
            vector = tuple(value / norm for value in values)
            self._items[key] = vector
            while len(self._items) > self.max_entries:
                self._items.popitem(last=False)
            return vector

    def stats(self) -> dict:
        total = self.hits + self.misses
        return {
            "entries": len(self._items),
            "hits": self.hits,
            "misses": self.misses,
            "hit_rate": self.hits / total if total else 0,
            "model": "local/hash-embedding-v1",
        }


_EMBEDDINGS = LocalEmbeddingCache()


def get_embedding_cache() -> LocalEmbeddingCache:
    return _EMBEDDINGS
