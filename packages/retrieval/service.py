from pathlib import Path

from packages.retrieval.engine import BM25Engine

_ENGINE_CACHE: BM25Engine | None = None


def retrieval_cache_is_warm() -> bool:
    return _ENGINE_CACHE is not None


def get_retrieval_engine(index_path: Path | None = None, reload: bool = False) -> BM25Engine:
    """Returns a cached, in-memory BM25Engine instance for sub-millisecond search queries."""
    global _ENGINE_CACHE
    if _ENGINE_CACHE is not None and not reload:
        return _ENGINE_CACHE

    if index_path is None:
        index_path = Path("data/index/policy_index.json")

    if not index_path.exists():
        from packages.retrieval.ingest import ingest_policies

        source = Path("data/policies")
        if not source.exists():
            source = Path("data/documents")
        ingest_policies(source, index_path, verbose=False)

    _ENGINE_CACHE = BM25Engine.load(index_path)
    return _ENGINE_CACHE
