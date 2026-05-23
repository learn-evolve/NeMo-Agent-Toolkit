#!/usr/bin/env bash
set -euo pipefail
if [ -f "/home/jetson1/.learning-harness/env.sh" ]; then
  # shellcheck disable=SC1091
  . "/home/jetson1/.learning-harness/env.sh"
fi
cd "/home/jetson1/.learning-harness"
exec env HARNESS_ROOT=/home/jetson1/.learning-harness HARNESS_STATE=/home/jetson1/.learning-harness/state python3 /home/jetson1/skills/behavior-tree-runner/skill.py run-tree /home/jetson1/.learning-harness/trees/root.json --max-ticks 5000000 --tick-hz 10 --trace
