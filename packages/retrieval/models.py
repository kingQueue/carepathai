from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class PolicyChunk:
    """A semantic chunk of a hospital policy or clinical guideline."""

    chunk_id: str
    document_id: str
    document_title: str
    citation_key: str
    section_title: str
    content: str
    category: str = "General"
    keywords: list[str] = field(default_factory=list)
    token_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PolicyChunk":
        return cls(**data)


@dataclass
class SearchResult:
    """Result returned by the retrieval engine."""

    chunk: PolicyChunk
    score: float
    citation: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk.chunk_id,
            "document_id": self.chunk.document_id,
            "document_title": self.chunk.document_title,
            "section_title": self.chunk.section_title,
            "citation": self.citation,
            "score": round(self.score, 4),
            "content": self.chunk.content,
        }
