# harness-control (Spine)

The Spine package for the learning-harness. Provides the canonical pydantic v2 schemas,
ABC `typing.Protocol`s, channel-name constants, env-driven config, ULID/ID helpers,
custom error hierarchy, and in-memory test fixtures (`InMemoryBus`, `FakeClock`).

All other agents import from `harness_control` and never invent their own schemas,
channel strings, or error types.

See `~/.learning-harness/planning.md` §24.1 for the Spine layout.
