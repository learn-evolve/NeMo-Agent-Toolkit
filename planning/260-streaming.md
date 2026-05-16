# 37. Streaming + adaptive planning at low latency

Both LLM tiers stream. We exploit that for **start-executing-while-still-generating** and **cancel-on-event**.

### 37.1 Claude streaming (Anthropic SDK)

```python
from anthropic import Anthropic
client = Anthropic()
with client.messages.stream(
    model=os.environ["HARNESS_CLAUDE_PLANNER_MODEL"],
    max_tokens=8192,
    system=[{"type":"text", "text": SYSTEM, "cache_control":{"type":"ephemeral"}}],
    messages=[{"role":"user","content": prompt}],
    tools=[plan_emit_tool],
) as stream:
    for event in stream:
        if event.type == "content_block_start" and event.content_block.type == "tool_use":
            queue.put_nowait(event.content_block)        # one tool call = one trial
        if event.type == "content_block_delta":
            partial_buffer.append(event.delta)
        if cancel_event.is_set():
            stream.close()                               # abandons remaining tokens
            break
```

Key properties for the harness:

- **Each tool call streams as a unit.** Use a `plan_emit_tool` so each emitted trial is a complete `tool_use` block. Trial Runner pulls from `queue` while Claude is still generating later trials.
- **Cancellation is free.** `stream.close()` ends the call; remaining compute is abandoned. Costs only what was already generated.
- **Prompt caching** on the system prefix → repeated planner runs reuse cached KV. First call is slow; subsequent are fast.
- **Token-time scale.** ~30 tok/s for Opus, ~60 tok/s for Haiku. A 50-trial plan emits all trials in ~30-60 s. The first trial is available in ~2-5 s — Trial Runner can start that fast.

### 37.2 Ollama streaming (fast tier)

```python
import httpx, json
with httpx.stream("POST", f"{OLLAMA}/api/generate",
                  json={"model": FAST, "prompt": prompt, "stream": True,
                        "options": {"num_predict": 128, "temperature": T,
                                    "stop": ["}\n"]}, ) as r:
    buf = ""
    for line in r.iter_lines():
        chunk = json.loads(line)
        buf += chunk["response"]
        if try_parse_complete_action(buf):              # action is a closed JSON object
            yield parsed_action
            buf = ""
        if cancel_event.is_set(): r.close(); break
```

Latency targets on Orin (Qwen 2.5 3B, INT4):

| Output                       | Tokens | Wall time |
| ---------------------------- | ------ | --------- |
| Single Action JSON           | ~30    | ~600 ms unconstrained, **~200 ms with grammar** |
| Action chunk (5 targets)     | ~120   | ~2 s unconstrained, **~500 ms with grammar**    |
| Narration phrase + corrections| ~50  | ~1 s unconstrained, **~300 ms with grammar**    |

### 37.3 Grammar-constrained decoding — the latency win

The biggest single optimization. When the output schema is fixed (it is — Action / Chunk / Narration are pydantic), most token positions have **one valid token** (the JSON keys, the commas, the brackets). The model "decodes" through them at no cost.

Three engines worth wiring in `llm_local.py`:

| Engine                | Where                            | What it does                                                                       |
| --------------------- | -------------------------------- | ---------------------------------------------------------------------------------- |
| Ollama JSON mode      | built-in, just `"format":"json"` | Coarse — guarantees valid JSON, no schema. ~1.5× faster.                          |
| `outlines`            | wraps Ollama or vLLM             | Full pydantic-derived FSM. ~2-5× faster; ~zero invalid outputs.                   |
| `lm-format-enforcer`  | wraps vLLM / HF transformers     | Similar to outlines, broader backend support.                                      |

Recommend: **`outlines` against an Ollama backend** for development simplicity; promote to **vLLM** if we need < 200 ms p99. The harness's `llm_local.py` exposes both behind one interface:

```python
LocalLLM.action_chunk(prompt, schema=ActionChunk, max_tokens=128) -> ActionChunk
```

### 37.4 Cancel-and-resume (the interrupt-aware streaming pattern)

A fast-LLM call always has a `cancel_event` and a `latest_obs_ref`. The pattern:

```
1. Tick fires at T.
2. Spawn LLM call streaming response.
3. As tokens arrive, parse incrementally; first complete chunk is enqueued.
4. If a higher-priority event arrives mid-stream:
     - cancel_event.set() → stream.close()
     - record `llm.cancelled` event with bytes_received
     - reflexive layer holds (already running) until next chunk
5. Tick T+1 starts a new call with refreshed obs.
```

We never queue overlapping LLM calls. **One call in flight per executor, period.** Tick T+1 supersedes T's pending result.

### 37.5 Pipelined planning: trials start before plan completes

Claude emits a 50-trial plan. We don't wait for trial 50 to start trial 1:

```
planner_stream  → queue ──► trial_runner
                              ├─ trial 1 (cond from queue[0])
                              ├─ trial 2 ...
                              └─ trial N — pulled when ready
```

With backpressure: `queue.maxsize = 3`. Claude pauses if the queue is full (we just stop reading the stream; the SDK buffers, then back-pressures). This prevents the planner from racing ahead of execution.

### 37.6 Streaming consolidation (post-trial Claude)

The consolidator emits structured output (`summary.md`, `proposal.diff`, `next_steps.json`) as a sequence of tool calls. Each tool call writes a file immediately; partial output is preserved if Claude is interrupted (user "stop generating, change plan").

### 37.7 Where streaming fits in the harness

| Place                                | Streams?           | Why                                                              |
| ------------------------------------ | ------------------ | ---------------------------------------------------------------- |
| Planner (Claude)                     | yes, per-trial tool calls | trials start ~5 s into a multi-minute plan generation       |
| Consolidator (Claude)                | yes, per-artifact tool calls | survive cancellation; emit summary + diff incrementally     |
| Feedback daemon (Claude /loop)       | yes, optional      | UX: spoken responses start before token complete                 |
| Fast executor (Ollama)               | yes, chunk-level   | first chunk valid in ~200 ms with grammar                        |
| Watcher narrator (Ollama)            | yes, phrase-level  | TTS starts speaking earlier                                      |
| Per-tick action (Ollama)             | yes                | grammar-constrained, sub-200 ms p50                              |

---

