import json
import math
import re
from collections import Counter
from pathlib import Path

from packages.retrieval.models import PolicyChunk, SearchResult

STOPWORDS = {
    "a",
    "an",
    "the",
    "and",
    "or",
    "of",
    "to",
    "in",
    "on",
    "with",
    "for",
    "at",
    "by",
    "from",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "this",
    "that",
    "it",
    "must",
    "should",
    "all",
    "any",
    "as",
    "if",
    "not",
    "no",
    "can",
    "may",
}


def tokenize(text: str) -> list[str]:
    """Tokenize and filter text into lowercase alpha-numeric tokens."""
    # Model-authored queries often hyphenate phrases that policy prose writes with spaces.
    # Normalize both forms so `heart-failure` and `heart failure` have identical recall.
    normalized = re.sub(r"[-_]", " ", text.lower())
    tokens = re.findall(r"\b[A-Za-z0-9\.]{2,}\b", normalized)
    return [t for t in tokens if t not in STOPWORDS]


class BM25Engine:
    """Okapi BM25 lexical ranking engine for policy retrieval."""

    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.chunks: list[PolicyChunk] = []
        self.doc_len: list[int] = []
        self.avg_doc_len: float = 0.0
        self.doc_freqs: dict[str, int] = {}
        self.term_freqs: list[Counter] = []
        self.idf: dict[str, float] = {}

    def fit(self, chunks: list[PolicyChunk]) -> None:
        """Index a list of PolicyChunks."""
        self.chunks = chunks
        self.doc_len = []
        self.term_freqs = []
        self.doc_freqs = {}

        total_tokens = 0
        n_docs = len(chunks)

        for chunk in chunks:
            text = f"{chunk.document_title} {chunk.section_title} {chunk.content}"
            tokens = tokenize(text)
            counts = Counter(tokens)
            self.term_freqs.append(counts)
            length = len(tokens)
            self.doc_len.append(length)
            total_tokens += length

            for term in counts:
                self.doc_freqs[term] = self.doc_freqs.get(term, 0) + 1

        self.avg_doc_len = total_tokens / max(n_docs, 1)

        # Precompute IDF with smoothing
        self.idf = {}
        for term, freq in self.doc_freqs.items():
            self.idf[term] = math.log((n_docs - freq + 0.5) / (freq + 0.5) + 1.0)

    def search(self, query: str, top_k: int = 5, min_score: float = 0.1) -> list[SearchResult]:
        """Search the indexed chunks using BM25 ranking."""
        query_tokens = tokenize(query)
        if not query_tokens or not self.chunks:
            return []

        scores: list[float] = [0.0] * len(self.chunks)

        for term in query_tokens:
            if term not in self.idf:
                continue
            idf_val = self.idf[term]
            for idx, tf_dict in enumerate(self.term_freqs):
                freq = tf_dict.get(term, 0)
                if freq == 0:
                    continue
                doc_len = self.doc_len[idx]
                numerator = freq * (self.k1 + 1.0)
                denominator = freq + self.k1 * (
                    1.0 - self.b + self.b * (doc_len / max(self.avg_doc_len, 1e-6))
                )
                score_increment = idf_val * (numerator / denominator)

                # Title / Section title boost
                if term in self.chunks[idx].section_title.lower():
                    score_increment *= 1.5

                scores[idx] += score_increment

        ranked_indices = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)

        results: list[SearchResult] = []
        for idx in ranked_indices:
            score = scores[idx]
            if score < min_score:
                break
            chunk = self.chunks[idx]
            formatted_citation = f"{chunk.citation_key} {chunk.document_id} — {chunk.section_title}"
            results.append(
                SearchResult(
                    chunk=chunk,
                    score=score,
                    citation=formatted_citation,
                )
            )
            if len(results) >= top_k:
                break

        return results

    def save(self, file_path: Path) -> None:
        """Save the indexed chunks and metadata to a JSON file."""
        file_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": "1.0",
            "total_chunks": len(self.chunks),
            "avg_doc_len": self.avg_doc_len,
            "chunks": [c.to_dict() for c in self.chunks],
        }
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)

    @classmethod
    def load(cls, file_path: Path) -> "BM25Engine":
        """Load an indexed BM25 engine from a JSON file."""
        with open(file_path, encoding="utf-8") as f:
            payload = json.load(f)

        engine = cls()
        chunks = [PolicyChunk.from_dict(d) for d in payload.get("chunks", [])]
        engine.fit(chunks)
        return engine
