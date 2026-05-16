# Extra deps for the bus/shm/swarm-bridge tier

The integration step that owns `control/pyproject.toml` should fold these in.

## Runtime
- `redis >= 5,<6` — sync redis-py client for `RedisBus`.
- `paho-mqtt >= 2,<3` — MQTT client for `SwarmBridge` (uses
  `CallbackAPIVersion.VERSION2`; falls back to v1 if unavailable).

## Test (extras)
- `fakeredis >= 2,<3` — in-process Redis for `test_bus_redis.py`.

Suggested `pyproject.toml` snippet:

```toml
[project]
dependencies = [
    "redis>=5,<6",
    "paho-mqtt>=2,<3",
    "pydantic>=2,<3",
]

[project.optional-dependencies]
test = [
    "pytest>=7",
    "fakeredis>=2,<3",
]
```

No edits were made to an existing `pyproject.toml`. If none exists at
integration time, a minimal stub is also produced as
`control/pyproject.toml.swarm-deps.toml`.
