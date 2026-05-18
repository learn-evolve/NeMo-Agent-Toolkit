# Environment variable reference

Every `HARNESS_*` env var the system reads. Set in `env.sh` for permanent, in `.env` for per-deployment.

## Top-level layout

| Var | Default | What it does |
|---|---|---|
| `HARNESS_ROOT` | `~/.learning-harness` | Source-of-truth path. Set by `env.sh`; every skill/agent reads it via `os.environ.get("HARNESS_ROOT", default)`. |
| `HARNESS_SKILLS_ROOT` | `~/skills` | Where skills are discovered. Override to point at a vendored skills tree. |
| `HARNESS_AGENTS_ROOT` | `~/agents` | Where agents are discovered. |
| `HARNESS_SKILLS_PEER_ROOT` | `~/skills.peer` | Read-only clone of the peer bot's skills. |
| `HARNESS_AGENTS_PEER_ROOT` | `~/agents.peer` | Same for agents. |
| `HARNESS_BOT_COLOR` | `marswhite` | Selects which `${BOT_COLOR}-skills` / `${BOT_COLOR}-agents` repos are canonical. |
| `HARNESS_DRY_RUN` | unset | If `1`, many subcommands preview without executing. |

## Bus

| Var | Default | What |
|---|---|---|
| `HARNESS_REDIS_URL` | `redis://127.0.0.1:6379/0` | The bus. Override for Redis Sentinel / Cluster / remote test. |

## Models (LLM tiers)

| Var | Default | What |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | Direct env override; takes priority over the file. |
| `HARNESS_ANTHROPIC_API_KEY_FILE` | — | Path to file with API key (one line). Used by mid-corrector + HIGH agents. |
| `HARNESS_MID_MODEL` | `claude-haiku-4-5-20251001` | Mid-corrector's model. |
| `HARNESS_MID_MAX_TOKENS` | `512` | Output ceiling per mid-corrector tick. |
| `HARNESS_PLAN_AMEND_HZ` | `2.0` | Mid-corrector tick rate. |

## Trial / orchestration

| Var | Default | What |
|---|---|---|
| `HARNESS_EXP_ID` | unset | Default exp_id when bus messages don't carry one. |
| `HARNESS_EPISODE_WAIT_S` | `5.0` | How long `episode-close` waits for postmortem + bag.READY. |
| `HARNESS_BT_LLM_TIMEOUT_S` | `30.0` | How long an `llm_decision` leaf waits for a reply. |

## HuggingFace push

| Var | Default | What |
|---|---|---|
| `HF_TOKEN` | — | HuggingFace API token. Required for janitor push to actually run. |
| `HARNESS_HF_TOKEN_FILE` | — | Alternative — read token from a file. |
| `HARNESS_HF_NAMESPACE` | `marswhite-bot` | HF namespace for trial repos. Repo id: `${ns}/skill-<skill>-episodes`. |
| `HF_REPO_OVERRIDE` | unset | Force a single repo id (e.g. shared lab repo for everything). |
| `HARNESS_HF_OFF` | unset | If `1`, episode-close + janitor skip HF push (test mode). |
| `HARNESS_HF_PUSH_PER_TRIAL` | unset | If `1`, episode-close pushes immediately (escape hatch); janitor then only verify+prune. Default: defer to janitor. |

## Bag recorder

| Var | Default | What |
|---|---|---|
| `HARNESS_BAG_RECORD` | `1` | Set `0` to disable per-trial bagging. |
| `HARNESS_BAG_TOPICS` | (10-topic default list) | Comma-separated topic list, or `__ALL__` to record every topic. |
| `HARNESS_BAG_COMPRESS` | `zstd` | `zstd` or `off`. |
| `HARNESS_BAG_STORAGE` | `sqlite3` | `sqlite3` or `mcap` (if plugin installed). |
| `HARNESS_BAG_STOP_TIMEOUT_S` | `15` | How long bag-recorder.stop waits for `metadata.yaml` after SIGINT. |

## Stack components

| Var | Default | What |
|---|---|---|
| `CLAUDE_HOME` | `~/.claude` | Claude CLI install dir. |
| `OPENCLAW_HOME` | `~/.openclaw` | OpenClaw install dir. |
| `INNATE_OS_DIR` | `~/innate-os` | Robot OS — symlink-mounted as `~/.learning-harness/innate-os`. |
| `HARNESS_CLAUDE_INSTALL_CMD` | `npm install -g @anthropic-ai/claude-code` | Override the Claude installer (proxy, pinned version, etc.). |
| `HARNESS_OPENCLAW_INSTALL_CMD` | `npm install -g openclaw` | Same for openclaw. |
| `HARNESS_OPENCLAW_PREFIX` | unset | Vendored npm prefix for openclaw. |

## Bt-author

| Var | Default | What |
|---|---|---|
| `HARNESS_BT_AUTHOR_MODEL` | `claude-haiku-4-5-20251001` | v2 only — bt-author's default model for refinement. |

## OpenEvolve

| Var | Default | What |
|---|---|---|
| `HARNESS_OE_OUTPUTS_ROOT` | `runs/oe` | Where OE run dirs land. |
| `OE_*` | (project-specific) | See `oe-skills/*/config.yaml`. |

## Foxglove

| Var | Default | What |
|---|---|---|
| `FOXGLOVE_PORT` | `8765` | Bridge port for live visualization. |

## Setting the right things to actually run

Bare minimum to launch the real BT (`harness start`):

```sh
export ANTHROPIC_API_KEY="$(cat ~/.learning-harness/state/secrets/anthropic.txt)"
export HF_TOKEN="$(cat ~/.learning-harness/state/secrets/hf.txt)"
# Optional:
export HARNESS_BAG_RECORD=1                # default; explicit for clarity
export HARNESS_PLAN_AMEND_HZ=2.0           # default
export HARNESS_HF_NAMESPACE=marswhite-bot  # default; override per lab
```

For debugging without API spend:

```sh
unset ANTHROPIC_API_KEY                    # mid-corrector narrates anthropic_unauth, skips ticks
export HARNESS_HF_OFF=1                    # janitor skips push, only writes index.json
export HARNESS_DRY_RUN=1                   # many CLI verbs preview only
```

For an OpenEvolve-only workflow:

```sh
harness claude-shim up                     # OpenAI-compatible facade
harness oe run plan                        # uses oe-skills/plan/{initial_program.md, evaluator.py, config.yaml}
```
