"""Shell-free production container startup for the distroless runtime."""

from __future__ import annotations

import os
import sys


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

    import django
    from django.core.management import call_command

    django.setup()
    call_command("migrate", interactive=False, verbosity=1)

    # The Cloud Run Job "carepath-release-gate" runs this image with the single argument
    # "release-gate": score the release and exit non-zero when the gate fails.
    if sys.argv[1:] == ["release-gate"]:
        call_command("release_gate")
        return

    port = os.environ.get("PORT", "8080")
    if not port.isdecimal() or not 1 <= int(port) <= 65535:
        raise RuntimeError("PORT must be an integer from 1 through 65535.")
    # Static executable and arguments; execv avoids a shell and its interpolation surface.
    os.execv(  # nosec B606
        sys.executable,
        [
            sys.executable,
            "-m",
            "gunicorn",
            "config.wsgi:application",
            "--bind",
            f"0.0.0.0:{port}",
            "--workers",
            "2",
            "--threads",
            "4",
            "--timeout",
            "360",
        ],
    )


if __name__ == "__main__":
    main()
