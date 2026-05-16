"""Pytest conftest: make the evolution/ source importable without an install.

Adds evolution/ (the parent of harness_evolution/) to sys.path so the tests
run identically whether or not pyproject.toml has been authored yet.
"""

from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_EVO_ROOT = _HERE.parent
if str(_EVO_ROOT) not in sys.path:
    sys.path.insert(0, str(_EVO_ROOT))
