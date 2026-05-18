# `harness claude-shim` — OpenAI-compatible Claude CLI front

A tiny Python (std-lib only) HTTP server that speaks the OpenAI Chat
Completions API and dispatches to the locally-installed `claude` CLI.
Lets any tool that talks OpenAI (OpenEvolve, LiteLLM-style clients,
LangChain `ChatOpenAI` with custom `base_url`, …) drive Claude without
an Anthropic API key — it uses whatever auth the CLI already has.

Implementation: `bin/claude-shim` (one file, ≈290 LOC).

## TL;DR

```sh
harness claude-shim up                    # default: 127.0.0.1:11435
curl http://127.0.0.1:11435/v1/models | jq
harness claude-shim ping                  # /health probe
harness claude-shim down
```

Set `api_base = "http://127.0.0.1:11435/v1"` and any non-empty
`api_key` in your OpenAI client.

## Subcommands

| Subcommand                  | Effect                                               |
| --------------------------- | ---------------------------------------------------- |
| `harness claude-shim up`    | Start (background; pidfile under `state/agents/`)    |
| `harness claude-shim down`  | Stop                                                 |
| `harness claude-shim status`| Up/down + URL + model                                |
| `harness claude-shim ping`  | `GET /health`                                        |
| `harness claude-shim logs [N]`| Tail last N lines of `state/logs/stack/claude-shim.log` |
| `harness claude-shim url`   | Print the `http://…` base URL                        |

## HTTP endpoints

| Method | Path                    | Notes                                        |
| ------ | ----------------------- | -------------------------------------------- |
| `GET`  | `/health`               | `{"ok": true, "service": "claude-shim"}`     |
| `GET`  | `/v1/models`            | Lists `claude-opus-4-7`, `claude-sonnet-4-6`, `claude-haiku-4-5`, plus the `opus`/`sonnet`/`haiku` aliases |
| `POST` | `/v1/chat/completions`  | OpenAI chat-completion request/response      |

Streaming (`"stream": true`) is supported — emits one SSE
`chat.completion.chunk` with the full body followed by `data: [DONE]`.

## Request flow

1. Client POSTs `{model, messages: [{role, content}, …]}` to the shim.
2. The shim flattens messages into a single user prompt (system
   messages collapsed via `--system-prompt`), then spawns:
   ```
   claude -p --output-format json --no-session-persistence \
     --model <model> --system-prompt "<system>" \
     --max-budget-usd 5.0
   ```
   piping the user prompt on stdin.
3. The `claude` CLI returns a JSON envelope; the shim re-shapes it
   into an OpenAI `chat.completion` and returns 200.

Token usage from the Claude side is forwarded as
`usage.prompt_tokens` / `completion_tokens`.

## Configuration

| Env var                 | Default              | What it sets                  |
| ----------------------- | -------------------- | ----------------------------- |
| `CLAUDE_SHIM_HOST`      | `127.0.0.1`          | bind host                     |
| `CLAUDE_SHIM_PORT`      | `11435`              | bind port (Ollama is 11434)   |
| `CLAUDE_SHIM_MODEL`     | `claude-sonnet-4-6`  | default model when request omits one |
| `CLAUDE_SHIM_BUDGET_USD`| `5.0`                | hard ceiling per call (`0` disables) |
| `CLAUDE_SHIM_BIN`       | `claude`             | which `claude` binary to spawn |
| `CLAUDE_SHIM_LOG_LEVEL` | `INFO`               | Python logging level          |

## Tool use during shim calls

`claude -p` is **not** restricted to text-only output — it has the
full Claude Code tool set (`Read`, `Bash`, `WebSearch`, `WebFetch`, …)
during the call. The shim returns only the final assistant text, but
tool use happens "inside" that assistant turn. This is what makes
`harness oe stuck` powerful: each OpenEvolve cycle, the LLM can
actually read files in `oe-skills/stuck/context/` and WebSearch the
exact error before emitting its diff.

If you want to disable tools for a particular client, the shim has
no flag for that today — fork the spawn line in `bin/claude-shim`
(`ClaudeRunner.run`) and add `--disallowedTools "*"`.

## See also

- [`oe.md`](oe.md), [`oe-stuck.md`](oe-stuck.md) — the primary consumers
- `cmd/stack/claude_shim.sh` — bash up/down/status wrapper (≈100 LOC)
- `bin/claude-shim` — the Python server (≈290 LOC)
