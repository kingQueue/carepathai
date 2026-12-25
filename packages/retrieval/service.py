import json
import time
from pathlib import Path

from packages.retrieval.engine import BM25Engine
from packages.retrieval.gcs import GCSBucketPolicySource, GCSRetrievalConfig
from packages.retrieval.models import PolicyChunk
from packages.retrieval.semantic import build_engine

_ENGINE_CACHE: BM25Engine | None = None
_ENGINE_LOADED_AT = 0.0


def retrieval_cache_is_warm() -> bool:
    return _ENGINE_CACHE is not None


def find_section(document_id: str, section: str) -> PolicyChunk | None:
    """One known policy section by its title. No search, so no embedding call."""
    return next(
        (
            chunk
            for chunk in get_retrieval_engine().chunks
            if chunk.document_id == document_id
            and section.casefold() in chunk.section_title.casefold()
        ),
        None,
    )


def get_retrieval_engine(index_path: Path | None = None, reload: bool = False) -> BM25Engine:
    """Return the cached in-memory engine: BM25, or BM25 plus embeddings (RETRIEVAL_MODE)."""
    global _ENGINE_CACHE, _ENGINE_LOADED_AT
    from django.conf import settings

    backend = settings.POLICY_SOURCE_BACKEND
    cache_ttl = settings.POLICY_CACHE_TTL_SECONDS
    cache_fresh = time.monotonic() - _ENGINE_LOADED_AT < cache_ttl
    if _ENGINE_CACHE is not None and not reload and (backend == "local" or cache_fresh):
        return _ENGINE_CACHE

    if backend == "gcs":
        source = GCSBucketPolicySource(
            GCSRetrievalConfig(
                bucket=settings.SOURCE_DOCUMENT_BUCKET,
                prefix=settings.POLICY_DOCUMENT_PREFIX,
                max_documents=settings.POLICY_MAX_DOCUMENTS,
                max_document_bytes=settings.POLICY_MAX_DOCUMENT_BYTES,
            )
        )
        engine = build_engine(source.load_chunks())
        _ENGINE_CACHE = engine
        _ENGINE_LOADED_AT = time.monotonic()
        return engine
    if backend != "local":
        raise ValueError("POLICY_SOURCE_BACKEND must be 'local' or 'gcs'.")

    if index_path is None:
        index_path = Path("data/index/policy_index.json")

    if not index_path.exists():
        from packages.retrieval.ingest import ingest_policies

        source = Path("data/policies")
        if not source.exists():
            source = Path("data/documents")
        ingest_policies(source, index_path, verbose=False)

    with open(index_path, encoding="utf-8") as f:
        payload = json.load(f)
    _ENGINE_CACHE = build_engine([PolicyChunk.from_dict(d) for d in payload.get("chunks", [])])
    _ENGINE_LOADED_AT = time.monotonic()
    return _ENGINE_CACHE
