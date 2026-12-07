import time
from pathlib import Path

from packages.retrieval.engine import BM25Engine
from packages.retrieval.gcs import GCSBucketPolicySource, GCSRetrievalConfig

_ENGINE_CACHE: BM25Engine | None = None
_ENGINE_LOADED_AT = 0.0


def retrieval_cache_is_warm() -> bool:
    return _ENGINE_CACHE is not None


def get_retrieval_engine(index_path: Path | None = None, reload: bool = False) -> BM25Engine:
    """Returns a cached, in-memory BM25Engine instance for sub-millisecond search queries."""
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
        engine = BM25Engine()
        engine.fit(source.load_chunks())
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

    _ENGINE_CACHE = BM25Engine.load(index_path)
    _ENGINE_LOADED_AT = time.monotonic()
    return _ENGINE_CACHE
