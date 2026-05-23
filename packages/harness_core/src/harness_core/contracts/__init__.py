"""Wire-level contracts (Pydantic models + channel/route/event registries).

Phase 1 ports the JSON Schemas under _legacy/contracts/*.schema.json
into Pydantic v2 models, preserving wire shapes exactly so the existing
/home/jetson1/skills/* clients keep working unmodified.

Channel name source of truth (mirrored from _legacy/contracts/channels.yaml,
_legacy/contracts/routes.yaml, _legacy/contracts/events.yaml) lives in
this package once Phase 1 lands. Until then those YAMLs remain authoritative.
"""
