"""harness_registry: durable catalog of rewrite proposals.

Three tables (see docs/source/architecture/rewrite-registry.md):
    - rewrites: every proposal with trigger, captured window, OE iters,
      eval score, status (proposed/tested/promoted/rejected/retired).
    - skills_catalog: per-skill current version + lineage.
    - bt_trees_catalog: per-tree current version + lineage.

Promotion gate consumes rewrites with status=tested, applies the
delta rule from contracts/promotion.yaml, and emits
evt.skill.promoted / evt.tree.promoted.

Phase 3 implements. SQLite at runs/registry.db.
"""

__version__ = "0.2.0"
