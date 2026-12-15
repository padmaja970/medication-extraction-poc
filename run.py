"""Convenience launcher for machines where a normal venv cannot be built.

Usage:  python run.py            (starts the web UI and opens the browser)

With a normal ``uv sync`` setup you can ignore this file and run
``uv run python -m medextract`` instead. On locked-down machines where a
project-local dependency folder was installed with ``uv pip install --target``,
it is picked up from (in order): ``MEDEXTRACT_DEPS``, ``./.deps``, or a
``medextract-local-deps`` folder next to the project directory.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _candidate_deps() -> list[Path]:
    candidates = [ROOT / ".deps", ROOT.parent / "medextract-local-deps"]
    env = os.environ.get("MEDEXTRACT_DEPS")
    if env:
        candidates.insert(0, Path(env))
    return candidates


for _deps in _candidate_deps():
    if _deps.is_dir():
        if str(_deps) not in sys.path:
            sys.path.insert(0, str(_deps))
        break
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from medextract.webapp import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
