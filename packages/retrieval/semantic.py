"""Hybrid policy retrieval: BM25 plus Vertex AI embeddings, merged by reciprocal rank fusion.

BM25 stays strong on exact terms (drug names, policy IDs); embeddings catch questions worded
differently from the policy text. The corpus is a few hundred chunks, so vectors live in memory
and cosine similarity is a plain loop: no vector database and no numpy.

Chunk vectors are cached in memory by a hash of the embedded text, so a policy-cache refresh
embeds only chunks that changed. If Vertex AI is unreachable the engine answers with BM25 alone.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

from packages.retrieval.engine import BM25Engine
from packages.retrieval.models import PolicyChunk, SearchResult

logger = logging.getLogger(__name__)

EmbedFn = Callable[[Sequence[str], str], list[list[float]]]

RRF_K = 60
CANDIDATES = 20


class EmbeddingError(RuntimeError):
    pass


def _normalize(vector: Sequence[float]) -> tuple[float, ...]:
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return tuple(value / norm for value in vector)


def chunk_embedding_text(chunk: PolicyChunk) -> str:
    return f"{chunk.document_title}\n{chunk.section_title}\n{chunk.content}"


class VertexEmbedder:
    """Calls the Vertex AI embedding model with the service account's credentials (ADC)."""

    def __init__(
        self,
        *,
        project_id: str,
        region: str = "global",
        model: str = "gemini-embedding-001",
        dimensions: int = 768,
        batch_size: int = 20,
        timeout_seconds: float = 20.0,
        max_workers: int = 8,
        token_provider: Callable[[], str] | None = None,
    ):
        if not project_id:
            raise EmbeddingError("GCP_PROJECT_ID is required for semantic retrieval.")
        self.project_id = project_id
        self.region = region
        self.model = model
        self.dimensions = dimensions
        self.batch_size = batch_size
        self.timeout_seconds = timeout_seconds
        self.max_workers = max_workers
        self._token_provider = token_provider

    def request_url(self) -> str:
        endpoint = (
            "aiplatform.googleapis.com"
            if self.region == "global"
            else f"{self.region}-aiplatform.googleapis.com"
        )
        return (
            f"https://{endpoint}/v1/projects/{self.project_id}/locations/{self.region}"
            f"/publishers/google/models/{self.model}:predict"
        )

    def _token(self) -> str:
        if self._token_provider is not None:
            return self._token_provider()
        from carepath.workflows.model import _vertex_access_token

        return _vertex_access_token()

    def __call__(self, texts: Sequence[str], task_type: str) -> list[list[float]]:
        batches = [
            texts[start : start + self.batch_size]
            for start in range(0, len(texts), self.batch_size)
        ]
        if len(batches) <= 1:
            return self._predict(batches[0], task_type) if batches else []
        # Batches run in parallel so a cold start embeds the corpus in seconds, not one by one.
        with ThreadPoolExecutor(max_workers=min(self.max_workers, len(batches))) as pool:
            results = pool.map(lambda batch: self._predict(batch, task_type), batches)
            return [vector for batch_vectors in results for vector in batch_vectors]

    def _predict(self, texts: Sequence[str], task_type: str) -> list[list[float]]:
        body = json.dumps(
            {
                "instances": [{"content": text, "task_type": task_type} for text in texts],
                "parameters": {"outputDimensionality": self.dimensions, "autoTruncate": True},
            }
        ).encode()
        for attempt in range(3):
            request = urllib.request.Request(
                self.request_url(),
                data=body,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self._token()}",
                },
            )
            try:
                with urllib.request.urlopen(  # nosec B310 - fixed Vertex AI HTTPS endpoint
                    request, timeout=self.timeout_seconds
                ) as response:
                    payload = json.loads(response.read())
                predictions = payload.get("predictions") or []
                vectors = [p["embeddings"]["values"] for p in predictions]
                if len(vectors) != len(texts):
                    raise EmbeddingError("The embedding response did not match the request.")
                return vectors
            except urllib.error.HTTPError as exc:
                if exc.code in (429, 500, 503) and attempt < 2:
                    time.sleep(2**attempt)
                    continue
                raise EmbeddingError(f"Vertex AI embedding failed with HTTP {exc.code}.") from exc
            except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as exc:
                raise EmbeddingError("Vertex AI embedding request failed.") from exc
        raise EmbeddingError("Vertex AI embedding failed after retries.")


class ChunkVectorCache:
    """Process-wide cache of chunk vectors keyed by model and embedded-text hash."""

    def __init__(self):
        self._vectors: dict[str, tuple[float, ...]] = {}
        self._lock = Lock()

    @staticmethod
    def key(model_key: str, text: str) -> str:
        return hashlib.sha256(f"{model_key}\n{text}".encode()).hexdigest()

    def vectors_for(
        self, texts: Sequence[str], *, model_key: str, embed: EmbedFn
    ) -> list[tuple[float, ...]]:
        keys = [self.key(model_key, text) for text in texts]
        with self._lock:
            missing = [i for i, key in enumerate(keys) if key not in self._vectors]
        if missing:
            fresh = embed([texts[i] for i in missing], "RETRIEVAL_DOCUMENT")
            with self._lock:
                for i, vector in zip(missing, fresh, strict=True):
                    self._vectors[keys[i]] = _normalize(vector)
        with self._lock:
            return [self._vectors[key] for key in keys]

    def __len__(self) -> int:
        return len(self._vectors)


_CHUNK_VECTORS = ChunkVectorCache()


class HybridEngine(BM25Engine):
    """BM25Engine whose search merges lexical and semantic rankings."""

    def __init__(
        self,
        *,
        embed: EmbedFn,
        model_key: str,
        min_similarity: float = 0.6,
        cache: ChunkVectorCache | None = None,
        **bm25_options,
    ):
        super().__init__(**bm25_options)
        self.embed = embed
        self.model_key = model_key
        self.min_similarity = min_similarity
        self.cache = cache if cache is not None else _CHUNK_VECTORS
        self.vectors: list[tuple[float, ...]] | None = None

    def fit(self, chunks: list[PolicyChunk]) -> None:
        super().fit(chunks)
        try:
            self.vectors = self.cache.vectors_for(
                [chunk_embedding_text(chunk) for chunk in chunks],
                model_key=self.model_key,
                embed=self.embed,
            )
        except EmbeddingError:
            logger.warning("Policy embeddings unavailable; retrieval falls back to BM25.")
            self.vectors = None

    def semantic_ranking(self, query: str) -> list[tuple[int, float]]:
        if not self.vectors:
            return []
        query_vector = _normalize(self.embed([query], "RETRIEVAL_QUERY")[0])
        scored = [
            (idx, sum(q * c for q, c in zip(query_vector, vector, strict=True)))
            for idx, vector in enumerate(self.vectors)
        ]
        scored = [item for item in scored if item[1] >= self.min_similarity]
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:CANDIDATES]

    def search(self, query: str, top_k: int = 5, min_score: float = 0.1) -> list[SearchResult]:
        lexical = super().search(query, top_k=CANDIDATES, min_score=min_score)
        try:
            semantic = self.semantic_ranking(query)
        except EmbeddingError:
            logger.warning("Query embedding failed; answering with BM25 only.")
            return lexical[:top_k]
        if not semantic:
            return lexical[:top_k]

        index_of = {id(chunk): idx for idx, chunk in enumerate(self.chunks)}
        fused: dict[int, float] = {}
        for rank, result in enumerate(lexical):
            idx = index_of[id(result.chunk)]
            fused[idx] = fused.get(idx, 0.0) + 1.0 / (RRF_K + rank + 1)
        for rank, (idx, _similarity) in enumerate(semantic):
            fused[idx] = fused.get(idx, 0.0) + 1.0 / (RRF_K + rank + 1)

        results: list[SearchResult] = []
        for idx, score in sorted(fused.items(), key=lambda item: item[1], reverse=True)[:top_k]:
            chunk = self.chunks[idx]
            results.append(
                SearchResult(
                    chunk=chunk,
                    score=score,
                    citation=f"{chunk.citation_key} {chunk.document_id} — {chunk.section_title}",
                )
            )
        return results


def build_engine(chunks: list[PolicyChunk]) -> BM25Engine:
    """Build the engine RETRIEVAL_MODE selects: plain BM25 (default) or hybrid."""
    from django.conf import settings

    mode = settings.RETRIEVAL_MODE
    if mode == "bm25":
        engine = BM25Engine()
    elif mode == "hybrid":
        embedder = VertexEmbedder(
            project_id=settings.GCP_PROJECT_ID,
            region=settings.GCP_REGION,
            model=settings.EMBEDDING_MODEL,
            dimensions=settings.EMBEDDING_DIMENSIONS,
        )
        engine = HybridEngine(
            embed=embedder,
            model_key=f"{embedder.model}/{embedder.dimensions}",
            min_similarity=settings.RETRIEVAL_MIN_SIMILARITY,
        )
    else:
        raise ValueError("RETRIEVAL_MODE must be 'bm25' or 'hybrid'.")
    engine.fit(chunks)
    return engine
