"""Pin each cgr.dev base image in the given Dockerfiles to the digest its tag points at now.

    python scripts/pin_base_images.py Dockerfile ../healthcare_ops_mcp/Dockerfile
    python scripts/pin_base_images.py --check Dockerfile    # exit 1 if any FROM is unpinned

Builds then reproduce exactly, and a new upstream image (with new fixes or new vulnerabilities)
arrives only when this script is run and the result committed, scanned and released.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

FROM_LINE = re.compile(
    r"^(?P<prefix>FROM\s+)(?P<image>cgr\.dev/(?P<repo>[\w./-]+)):(?P<tag>[\w.-]+)"
    r"(?:@(?P<digest>sha256:[0-9a-f]{64}))?(?P<rest>.*)$",
    re.MULTILINE,
)
MANIFEST_TYPES = ", ".join(
    (
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    )
)


def _get(url: str, headers: dict[str, str], method: str = "GET"):
    request = urllib.request.Request(url, headers=headers, method=method)
    return urllib.request.urlopen(request, timeout=30)  # nosec B310 - fixed https registry


def resolve_digest(repo: str, tag: str) -> str:
    """Return the current manifest digest for cgr.dev/<repo>:<tag> (anonymous pull token)."""
    with _get(f"https://cgr.dev/token?scope=repository:{repo}:pull", {}) as response:
        token = json.loads(response.read())["token"]
    with _get(
        f"https://cgr.dev/v2/{repo}/manifests/{tag}",
        {"Authorization": f"Bearer {token}", "Accept": MANIFEST_TYPES},
        method="HEAD",
    ) as response:
        digest = response.headers.get("Docker-Content-Digest", "")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise RuntimeError(f"cgr.dev returned no digest for {repo}:{tag}")
    return digest


def pin(text: str, resolver=resolve_digest) -> tuple[str, list[str]]:
    changes: list[str] = []

    def replace(match: re.Match) -> str:
        digest = resolver(match["repo"], match["tag"])
        if digest != match["digest"]:
            changes.append(f"{match['image']}:{match['tag']} -> {digest}")
        return f"{match['prefix']}{match['image']}:{match['tag']}@{digest}{match['rest']}"

    return FROM_LINE.sub(replace, text), changes


def unpinned(text: str) -> list[str]:
    return [f"{m['image']}:{m['tag']}" for m in FROM_LINE.finditer(text) if not m["digest"]]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dockerfiles", nargs="+", type=Path)
    parser.add_argument("--check", action="store_true", help="only verify every FROM is pinned")
    args = parser.parse_args()
    status = 0
    for path in args.dockerfiles:
        text = path.read_text(encoding="utf-8")
        if args.check:
            missing = unpinned(text)
            if missing:
                print(f"{path}: unpinned base image(s): {', '.join(missing)}")
                status = 1
            continue
        updated, changes = pin(text)
        if changes:
            path.write_text(updated, encoding="utf-8", newline="\n")
        for change in changes or ["already up to date"]:
            print(f"{path}: {change}")
    return status


if __name__ == "__main__":
    sys.exit(main())
