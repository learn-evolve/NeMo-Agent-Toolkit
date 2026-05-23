# LLM Endpoint Map

The harness uses long-running local HTTP shims. `scripts/start_llm_shims.sh`
starts the model backends; `harness up` starts the agent and skill listeners
that consume them.

| Port | Service | API Surface | Default Backend | Consumers |
| --- | --- | --- | --- | --- |
| `11435` | `llm-shim-high` | OpenAI `/v1/models`, `/v1/chat/completions` | Codex CLI, `--yolo` | high skill author, general high OpenAI-style calls |
| `11436` | `llm-shim-mid` | OpenAI `/v1/models`, `/v1/chat/completions` | Codex CLI, `--yolo` | mid/utility OpenAI-style calls |
| `11437` | `llm-shim-low` | OpenAI `/v1/models`, `/v1/chat/completions` | Codex CLI, `--yolo` | health check, low/VLM/general skills |
| `11438` | `claude-shim-narrator` | OpenAI chat plus Anthropic `/v1/messages` | Claude CLI, `--dangerously-skip-permissions` | narrator, high planner, postmortem, mid corrector, BT author/responder |
| `11439` | `cloud-shim` | OpenAI `/v1/models`, `/v1/chat/completions` | Innate cloud proxy | optional cloud model calls |

## Environment Wiring

`harness up` sets these per-service defaults:

| Component | Endpoint Env | Model Env | Default |
| --- | --- | --- | --- |
| `narrator` | `HARNESS_NARRATOR_SHIM_URL` | `HARNESS_NARRATOR_MODEL` | `http://127.0.0.1:11438/v1/chat/completions`, `sonnet` |
| `high-planner` | `HARNESS_ANTHROPIC_BASE_URL` | `HIGH_CLAUDE_MODEL`, `HIGH_CLAUDE_MAX_TOKENS=65536` | `http://127.0.0.1:11438`, `sonnet` |
| `high-postmortem` | `HARNESS_ANTHROPIC_BASE_URL` | `HIGH_CLAUDE_MODEL`, `HIGH_CLAUDE_MAX_TOKENS=65536` | `http://127.0.0.1:11438`, `sonnet` |
| `mid-corrector` | `HARNESS_ANTHROPIC_BASE_URL` | `HARNESS_MID_MODEL`, `HARNESS_MID_MAX_TOKENS=8192` | `http://127.0.0.1:11438`, `sonnet` |
| `bt-author` | `HARNESS_BT_AUTHOR_SHIM_URL` | `HARNESS_BT_AUTHOR_MODEL`, `HARNESS_BT_AUTHOR_MAX_TOKENS=32768` | `http://127.0.0.1:11438/v1/chat/completions`, `sonnet` |
| `bt-responder` | `HARNESS_BT_RESPONDER_SHIM_URL` | `HARNESS_BT_RESPONDER_MODEL`, `HARNESS_BT_RESPONDER_MAX_TOKENS=8192` | `http://127.0.0.1:11438/v1/chat/completions`, `sonnet` |
| `high-skill-author` | `HARNESS_LLM_SHIM_URL` | `HARNESS_SKILL_AUTHOR_MODEL`, `HARNESS_SKILL_AUTHOR_MAX_TOKENS=65536` | `http://127.0.0.1:11435`, `gpt-5.5-fast` |

Low-ingest runs with `HARNESS_INGEST_ASSUME_AGENT_SERVICES=1`, so subprocess
agent targets are invoked through their Redis channels instead of being spawned
per event. This keeps all tier listeners online and avoids losing the first
handoff on Redis pubsub.

## Quick Checks

```bash
./scripts/start_llm_shims.sh
uv run harness health
curl -s http://127.0.0.1:11438/v1/models
curl -s http://127.0.0.1:11438/v1/messages \
  -H 'content-type: application/json' \
  -H 'x-api-key: local-shim' \
  -d '{"model":"sonnet","max_tokens":32,"messages":[{"role":"user","content":"reply ok"}]}'
```
