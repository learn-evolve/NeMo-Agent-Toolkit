# scripts/

Bootstrap + dev helpers. Match NAT's `scripts/` directory in shape.

| Script | Purpose | Phase |
|--------|---------|-------|
| `bootstrap.sh`     | Install uv, sync workspace, verify Python 3.12 | 0 (stub) |
| `dev_smoke.sh`     | Bring up a minimal stack against fake Redis      | 1 |
| `port_legacy.sh`   | Helper that diffs `_legacy/contracts/*.yaml` vs current Pydantic models | 1 |
