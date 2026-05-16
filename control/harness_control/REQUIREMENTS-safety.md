# Safety-agent dependencies — to fold into top-level requirements

Runtime:
- `numpy>=1.24`
- `yourdfpy>=0.0.50` (optional; falls back to JSON anatomy when absent)

Test-time:
- `pytest>=7`

Notes:
- `yourdfpy` is lazy-imported by `harness_control.anatomy`. If the package
  is missing, the JSON-fallback path loads a minimal capsule schema; this
  is sufficient for tests but should be installed in production so URDF
  edits flow through automatically.
- `numpy` is currently only required transitively (typing of dense state).
  Add it explicitly so future predictive checks (fast SDF) don't introduce
  an implicit dependency.
- No new env vars beyond what `.env.example` already exposes
  (`HARNESS_SAFETY_PRESET`, `HARNESS_LET_IT_FAIL`, `HARNESS_CORD_*`,
  `HARNESS_SAFETY_FLOOR_Z_M`, `HARNESS_OBS_STALE_MS`).
