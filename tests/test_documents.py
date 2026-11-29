import json
from pathlib import Path


def test_hospital_documents_catalog_integrity():
    catalog_path = Path("data/documents/catalog.json")
    assert catalog_path.exists(), "catalog.json does not exist"

    with open(catalog_path, encoding="utf-8") as f:
        catalog = json.load(f)

    # 15 to 25 documents requirement
    assert 15 <= len(catalog) <= 25, f"Expected 15-25 documents, found {len(catalog)}"

    required_topics = [
        "discharge",
        "fall",
        "medication",
        "diabetes",
        "cardiac",
        "transportation",
        "interpreter",
    ]

    all_text = " ".join([d["title"].lower() + " " + " ".join(d["keywords"]) for d in catalog])
    for topic in required_topics:
        assert topic in all_text, f"Missing required topic in catalog: {topic}"

    for entry in catalog:
        assert "id" in entry
        assert "title" in entry
        assert "citation_key" in entry
        assert "summary" in entry
        assert "file_path" in entry
        doc_path = Path(entry["file_path"])
        assert doc_path.exists(), f"Document file missing: {doc_path}"

        content = doc_path.read_text(encoding="utf-8")
        assert len(content) > 500
        assert "# Hope Valley Health System" in content
        assert entry["citation_key"] in content
