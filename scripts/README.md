# scripts/

Bootstrap + dev helpers. Match NAT's `scripts/` directory in shape.

| Script | Purpose | Phase |
|--------|---------|-------|
| `test.sh`          | Run pytest with `PYTHONPATH` unset (ROS isolation) | 0 (live) |
| `bootstrap.sh`     | Install uv, sync workspace, verify Python 3.12 | 0 (stub) |
| `dev_smoke.sh`     | Bring up a minimal stack against fake Redis | 1 (stub) |
| `verify_contracts.sh` | Pytest target that round-trips `contracts/*.{schema.json,yaml}` against the Pydantic models | 1b |
