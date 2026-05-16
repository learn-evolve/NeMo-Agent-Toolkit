# evolution/ extra deps (agent-branch-manager contribution)

When the Slow-Planner agent authors `evolution/pyproject.toml`, please fold in:

## Runtime deps

```
gitpython>=3.1,<4
pydantic>=2.6
```

`harness_control` (the spine) is already imported as the source of truth for
schemas / errors / config.

The Anthropic SDK is loaded **lazily** by `prompts/pr_v1.py` only when the
`stream_pr_text` helper is actually called — declaring it as an optional dep
is fine.

## Test deps

```
pytest>=8.0
```

## Notes

- The CLI requires `gh` on `PATH` for the live PR-open path; absent that, the
  `PRAgent` writes a `.pr-pending.md` and logs a warning.
- All git operations in the test-suite run against a `tmp_path` scratch repo
  created by `git init`; the live `innate-os` repo is never touched.
- Module layout owned by agent-branch-manager (do not re-author):
  - `harness_evolution/branch_manager.py`
  - `harness_evolution/pr_agent.py`
  - `harness_evolution/eval.py`
  - `harness_evolution/policies.py`
  - `harness_evolution/lora_promote.py`
  - `harness_evolution/prompts/pr_v1.py`
  - `tests/test_branch_manager.py`
  - `tests/test_pr_agent.py`
  - `tests/test_eval.py`
  - `tests/test_policies.py`
  - `tests/test_lora_promote.py`
  - `tests/conftest.py`
