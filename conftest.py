"""Pytest bootstrap: make the repo root and any project-local dependency folder importable."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
_CANDIDATES = [ROOT / ".deps", ROOT.parent / "medextract-local-deps"]
if os.environ.get("MEDEXTRACT_DEPS"):
    _CANDIDATES.insert(0, Path(os.environ["MEDEXTRACT_DEPS"]))

for entry in (*_CANDIDATES, ROOT):
    if entry.is_dir() and str(entry) not in sys.path:
        sys.path.insert(0, str(entry))
