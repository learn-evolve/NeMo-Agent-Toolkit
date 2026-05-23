"""BT observation layer.

Subscribes to evt.attempt.*, evt.log, and (once added) evt.bt.tick /
evt.bt.leaf.transition. Maintains a current-tree view consumable by
both the live_replanner and experiment_rewriter workflows.

The behavior_tree_runner itself lives at /home/jetson1/skills/
behavior-tree-runner and is out of scope for this rewrite (harness_only).
This observer is read-only with respect to the runner.
"""
