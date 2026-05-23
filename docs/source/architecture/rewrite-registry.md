# Rewrite registry

The registry is the durable memory of every rewrite proposal. Without
it, successful experiments evaporate at episode close and the
operator has no leverage to revert a bad promotion.

It is owned by `packages/harness_registry/`, backed by SQLite at
`runs/registry.db` (single-writer, multi-reader; the promotion gate
serializes writes).

## Schema

```sql
CREATE TABLE rewrites (
    id                   INTEGER PRIMARY KEY,
    trigger_kind         TEXT NOT NULL CHECK (trigger_kind IN ('streak', 'episode', 'operator')),
    trigger_payload_ref  TEXT NOT NULL,           -- path under runs/<exp>/triggers/<id>.json
    captured_window_ref  TEXT NOT NULL,           -- path under runs/<exp>/windows/<id>/
    artifact_kind        TEXT NOT NULL CHECK (artifact_kind IN ('tree', 'skill', 'prompt')),
    artifact_path        TEXT NOT NULL,           -- trees/proposed/<id>.json or /home/jetson1/skills/<name>/v<n>/
    parent_artifact_id   INTEGER REFERENCES rewrites(id),
    oe_iters             INTEGER NOT NULL DEFAULT 0,
    oe_score             REAL,
    eval_score           REAL,
    status               TEXT NOT NULL CHECK (status IN ('proposed', 'tested', 'promoted', 'rejected', 'retired')),
    created_at           TEXT NOT NULL,           -- ISO 8601
    promoted_at          TEXT,
    retired_at           TEXT
);

CREATE INDEX idx_rewrites_status        ON rewrites(status);
CREATE INDEX idx_rewrites_artifact_kind ON rewrites(artifact_kind);
CREATE INDEX idx_rewrites_created_at    ON rewrites(created_at);

CREATE TABLE skills_catalog (
    skill_name           TEXT PRIMARY KEY,
    current_rewrite_id   INTEGER REFERENCES rewrites(id),
    last_eval_score      REAL,
    promotion_count      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE bt_trees_catalog (
    tree_name            TEXT PRIMARY KEY,
    current_rewrite_id   INTEGER REFERENCES rewrites(id),
    current_path         TEXT NOT NULL,
    last_eval_score      REAL,
    promotion_count      INTEGER NOT NULL DEFAULT 0
);
```

## Lifecycle

```{mermaid}
stateDiagram-v2
    [*] --> proposed: experiment_rewriter writes row
    proposed --> tested: skill_tester emits eval_score
    tested --> promoted: gate passes
    tested --> rejected: gate fails
    promoted --> retired: superseded by later promotion
    rejected --> retired: cleanup window expires
    retired --> [*]
```

## Promotion gate

The gate (`packages/harness_registry/.../promotion.py`) consumes rows
with `status=tested` and applies a delta rule defined in
`contracts/promotion.yaml` (created in Phase 3):

```yaml
defaults:
  delta: 0.05            # require 5% improvement over current
  min_eval_samples: 3
artifact_overrides:
  tree:
    delta: 0.10          # trees need 10% to flip
  skill:
    delta: 0.05
trigger_overrides:
  operator:
    delta: 0.00          # operator-triggered: any improvement promotes
```

On pass, the gate:

1. Updates the relevant catalog row (`current_rewrite_id`,
   `last_eval_score`, `promotion_count += 1`).
2. For trees: copies/symlinks `trees/proposed/<id>.json` to
   `trees/promoted/<tree_name>.json`.
3. For skills: marks the new version directory as `current` via a
   symlink under `/home/jetson1/skills/<name>/current` (additive;
   does not modify the skill code itself).
4. Publishes `evt.tree.promoted` / `evt.skill.promoted` with
   `{rewrite_id, prev_score, new_score, artifact_path}`.

## Why SQLite, not Redis

- Redis pub/sub has no buffer (see
  [bus-contracts](bus-contracts.md)); the registry must survive
  subscriber restarts.
- SQLite supports indexed queries the gate needs (`status=tested
  ORDER BY created_at`) without us building a query layer.
- One file under `runs/` is easy to back up alongside trials.
- `runs/` is excluded from HF dataset push, so the registry stays
  private even when episodes get pushed.

## CLI

Phase 3 ships `harness registry` with three verbs:

```sh
harness registry list --status proposed --artifact tree
harness registry show <rewrite_id>
harness registry retire <rewrite_id> --reason "regressed manipulation"
```

Promotion is gate-driven, not CLI-driven, so operators can audit but
not bypass it. (Future: `--operator-promote` after a HITL review
step.)
