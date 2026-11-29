from pathlib import Path

from packages.retrieval.engine import BM25Engine
from packages.retrieval.ingest import ingest_policies
from packages.retrieval.parser import parse_markdown_policy


def test_markdown_parser_extracts_chunks_and_citations():
    policy_file = Path("data/policies/POL-MEDREC-003_medication_reconciliation.md")
    assert policy_file.exists()

    chunks = parse_markdown_policy(policy_file)
    assert len(chunks) >= 4

    doc_ids = {c.document_id for c in chunks}
    assert "POL-MEDREC-003" in doc_ids

    citation_keys = {c.citation_key for c in chunks}
    assert "[HVHS-MEDREC-2025.2 §2.4]" in citation_keys

    # Check for allergy cross-reactivity section
    allergy_chunks = [c for c in chunks if "Allergy" in c.section_title]
    assert len(allergy_chunks) >= 1
    assert "Penicillin" in allergy_chunks[0].content


def test_ingest_policies_creates_valid_index(tmp_path):
    output_index = tmp_path / "test_policy_index.json"
    exit_code = ingest_policies(
        source_dir=Path("data/policies"),
        output_file=output_index,
        verbose=False,
    )
    assert exit_code == 0
    assert output_index.exists()

    # Load and search
    engine = BM25Engine.load(output_index)
    assert len(engine.chunks) > 50

    # Query 1: Heart failure weight monitoring
    hf_results = engine.search("daily weight heart failure pounds", top_k=3)
    assert len(hf_results) > 0
    top_hf = hf_results[0]
    assert "CLIN-CARD-005" in top_hf.chunk.document_id
    assert "HVHS-CARD-2025.1" in top_hf.citation

    # Query 2: Metformin kidney eGFR cutoff
    metformin_results = engine.search("metformin eGFR 30 lactic acidosis", top_k=3)
    assert len(metformin_results) > 0
    top_met = metformin_results[0]
    assert any(doc in top_met.chunk.document_id for doc in ["CLIN-DIAB-004", "POL-NEPH-009"])

    # Query 3: Transportation vouchers and NEMT
    trans_results = engine.search("rideshare transit voucher wheelchair NEMT", top_k=3)
    assert len(trans_results) > 0
    assert "POL-TRANS-006" in trans_results[0].chunk.document_id


def test_retrieval_empty_or_low_score_handling():
    engine = BM25Engine()
    engine.fit([])
    results = engine.search("nonexistent query")
    assert results == []
