# Run workflows

Phase 1 lands the `harness` CLI. Until then:

```sh
# Bring up the robot stack (legacy path)
./_legacy/bin/harness up --with-motion

# Inspect the bus
redis-cli psubscribe 'evt.*'

# Tail a trial dir
ls runs/<exp>/<trial>/
```

After Phase 1:

```sh
harness up               # without motion (LLM stack + bridge only)
harness up --with-motion # full stack
harness down
harness ingest <bundle>  # send a Codex/Claude bundle to the planner
```
