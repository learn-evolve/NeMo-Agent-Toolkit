# Bus contracts

The robot stack uses Redis pub/sub as its only transport. NAT's
in-process `Subject` stream is intentionally NOT used as the bus;
it has no buffering or backpressure (`packages/nvidia_nat_core/src/nat/utils/reactive/subject.py`
upstream) and would push the same problem one layer down.

## Channel namespaces (frozen on the wire)

| Prefix              | Direction        | Purpose |
|---------------------|------------------|---------|
| `obs.*`             | robot -> harness | Proprio + perception streams (high rate; coalesced) |
| `act.*`             | harness -> robot | Action commands |
| `evt.*`             | any -> any       | Telemetry, narration, completion events |
| `ctl.*`             | any -> any       | Control commands; trial lifecycle |
| `ctl.agent.<n>.invoke` / `.buffer` | bridge | NAT workflow invocation envelopes |
| `evt.llm.span.<a>`  | bridge -> consumers | NAT IntermediateStep mirror (new in this rewrite) |
| `evt.bt.*`          | runner -> harness | Per-tick / per-leaf BT events (new in Phase 3) |
| `evt.tree.promoted` / `evt.skill.promoted` | registry -> consumers | Promotion-gate emissions |
| `evt.rewrite.failed` | rewriter -> ops | Rejected proposals |
| `evt.llm.budget_exceeded` | profiler -> ops | NAT budget middleware |

Source of truth for the exhaustive list is
[`contracts/channels.yaml`](../../../contracts/channels.yaml). Pydantic
models in `packages/harness_core/src/harness_core/contracts/` wrap it
for typed access.

## Wire envelopes

All payloads are JSON dicts. Two envelopes have special structure:

### `evt.log` — canonical structured log

Validated by `contracts/log_entry.schema.json`. Phase 1
re-expresses as a Pydantic model that round-trips with the schema
byte-for-byte (`ts` is a float epoch, not ISO; `tier` is lowercase):

```python
class LogEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ts: float                                    # unix epoch seconds, microsecond precision
    tier: Literal["low", "mid", "high"]
    agent: str
    event: str                                   # dotted name from events.yaml
    trial_id: str | None = None
    exp_id: str | None = None
    trace_id: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
```

### `ctl.agent.<name>.invoke` / `.buffer` — bridge envelope

```python
class InvokeEnvelope(BaseModel):
    channel: str          # original triggering channel
    payload: dict[str, Any]
    trace_id: str | None = None
```

External `/home/jetson1/agents/*` processes still publish/subscribe
these channels; the new bridge takes over the subscriber role one
agent at a time during Phase 2 cut-over.

## Backpressure / coalescing

Redis pub/sub has no buffer. Two design rules follow:

1. **Pre-subscribe gate.** When the bridge spawns a workflow it
   waits up to 5 s for `pubsub_numsub` on the workflow's
   subscribed channels to confirm registration before publishing
   the first message. The legacy code already does this
   (the legacy `low-ingest/skill.py`, now ported into the bridge router).
2. **Coalesce mode** in routing. For `obs.*` -> any consumer that
   ticks slower than the producer (notably `experiment_rewriter`'s
   window_capture, which only needs a few samples per second), the
   bridge collapses bursts to `max_hz`:

   ```yaml
   "obs.*":
     - { target: log-stream }
     - { target: experiment_rewriter:window_capture, mode: coalesce, max_hz: 5 }
   ```

## Retained keys for stuck-tolerant request/reply

`ctl.agent.llm-leaf.{request,reply}` is the BT runner's existing
LLM channel. Phase 2 augments it with a TTL-retained Redis key
`ctl.agent.llm-leaf.reply:<corr_id>` (60 s) so a BT runner restart
after a pub/sub drop can still pick up an in-flight reply.

## Out-of-scope channels (not owned by harness)

These are emitted/consumed by external processes; the harness only
observes:

- `/brain/chat_in`, `/brain/tts` (ROS topics via brain_harness_bridge)
- `/mars/arm/*`, `/perception/*`, `/cmd_vel`, `/odom` (ROS only)
- `ipc/*/inbox/`, `ipc/*/outbox/` (file-system IPC for legacy skills)

The harness must not invent new producers on these channels.
