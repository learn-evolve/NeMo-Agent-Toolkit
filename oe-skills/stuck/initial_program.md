<!--
  initial_program.md — seed debug plan for `harness oe stuck`.

  Context bundle dropped by oe_gather_context.py lives at:
    ~/.learning-harness/oe-skills/stuck/context/
        manifest.json           — index + summary stats
        note.txt                — operator note (may be empty)
        recent_failures.md      — last N failing trials (skill, reason, paths)
        already_tried.md        — postmortem proposals already attempted
        narration_tail.txt      — recent narration tail
        trials/<id>/            — trial.json + tail of log/narration/actions/llm_traces

  You (the LLM driving each oe iteration) have Read/Bash/WebSearch/WebFetch
  tools available. Use them to read the bundle, grep the harness source
  tree, search the web for similar bug reports, and *refine* the plan
  below. The evaluator rewards specific file paths, concrete commands,
  and not repeating already-tried approaches.
-->

# Debug plan — we are stuck (seed)

## Status

We have been failing the same task multiple times in a row. The harness
captured recent failures into `context/recent_failures.md` and the
already-tried postmortem proposals into `context/already_tried.md`.
The operator note (if any) is in `context/note.txt`.

## 1. Root-cause hypothesis

Most likely: the `wave` skill failed during the smoke test because the
trial executor closed the run without a successful skill result in
`/home/jetson1/.learning-harness/runs/exp-final/trials/final-t1`.
Alternatives, ranked lower: the arm stack was not reachable when `wave`
started; the trial log was incomplete because episode-close ran before
sidecars flushed; the high-postmortem route did not produce a proposal.

## 2. Why prior attempts failed

`context/already_tried.md` reports no proposal, summary, or JSON Patch
artifacts yet, so there is no evidence that an automated repair was tried.
The next iteration should first separate skill failure from logging or
postmortem failure instead of re-running the same trial blindly.

## 3. Concrete next steps (not previously tried)

1. Inspect `/home/jetson1/.learning-harness/runs/exp-final/trials/final-t1/trial.json`
   and `log.jsonl` with `python3 -m json.tool` plus `tail -n 200` to capture
   the exact `wave` exit reason and any `evt.log` error.
2. Run `harness bt validate ~/.learning-harness/learning-harness/root.json`
   and `harness status` to confirm the orchestration layer was valid before
   blaming the skill.
3. Publish a manual postmortem trigger with `redis-cli publish
   ctl.agent.high-postmortem.invoke '{"trial_id":"final-t1"}'`, then check
   whether `summary.md`, `proposal.md`, or `proposal.diff` appear under the
   trial directory.

Each step must be reproducible from this document alone. Reference real
paths under `~/.learning-harness/`, `~/skills/`, `~/agents/`, or
`~/innate-os/`.

## 4. Cloud log shipping (send sensor data home for parsing)

When the local context is insufficient, ship sensor logs to the cloud
for offline parsing and summarisation:

- **Bag captures:** `ros2 bag record -o ~/.learning-harness/runs/<trial>/bag /tf /tf_static /joint_states /camera/* /scan` for ~30 s spanning a reproduction of the failure.
- **Episode pack:** the existing `~/skills/episode-close/skill.py` already pushes `~/.learning-harness/runs/<trial>/episode.h5` to HuggingFace. Force a push for the most recent failure with `harness episode close ~/.learning-harness/runs/<trial>/`.
- **Narration + traces:** `~/.learning-harness/runs/<trial>/narration.jsonl` and `llm_traces.jsonl` go up via the same `hf` skill (`harness hf trial <dir>`).
- **Cloud-side parsing:** a high-postmortem/debugging agent or external review session should:
  1. Diff the failing trial's `log.jsonl` against the last *successful* trial of the same skill.
  2. Cluster failure reasons across the last 50 trials with the same `spec.skill`.
  3. Return a JSON Patch against the active behavior tree (schema: `~/.learning-harness/contracts/bt.schema.json`).

State which of the above is most useful for *this* failure and the
exact `harness …` commands to run.

## 5. Web-search & web-fetch debugging

For library-level errors (ROS 2, BehaviorTree.CPP, MoveIt, dependencies),
use the available tools:

- **WebSearch** the exact error string verbatim (in quotes). Filter to the
  last 2 years and the relevant project's name.
- **WebFetch** for any GitHub issue, ROS Answers thread, or upstream
  CHANGELOG that looks load-bearing. Cite the URL in this plan.
- **Cross-check** library versions: `ros2 pkg version <pkg>`,
  `dpkg -l | grep <pkg>`, `pip show <pkg>`. Note version in this plan
  so future runs can spot version drift.

For each external source consulted, add a bullet under §5 with: URL,
one-line summary, and what to try because of it. Do not paste large
external snippets — link instead.

## 6. Verification

How will we know the fix worked?

- The fix works when `trial.json` for the next `wave` smoke run records
  `outcome: "success"`, `evt.log` contains a matching `ctl.trial.stop`, and
  `swarm.narration.numeric` has no new failure metric for the same trial id.

## 7. Escalation

If none of §3 work after one more iteration:

- If the next run still fails, stop the experiment with `harness learn stop`,
  push the full trace using `harness hf trial
  ~/.learning-harness/runs/exp-final/trials/final-t1`, and hand the HF URL
  plus `context/recent_failures.md` to a cloud debugging session.
