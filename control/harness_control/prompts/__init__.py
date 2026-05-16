"""Prompt-template package for the local-LLM tier (planning §26).

Each version-pinned module exposes a `render(...)` callable returning a string.
"""

from harness_control.prompts.worker_v1 import render as render_worker_v1

__all__ = ["render_worker_v1"]
