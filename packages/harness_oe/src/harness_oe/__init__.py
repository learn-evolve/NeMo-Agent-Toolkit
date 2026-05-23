"""harness_oe: OpenEvolve wrapper.

OE projects live under projects/ (moved from .learning-harness/oe/
in Phase 3). The runner module exposes them as awaitable NAT
functions that experiment_rewriter calls during its slow loop.
"""

__version__ = "0.2.0"
