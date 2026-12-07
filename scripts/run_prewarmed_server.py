from __future__ import annotations

import os
import sys
from pathlib import Path

import django
from django.core.management import execute_from_command_line

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()


def main() -> None:
    from packages.retrieval.service import get_retrieval_engine

    engine = get_retrieval_engine()
    print(f"Policy retrieval cache warmed with {len(engine.chunks)} chunks.", flush=True)
    execute_from_command_line(
        [
            str(PROJECT_ROOT / "manage.py"),
            "runserver",
            "127.0.0.1:8000",
            "--noreload",
            "--no-color",
        ]
    )


if __name__ == "__main__":
    main()
