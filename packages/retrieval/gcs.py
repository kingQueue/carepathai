from __future__ import annotations

from dataclasses import dataclass

from carepath.security.prompt_injection import UnsafeDocumentError
from packages.retrieval.models import PolicyChunk
from packages.retrieval.parser import parse_policy_text


@dataclass(frozen=True)
class GCSRetrievalConfig:
    bucket: str
    prefix: str = "policies/"
    max_documents: int = 100
    max_document_bytes: int = 1_000_000
    timeout_seconds: float = 10.0

    def __post_init__(self):
        if not self.bucket or "/" in self.bucket or self.bucket.startswith("gs://"):
            raise ValueError("SOURCE_DOCUMENT_BUCKET must be a bare Cloud Storage bucket name.")
        if self.prefix.startswith("/") or ".." in self.prefix.split("/"):
            raise ValueError("POLICY_DOCUMENT_PREFIX must be a safe object prefix.")
        if not 1 <= self.max_documents <= 500:
            raise ValueError("POLICY_MAX_DOCUMENTS must be between 1 and 500.")
        if not 1024 <= self.max_document_bytes <= 5_000_000:
            raise ValueError("POLICY_MAX_DOCUMENT_BYTES must be between 1KB and 5MB.")


class GCSBucketPolicySource:
    """Load a bounded Markdown policy corpus from one configured private bucket prefix."""

    def __init__(self, config: GCSRetrievalConfig, *, client=None):
        self.config = config
        if client is None:
            from google.cloud import storage

            client = storage.Client()
        self.client = client

    def load_chunks(self) -> list[PolicyChunk]:
        try:
            blobs = self.client.list_blobs(
                self.config.bucket,
                prefix=self.config.prefix,
                timeout=self.config.timeout_seconds,
            )
            chunks: list[PolicyChunk] = []
            document_count = 0
            for blob in blobs:
                if not blob.name.casefold().endswith((".md", ".txt")):
                    continue
                document_count += 1
                if document_count > self.config.max_documents:
                    raise OSError("The configured policy document limit was exceeded.")
                if blob.size is not None and blob.size > self.config.max_document_bytes:
                    raise OSError("A policy document exceeded the configured byte limit.")
                content = blob.download_as_text(
                    encoding="utf-8",
                    timeout=self.config.timeout_seconds,
                    if_generation_match=blob.generation,
                )
                if len(content.encode("utf-8")) > self.config.max_document_bytes:
                    raise OSError("A policy document exceeded the configured byte limit.")
                chunks.extend(parse_policy_text(content, source_name=blob.name))
            if not chunks:
                raise OSError("No supported policy documents were found in the configured prefix.")
            return chunks
        except UnsafeDocumentError as exc:
            raise OSError("A policy document was quarantined by the safety scanner.") from exc
        except OSError:
            raise
        except Exception as exc:
            raise OSError("The configured policy bucket could not be loaded.") from exc
