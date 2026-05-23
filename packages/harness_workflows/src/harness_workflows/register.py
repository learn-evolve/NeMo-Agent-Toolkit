"""NAT component registration entry point for harness workflows.

NAT loads this module through the ``nat.components`` entry-point group.
Imports below intentionally exist for their ``@register_function`` side
effects.
"""

from __future__ import annotations

from harness_workflows import _eager_register, nat_smoke as nat_smoke

_eager_register()

__all__ = ["nat_smoke"]
