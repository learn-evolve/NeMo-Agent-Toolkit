# Run workflows

Phase 1c lands the `harness` CLI. Until then run the robot from the
last stable production branch:

```sh
git checkout production-grade-2026-05-23
./bin/harness up --with-motion
```

Inspect the bus while it runs:

```sh
redis-cli psubscribe 'evt.*'
```

Tail an in-flight trial dir:

```sh
ls runs/<exp>/<trial>/
```

After Phase 1c:

```sh
harness up               # without motion (LLM stack + bridge only)
harness up --with-motion # full stack
harness down
harness ingest <bundle>  # send a Codex/Claude bundle to the planner
```

Or call NAT directly — every harness verb is also registered as a NAT
CLI plugin:

```sh
nat up --with-motion
nat start fastapi --config_file packages/harness_workflows/planner/configs/dev.yml
```
