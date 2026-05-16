"""harness_control.sft — SFT/DPO parquet builder + Ollama adapter swap (§17.2-17.4).

`SFTBuilder` consumes per-trial `llm_traces.jsonl` and attempt outcomes and
emits a training-ready parquet matching §39.1.b. `AdapterSwap` talks to the
local Ollama HTTP API to create / hot-swap / rollback per-skill LoRA adapters.
"""

from __future__ import annotations

from .adapter_swap import AdapterSwap, render_modelfile
from .builder import DPOPair, SFTBuilder, SFTRow

__all__ = [
    "AdapterSwap",
    "DPOPair",
    "SFTBuilder",
    "SFTRow",
    "render_modelfile",
]
