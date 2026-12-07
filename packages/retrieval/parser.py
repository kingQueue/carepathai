import re
from pathlib import Path

from carepath.security.prompt_injection import require_safe_document
from packages.retrieval.models import PolicyChunk


def _extract_meta(text: str, label: str) -> str:
    """Extract metadata value from lines like '**Document ID:** POL-001'."""
    pattern = rf"\*\*{re.escape(label)}:\*\*\s*([^\n|]+)"
    match = re.search(pattern, text)
    return match.group(1).strip() if match else ""


def parse_policy_text(content: str, *, source_name: str) -> list[PolicyChunk]:
    """Parse untrusted policy text after the prompt-injection safety boundary."""
    content = require_safe_document(content)
    source_stem = Path(source_name).stem

    doc_id = _extract_meta(content, "Document ID") or source_stem
    title = _extract_meta(content, "Title") or source_stem.replace("_", " ").title()
    citation_key = _extract_meta(content, "Citation Reference")
    if not citation_key:
        citation_match = re.search(r"\[(HVHS-[A-Z0-9\.\-\s§]+)\]", content)
        citation_key = citation_match.group(0) if citation_match else f"[{doc_id}]"

    department = _extract_meta(content, "Department") or "General"

    # Split on markdown headers: ## or ###
    sections = re.split(r"\n(?=##+\s+)", content)
    chunks: list[PolicyChunk] = []

    for idx, section in enumerate(sections):
        section_clean = section.strip()
        if not section_clean:
            continue

        lines = section_clean.split("\n")
        first_line = lines[0].strip()

        if first_line.startswith("#"):
            section_title = re.sub(r"^#+\s*", "", first_line)
        else:
            section_title = f"Overview & Background (Part {idx + 1})"

        # Derive keywords from section title and headings
        keywords = [
            w.lower()
            for w in re.findall(r"\b[A-Za-z]{3,}\b", section_title)
            if w.lower() not in {"and", "the", "for", "with", "policy"}
        ]

        chunk_id = f"{doc_id}_s{idx + 1}"
        token_count = len(section_clean.split())

        chunks.append(
            PolicyChunk(
                chunk_id=chunk_id,
                document_id=doc_id,
                document_title=title,
                citation_key=citation_key,
                section_title=section_title,
                content=section_clean,
                category=department,
                keywords=keywords,
                token_count=token_count,
            )
        )

    return chunks


def parse_markdown_policy(file_path: Path) -> list[PolicyChunk]:
    """Parse a hospital policy markdown document into semantic chunks."""
    return parse_policy_text(
        file_path.read_text(encoding="utf-8"), source_name=file_path.name
    )
