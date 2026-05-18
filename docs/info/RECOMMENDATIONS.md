# Recommendations — innate-inc repo integration

Generated 2026-05-17 from an inventory of `github.com/innate-inc`'s public
repos vs. what is currently in `~/innate-os/ros2_ws/src/` and what is
already a harness ref.

## TL;DR

- **Added as harness refs (safe; live in `.learning-harness/`)**:
  `graspgen`, `innate-uninavid`, `behavior-examples`, `act`,
  `ros-websocket`, `mars-firmware`, `robohacks-utils`.
  All seven are auto-synced by `harness refs sync`.
- **Recommend cloning into `innate-os/ros2_ws/src/`** (touches live tree —
  confirm before any of these): `behavior-examples` (as
  `brain/behavior_examples`), `ros-websocket` (only if you want a lighter
  ROS↔WebSocket gateway than rosbridge).
- **Recommend keeping as refs only**: everything else. Either it's not a
  ROS package (`act`, `graspgen`, `mars-firmware`, `habitat-*`,
  `robohacks-utils`) or it already has a client stub inside innate-os
  (`innate-uninavid`'s ROS client is at
  `ros2_ws/src/cloud/innate_uninavid`).

---

## Full table

| innate-inc repo      | What it is                                       | In innate-os today? | Recommended placement |
| -------------------- | ------------------------------------------------ | ------------------- | --------------------- |
| innate-os            | The robot OS itself                              | YES (this tree)     | — |
| docs                 | Mintlify documentation source                    | no                  | Skip — redundant with `innate-docs` ref. |
| innate-docs          | Published docs site source                       | as ref              | Already a ref. |
| web-docs             | Pinned docs site                                 | no                  | Skip — same content as `docs` / `innate-docs`. |
| ACT                  | Manipulation policy training code                | no (checkpoints referenced by skills like `pick_socks`) | **Ref** (added). Belongs alongside harness, not on the bot. Use to retrain policies and drop the resulting `.pth` into `~/innate-os/skills/<name>/`. |
| GraspGen             | RGB-D grasping demo via ROS Bridge               | no                  | **Ref** (added). README says "running off robot", so keep external. Pulls in SAM2 + GraspGen weights (large). |
| innate-uninavid      | VLN inference server (WebSocket)                 | client only (`brain/innate_uninavid`) | **Ref** (added). Run as a Docker service either on the Jetson or off-board; bot points at `ws://<host>:9000`. |
| behavior-examples    | Library of BASIC behaviors                       | no                  | **Ref** (added) **and** consider cloning into `innate-os/ros2_ws/src/brain/` so the agents can chain them. Decision needed. |
| ros-websocket        | Lighter WebSocket gateway for ROS2 (C++, 4 ⭐)  | no (rosbridge in use) | **Ref** (added). Drop-in candidate for replacing `rosbridge_server` in `maurice_control`. Lower latency / cleaner for the app's traffic. |
| mars-firmware        | C++ firmware for Jetson↔hardware PCB             | no                  | **Ref** (added). Informational only; flashed via separate tooling. |
| habitat-lab          | Fork of FB Research embodied-AI training         | no                  | Skip for now — huge (673 forks of upstream), useful only if you do sim training. Add later if needed. |
| habitat-sim          | Embodied-AI simulator                            | no                  | Same — skip unless training in sim. |
| L3MVN                | LLM-based visual nav baseline                    | no                  | Skip — research baseline; only add if comparing against Uni-NaVid. |
| robohacks-utils      | Misc utility library                             | no                  | **Ref** (added). Low-cost; useful when hacking. |
| nfc-test-app         | NFC test app                                     | no                  | Skip — niche. |
| .github              | Org config                                       | no                  | Skip. |

## Concrete next steps

1. **Decide**: clone `behavior-examples` into
   `innate-os/ros2_ws/src/brain/behavior_examples`? It would make its
   skills loadable through innate's existing skill discovery. Cost: adds
   a dependency to the bot's build. (Recommended: yes.)
2. **Decide**: swap `rosbridge_server` for `innate-inc/ros-websocket`
   in `maurice_control`? Cost: a C++ build + small refactor of the
   websocket bring-up; benefit: lower latency for the app. (Recommended:
   evaluate only, do not switch until benchmarked.)
3. **Out of scope for the harness** but useful: install GraspGen on
   your dev workstation (it's CUDA-heavy) and point it at the bot via
   `ws://<robot-ip>:9090` (rosbridge) or `:8765` (foxglove bridge) —
   gives you a 3D grasp planner you can drive interactively.
