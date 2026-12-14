"""Check the policy set, then publish it to the policy bucket. Dry run unless --apply is given.

    .venv/Scripts/python scripts/publish_policies.py                 # checks + show the diff
    .venv/Scripts/python scripts/publish_policies.py --apply         # checks + upload changes

The live app reads every Markdown file under the bucket prefix and serves it after its policy
cache refreshes, so this is the reviewed path for policy changes instead of a raw copy:

1. every policy passes the prompt-injection scan and has a Document ID and Citation Reference;
2. no two files claim the same Document ID (an old copy left beside a new one);
3. every release-gate case still finds its required policies in the top 3 (BM25, offline);
4. only new or changed files are uploaded, each with a generation precondition, so a
   concurrent upload is never silently overwritten. Files missing locally are reported, never
   deleted. With bucket versioning on, every replaced version stays recoverable.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")


def check_policies(folder: Path, cases_file: Path) -> list[str]:
    """Return a list of problems; empty means the set is safe to publish."""
    from carepath.security.prompt_injection import UnsafeDocumentError
    from packages.retrieval.engine import BM25Engine
    from packages.retrieval.parser import parse_policy_text

    problems: list[str] = []
    chunks = []
    owners: dict[str, list[str]] = defaultdict(list)
    for path in sorted(folder.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        for label in ("Document ID", "Citation Reference"):
            if f"**{label}:**" not in text:
                problems.append(f"{path.name}: missing **{label}:**")
        try:
            parsed = parse_policy_text(text, source_name=path.name)
        except UnsafeDocumentError as exc:
            problems.append(f"{path.name}: rejected by the prompt-injection scan ({exc})")
            continue
        if parsed:
            owners[parsed[0].document_id].append(path.name)
        chunks.extend(parsed)
    for document_id, files in owners.items():
        if len(files) > 1:
            problems.append(f"{document_id} appears in more than one file: {', '.join(files)}")
    if not chunks:
        return problems + [f"No policies found in {folder}"]

    engine = BM25Engine()
    engine.fit(chunks)
    cases = json.loads(cases_file.read_text(encoding="utf-8"))["cases"]
    for case in cases:
        top = {hit.chunk.document_id for hit in engine.search(case["retrieval_query"], top_k=3)}
        missing = [source for source in case["required_sources"] if source not in top]
        if missing:
            problems.append(f"gate case {case['case_id']} no longer finds {', '.join(missing)}")
    return problems


def local_md5(path: Path) -> str:
    return base64.b64encode(hashlib.md5(path.read_bytes(), usedforsecurity=False).digest()).decode()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, default=ROOT / "data" / "documents")
    parser.add_argument("--bucket", default="carepath_ai_policy_bucket")
    parser.add_argument("--prefix", default="policies/")
    parser.add_argument("--project", default="carepathai-516523")
    parser.add_argument(
        "--cases", type=Path, default=ROOT / "data" / "evaluations" / "v2-cloud" / "cases.json"
    )
    parser.add_argument("--apply", action="store_true", help="upload; otherwise only report")
    args = parser.parse_args()

    import django

    django.setup()
    problems = check_policies(args.source, args.cases)
    if problems:
        print("Not published. Fix these first:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"Checks passed for {args.source}.")

    from google.cloud import storage

    bucket = storage.Client(project=args.project).bucket(args.bucket)
    remote = {
        blob.name[len(args.prefix) :]: blob
        for blob in bucket.list_blobs(prefix=args.prefix)
        if not blob.name.endswith("/")
    }
    local = sorted(
        path for path in args.source.iterdir() if path.suffix in {".md", ".json"} and path.is_file()
    )
    changes = []
    for path in local:
        blob = remote.get(path.name)
        if blob is None:
            changes.append(("new", path, 0))
        elif blob.md5_hash != local_md5(path):
            changes.append(("changed", path, blob.generation))
    for name in sorted(set(remote) - {path.name for path in local}):
        print(f"  only in bucket (left as is): {name}")
    if not changes:
        print("Bucket already matches; nothing to upload.")
        return 0
    for kind, path, _generation in changes:
        print(f"  {kind}: {path.name}")
    if not args.apply:
        print("Dry run. Re-run with --apply to upload.")
        return 0
    for _kind, path, generation in changes:
        content_type = "application/json" if path.suffix == ".json" else "text/markdown"
        bucket.blob(args.prefix + path.name).upload_from_filename(
            str(path), content_type=content_type, if_generation_match=generation
        )
    print(f"Uploaded {len(changes)} file(s). The app serves them after its policy cache refreshes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
