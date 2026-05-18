# Legacy subtrees (pre-continuous-planner)

These BT subtrees call **blocking** `pick_block` / `arm_move_to_xyz` skill
leaves and were written before the harness adopted the continuous-planner
architecture. In the current model:

- The continuous services (`task_filter_node`, `sampling_controller`,
  `base_explore`, `vlm_depth_guide`, `goal_router`, `task_supervisor`,
  plus the cloud nodes in `innate-os/ros2_ws/src/cloud/`) are the real
  planner. They run forever and react to small bus messages.
- The BT planner (`bt-runner`) **signals** them via `ctl.task.set`,
  `ctl.goal.override`, `ctl.trial.start/go/stop` and **observes** them via
  `bus_wait` on `ctl.task.complete`, `evt.task.progress`, `evt.stuck.detected`.
- The BT must never call a blocking pick/arm skill leaf — that is the wrong
  layer.

The canonical event-driven trial subtree is `subtrees/trial-loop.json`
(`tree_id: subtree/trial-loop/v3-event-driven`).

These files are kept for reference only. They will fail BT validation if
loaded against the schema's strict `additionalProperties: false` rules
(some used non-standard keys like `_comment`, `break_on`, `max_attempts`),
and even when they pass schema they don't fit the architecture anymore.

Do not extend or modify them. Author new subtrees against the event-driven
pattern in `trial-loop.json`.
