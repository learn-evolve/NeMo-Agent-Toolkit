# 12. Vision / VLM / VLA — local-first via Ollama Docker

> Revised: the original framing of this section was "everything runs as a remote cloud endpoint." That's not where we actually want to be. The Jetson can host a small VLM cheaply; the Ollama container we already use for the tactical-tier LLM (qwen2.5:3b) can also serve a vision model. **Local VLM is the new default**; cloud is the fallback.

### 12.1 Why this fits in `ros2_ws/src/cloud/`

The existing `ros2_ws/src/cloud/` directory hosts the "service-shaped" nodes — `innate_uninavid` (cloud nav), `innate_training_node` (training orchestration), `innate_logger`, `innate_cloud_msgs`, `clients`. **Existing nodes are not touched.** Any new vision/pose/VLA node is added there as a sibling.

### 12.2 Pattern (all new nodes)

```
On startup: read endpoint_url (env / ROS param). The endpoint may be:
            - http://127.0.0.1:11434       (local Ollama on Jetson, default)
            - https://<bot>.tail-net.ts/…  (peer / remote Tailscale)
            - https://api.<provider>/…     (cloud, fallback only)
Loop:
  if frame_due:
    grab latest /camera frame
    jpeg-compress + downsize to (W, H) per param
    send frame + optional lang prompt
  on response:
    parse → publish typed ROS message
    bridge mirrors to redis obs.semantic / obs.vla / obs.pose
```

### 12.3 Endpoint policy

Four deploy modes per node, env-selectable. `local` is the new default.

- `disabled` — node runs, publishes nothing.
- `stub` — node returns canned data (useful for offline dev).
- **`local` (default)** — talks to Ollama Docker on the same Jetson (`127.0.0.1:11434`), running a vision model.
- `live` — connects to a remote endpoint via Tailscale (peer Jetson, RunPod, cloud).

Auth: `local` mode needs none; `live` mode uses the existing `clients/` service key.

### 12.4 Local VLM: SmolVLM via Ollama

[SmolVLM](https://huggingface.co/blog/smolvlm) is HuggingFace's small VLM family (256M / 500M / 2.2B params). The 256M and 500M variants fit comfortably in Orin VRAM alongside qwen2.5:3b and run at frame-rate without preemption.

Setup (in `innate-os/docker-compose.ollama.yml`, new file):

```yaml
services:
  ollama:
    image: ollama/ollama:latest
    runtime: nvidia
    ports: ["11434:11434"]
    volumes: [ollama:/root/.ollama]
    restart: unless-stopped
volumes: { ollama: {} }
```

Then on the host (one-time):

```sh
docker exec ollama ollama pull qwen2.5:3b               # tactical tier (executor)
docker exec ollama ollama pull smollm2:1.7b             # also small, watcher fallback
docker exec ollama ollama pull <smolvlm-gguf>           # vision (see below)
```

SmolVLM is not yet in Ollama's curated library. Until it is, we either (a) use Ollama's `llava` family as the placeholder local VLM and migrate when SmolVLM-GGUF lands, or (b) `ollama create` a Modelfile pointing at a community GGUF on HF. Track via `HARNESS_VLM_MODEL` env var so we can flip the model name without code change.

### 12.5 Latency budget (local vs cloud)

| Op                       | `local` (Ollama on Jetson) | `live` (Tailscale)   |
| ------------------------ | -------------------------- | -------------------- |
| SmolVLM @ 1-5 Hz 224²    | ~80-200 ms                 | 200-500 ms RTT       |
| Cloud frontier VLM       | n/a                        | 800-2000 ms          |
| qwen2.5:3b action chunk  | ~200-500 ms                | n/a (local only)     |

Bandwidth: with local VLM, the camera feed never leaves the Jetson. Only narration JSON crosses the network. The §16.6 cross-bot preview path is unchanged.

### 12.6 Fast executor's use of vision signals

Unchanged from §12.5 (old). The fast executor subscribes to `obs.semantic`, `obs.pose`, and `obs.vla`. Defaults: ignore them. A skill that wants them sets `uses: [vlm, pose]` in its metadata; the executor includes the latest sample in the LLM prompt context.

### 12.7 Note — codex + openclaw + Ollama

Beyond vision: the harness's `~/.openclaw/` install already routes via auth profiles. Codex (`@openai/codex`) accepts custom base URLs through env vars (`OPENAI_BASE_URL` style). With Ollama serving an OpenAI-compatible API on port 11434, **codex can be configured to call the local Ollama as if it were OpenAI** — useful for offline coding work and for the file-IPC handoff in §19.

This is exploratory; the wiring lives in openclaw config (not the harness). When enabled, the `codex` CLI handles patch-apply tasks without going to OpenAI's servers.

Tracking env vars (additive — already in `.env.example`):

- `HARNESS_OLLAMA_URL=http://127.0.0.1:11434` (already set)
- `HARNESS_VLM_MODEL=<model-tag>` (NEW — leave empty until SmolVLM-GGUF or llava chosen)
- `HARNESS_WATCHER_LLM_MODEL=qwen2.5:3b` (already set; can flip to a VLM later)

### 12.8 What did NOT change

- No new ROS messages.
- No edits to `innate_uninavid`, `innate_logger`, `innate_training_node`, `innate_cloud_msgs`, `clients`.
- Cloud fallback (`live` mode) is preserved for nodes/ops that don't have a local equivalent.

