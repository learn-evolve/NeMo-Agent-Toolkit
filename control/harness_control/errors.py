"""Harness error hierarchy. Every raised error in the harness derives from HarnessError."""

from __future__ import annotations


class HarnessError(Exception):
    """Base class for every error in the learning-harness."""


class SchemaError(HarnessError):
    """A pydantic model failed to validate or round-trip."""


class BusError(HarnessError):
    """Transport-layer (Redis / MQTT / in-memory bus) failure."""


class ShmError(HarnessError):
    """Shared-memory (tmpfs image-by-path) read/write/gc failure."""


class SafetyError(HarnessError):
    """A safety envelope check refused an action or interrupt was forced."""


class ConfigError(HarnessError):
    """Environment / yaml config is missing, malformed, or out of range."""


class IPCError(HarnessError):
    """File-IPC (Maildir to Claude/Codex) failed."""


class LLMError(HarnessError):
    """LocalLLM / cloud LLM call returned an invalid or late response."""


class PlanError(HarnessError):
    """PlanManager rejected an amendment or a plan failed validation."""


class InterruptError(HarnessError):
    """An interrupt could not be dispatched, resolved, or escalated."""
