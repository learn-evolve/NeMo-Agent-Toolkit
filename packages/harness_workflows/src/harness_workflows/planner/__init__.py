"""High-tier planner — Mixture-of-Agents shape.

Three proposers run in parallel:
    1. ``codex_vlm_proposer`` — shells out to ``codex --yolo`` with the
       camera frame paths and recent obs; emits a textual scene
       description + a candidate skill-chain sketch. This is our VLM.
    2. ``nano_llm_proposer`` — fast Nemotron-nano via the LOW shim; emits
       a JSON skill-chain proposal anchored on the BT schema.
    3. ``reasoning_llm_proposer`` — slower reasoning LLM via the HIGH
       shim; emits a JSON skill-chain proposal with explicit rationale.

The three blocks fan in through NAT's ``parallel_executor`` and are
fused by an aggregator ``chat_completion`` agent into a single
``PlanResponse`` JSON.

Wired in ``configs/config.yml``. Python entry-points live in
``register.py``.
"""
