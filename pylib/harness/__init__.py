"""harness — shared in-process utilities for skills and agents.

Two submodules:

  - `harness.narration`  : `Narration` class. Streams what a function is
    doing to the bus (`swarm.narration.text` / `swarm.narration.numeric`)
    and to stderr. Skills and agents import this at their entry point so
    LLM-backed agents and humans tailing `evt.log` can see live progress.

  - `harness.validators` : Validation primitives that return
    `(ok: bool, reason: str)`. Docstrings on skill/agent functions
    reference these by name so the calling agent knows precisely what
    determines success/failure.

Made importable by `pylib/` on PYTHONPATH (see env.sh) and by the
explicit `sys.path` shim at the top of each skill.py/agent.py.
"""

from .narration import Narration
from . import validators

__all__ = ["Narration", "validators"]
