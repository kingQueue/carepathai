import io
import json
import re
from unittest import mock

import pytest
from django.test import override_settings

from packages.retrieval.engine import BM25Engine
from packages.retrieval.models import PolicyChunk
from packages.retrieval.semantic import (
    ChunkVectorCache,
    EmbeddingError,
    HybridEngine,
    VertexEmbedder,
    build_engine,
)

# A toy embedding space: synonyms share a dimension, so a paraphrase lands near the policy
# even when it shares no words with it (which is exactly where BM25 misses).
CONCEPTS = {
    "kidney": 0,
    "renal": 0,
    "ckd": 0,
    "nephrology": 0,
    "insulin": 1,
    "glucose": 1,
    "sugar": 1,
    "diabetes": 1,
    "fall": 2,
    "falls": 2,
    "mobility": 2,
    "tumble": 2,
    "interpreter": 3,
    "language": 3,
    "translator": 3,
}


def fake_embed(texts, task_type):
    vectors = []
    for text in texts:
        vector = [0.0] * 5
        for word in re.findall(r"[a-z]+", text.lower()):
            vector[CONCEPTS.get(word, 4)] += 1.0 if word in CONCEPTS else 0.05
        vectors.append(vector)
    return vectors


def chunk(chunk_id, section, content):
    return PolicyChunk(
        chunk_id=chunk_id,
        document_id=chunk_id.split("#")[0],
        document_title=chunk_id.split("#")[0],
        citation_key=f"[{chunk_id}]",
        section_title=section,
        content=content,
    )


CHUNKS = [
    chunk("NEPH#1", "Renal dosing", "Reduce nephrotoxic agents in CKD stage 3b and below."),
    chunk("DIAB#1", "Insulin", "Adjust insulin by glucose readings before discharge."),
    chunk("FALL#1", "Mobility", "Assess fall risk and mobility aids before discharge."),
    chunk("LANG#1", "Interpreter", "Use a qualified interpreter for limited English proficiency."),
]


def engine(embed=fake_embed, cache=None, **options):
    built = HybridEngine(
        embed=embed,
        model_key="fake/5",
        cache=cache if cache is not None else ChunkVectorCache(),
        **options,
    )
    built.fit(list(CHUNKS))
    return built


def test_hybrid_finds_a_paraphrase_that_bm25_misses():
    query = "patient keeps taking a tumble"
    lexical = BM25Engine()
    lexical.fit(list(CHUNKS))
    assert lexical.search(query) == []
    results = engine().search(query, top_k=2)
    assert results[0].chunk.chunk_id == "FALL#1"
    assert results[0].citation.startswith("[FALL#1] FALL")


def test_hybrid_keeps_exact_term_matches_first():
    results = engine().search("nephrotoxic CKD kidney", top_k=3)
    assert results[0].chunk.chunk_id == "NEPH#1"


def test_unrelated_query_gets_no_semantic_padding():
    assert engine(min_similarity=0.6).search("zebra xylophone", top_k=3) == []


def test_embedding_outage_falls_back_to_bm25():
    def broken(texts, task_type):
        raise EmbeddingError("down")

    hybrid = engine(embed=broken)
    assert hybrid.vectors is None
    results = hybrid.search("interpreter English", top_k=1)
    assert results[0].chunk.chunk_id == "LANG#1"


def test_query_embedding_outage_falls_back_to_bm25():
    calls = {"query": 0}

    def flaky(texts, task_type):
        if task_type == "RETRIEVAL_QUERY":
            calls["query"] += 1
            raise EmbeddingError("down")
        return fake_embed(texts, task_type)

    results = engine(embed=flaky).search("insulin glucose", top_k=1)
    assert calls["query"] == 1
    assert results[0].chunk.chunk_id == "DIAB#1"


def test_refresh_embeds_only_changed_chunks():
    embedded = []

    def counting(texts, task_type):
        embedded.extend(texts)
        return fake_embed(texts, task_type)

    cache = ChunkVectorCache()
    engine(embed=counting, cache=cache)
    assert len(embedded) == len(CHUNKS)
    embedded.clear()

    changed = list(CHUNKS)
    changed[0] = chunk("NEPH#1", "Renal dosing", "Updated CKD guidance for stage 4.")
    refreshed = HybridEngine(embed=counting, model_key="fake/5", cache=cache)
    refreshed.fit(changed)
    assert len(embedded) == 1 and "Updated CKD guidance" in embedded[0]


def test_default_mode_is_plain_bm25_and_unknown_mode_is_rejected():
    built = build_engine(list(CHUNKS))
    assert type(built) is BM25Engine
    with override_settings(RETRIEVAL_MODE="vector-db"):
        with pytest.raises(ValueError):
            build_engine(list(CHUNKS))


def test_vertex_embedder_batches_requests_and_parses_vectors():
    bodies = []

    def fake_urlopen(request, timeout):
        body = json.loads(request.data)
        bodies.append(body)
        assert request.headers["Authorization"] == "Bearer test-token"
        predictions = [{"embeddings": {"values": [1.0, 0.0]}} for _ in body["instances"]]
        return io.BytesIO(json.dumps({"predictions": predictions}).encode())

    embedder = VertexEmbedder(
        project_id="demo-project", batch_size=2, token_provider=lambda: "test-token"
    )
    assert embedder.request_url() == (
        "https://aiplatform.googleapis.com/v1/projects/demo-project/locations/global"
        "/publishers/google/models/gemini-embedding-001:predict"
    )
    with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
        vectors = embedder(["a", "b", "c"], "RETRIEVAL_DOCUMENT")
    assert len(vectors) == 3
    assert sorted(len(body["instances"]) for body in bodies) == [1, 2]
    assert bodies[0]["instances"][0]["task_type"] == "RETRIEVAL_DOCUMENT"
    assert bodies[0]["parameters"] == {"outputDimensionality": 768, "autoTruncate": True}


def test_cloud_stack_selects_hybrid_retrieval_through_the_release_gate_environment():
    from pathlib import Path

    main = Path("deploy/terraform/cheap/main.tf").read_text(encoding="utf-8")
    variables = Path("deploy/terraform/cheap/variables.tf").read_text(encoding="utf-8")
    app_environment = main.split("app_environment = {", maxsplit=1)[1].split("\n  }", 1)[0]
    assert re.search(r"RETRIEVAL_MODE\s*=\s*var\.retrieval_mode", app_environment)
    assert re.search(r'variable "retrieval_mode" \{[^}]*default = "hybrid"', variables)
