"""Command line entrypoint for hospital policy document ingestion and index building.

Usage:
    python -m packages.retrieval.ingest --source data/policies
    python -m packages.retrieval.ingest --source data/policies --output data/index/policy_index.json
"""

import argparse
import sys
from pathlib import Path

from packages.retrieval.engine import BM25Engine
from packages.retrieval.models import PolicyChunk
from packages.retrieval.parser import parse_markdown_policy


def ingest_policies(source_dir: Path, output_file: Path, verbose: bool = True) -> int:
    """Ingest markdown policies from source_dir, chunk them, and save a BM25 index."""
    if not source_dir.exists() or not source_dir.is_dir():
        print(
            f"Error: Source directory '{source_dir}' does not exist or is not a directory.",
            file=sys.stderr,
        )
        return 1

    md_files = sorted(source_dir.glob("*.md"))
    if not md_files:
        print(f"Warning: No markdown files found in '{source_dir}'.", file=sys.stderr)
        return 1

    if verbose:
        print(f"Discovered {len(md_files)} policy documents in '{source_dir}'. Parsing chunks...")

    all_chunks: list[PolicyChunk] = []
    for file_path in md_files:
        chunks = parse_markdown_policy(file_path)
        all_chunks.extend(chunks)

    if verbose:
        print(f"Extracted {len(all_chunks)} semantic policy chunks with citation metadata.")

    # Build and fit the BM25 retrieval engine
    engine = BM25Engine()
    engine.fit(all_chunks)

    # Save to disk
    engine.save(output_file)

    if verbose:
        size_bytes = output_file.stat().st_size
        print(f"Successfully saved retrieval index to '{output_file}' ({size_bytes} bytes).")
        # Quick sanity probe
        sample_query = "medication reconciliation allergy penicillin"
        sample_results = engine.search(sample_query, top_k=2)
        print("\nSanity Check Retrieval Probe:")
        print(f"Query: '{sample_query}'")
        for idx, res in enumerate(sample_results, 1):
            print(f"  {idx}. [{res.score:.2f}] {res.citation}")

    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest hospital policies and build a searchable retrieval index."
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=Path("data/policies"),
        help="Directory containing policy markdown files (default: data/policies)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/index/policy_index.json"),
        help="Path where the retrieval index will be saved (default: data/index/policy_index.json)",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress informational stdout output",
    )

    args = parser.parse_args()
    exit_code = ingest_policies(
        source_dir=args.source,
        output_file=args.output,
        verbose=not args.quiet,
    )
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
