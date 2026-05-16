# 12. Cloud refactor — VLM / VLA / FoundationPose

### 12.1 Why this fits in `ros2_ws/src/cloud/`

That directory already hosts cloud-leaning nodes (`innate_uninavid` for cloud nav, `innate_training_node` for training orchestration). Adding `innate_vlm`, `innate_vla`, `innate_pose` keeps cloud concerns in one place.

### 12.2 Pattern (all three nodes)

```
On startup: connect to endpoint_url (WS or gRPC), send session_init with skill metadata.
Loop:
  if frame_due:
    grab latest /camera frame
    jpeg-compress + downsize to (W, H) per param
    send frame (binary) + optional lang prompt
  on response:
    parse → publish typed message
    bridge mirrors to redis obs.semantic / obs.vla / obs.pose
```

### 12.3 Endpoint policy

- **No baked-in URLs.** All endpoints are env vars or ROS params, default `disabled`.
- Three deploy modes per node, env-selectable:
  - `disabled` — node runs, publishes nothing. Fast loop sees no semantic obs.
  - `stub` — node returns canned data (useful for dev).
  - `live` — connects to configured endpoint.
- Auth via the existing `clients/` (innate service key).

### 12.4 Latency budget

- VLM @ 5 Hz @ 224×224 JPEG ≈ 50 KB/frame ≈ 250 KB/s. Easily fits over Tailscale.
- VLA may be batched (chunk-of-actions every 1 s); not in the 10 Hz loop's critical path.
- FoundationPose @ 5 Hz @ RGBD; ≈ 1 MB/s on Jetson upload — viable.

If/when we self-host: GPU instance behind Tailscale, same client unchanged. We do **not** put model weights on the Jetson except for the fast executor LLM.

### 12.5 Fast executor's use of cloud signals

The fast executor subscribes to `obs.semantic`, `obs.pose`, and `obs.vla` patterns. Defaults: ignore them. A skill that wants them sets `uses: [vlm, pose]` in its metadata; the executor then includes them in the LLM prompt context.

### 12.6 NVIDIA Isaac ROS — local replacements for the "cloud" stubs

`innate_vlm` / `innate_vla` / `innate_pose` are positioned as cloud endpoints by default, but the Maurice Jetson has a usable Ampere/Hopper GPU. Several of the boxes in §12.2 have native Isaac ROS counterparts that beat a network round-trip by an order of magnitude. The same client-node shape (params + `~/detections` / `~/poses` topics) stays; only the implementation behind it changes.

| §12 stub                  | Isaac ROS local replacement                                | What we get                                                 |
| ------------------------- | ---------------------------------------------------------- | ----------------------------------------------------------- |
| `innate_pose` (FoundationPose) | `isaac_ros_foundationpose`                            | TensorRT-backed 6-DoF pose at ~15 Hz on Orin; no upload     |
| `innate_vlm` (object detection / segmentation) | `isaac_ros_object_detection` + `isaac_ros_dnn_inference` | Local TensorRT inference; same `SemanticObs` shape |
| Frame calibration AprilTags (§16.5) | `isaac_ros_apriltag`                              | GPU AprilTag detection at camera rate; replaces hand-roll   |
| Preview compression (§16.6)       | `isaac_ros_compression` (NVENC)                     | Hardware H.264 for cross-bot previews; CPU stays free       |
| Visual SLAM / `world` frame (scout note) | `isaac_ros_visual_slam` (cuVSLAM)            | Optional — gives us the `world` frame the TF tree lacks     |
| `innate_vla`                      | (no Isaac equivalent yet)                           | Stay remote, or self-host on Triton; not a local win yet    |

#### Deployment shape

Isaac ROS packages ship as **Docker containers** (same pattern as Ollama). Each one is a separate compose service in `innate-os/`:

```yaml
# innate-os/docker-compose.isaac.yml (lands when we wire this up)
services:
  foundationpose:
    image: nvcr.io/nvidia/isaac/foundationpose:3.2-d
    runtime: nvidia
    network_mode: host          # share ROS DDS w/ host
    volumes: [./ros2_ws:/workspaces/ws]
  apriltag:
    image: nvcr.io/nvidia/isaac/apriltag:3.2-d
    runtime: nvidia
    network_mode: host
```

The harness side is unchanged — `innate_pose` becomes a thin adapter that subscribes to `/foundationpose/poses` and republishes on Redis `obs.pose`.

#### Endpoint-policy update

Each cloud-client node gets a fourth deploy mode beyond `disabled` / `stub` / `live`:

- `local` — talks to the Isaac ROS container on the same machine. Configured via the same `endpoint_url` mechanism; the wire shape stays identical.

Default for new deploys becomes `local` when an Isaac container is present, falling back to `stub` otherwise. A clean Jetson with Isaac containers running auto-wires; a development laptop without GPU stays on `stub`.

#### Latency rewrite

§12.4's budget assumed cloud calls. Initial Orin AGX expectations once each container is spun up:

| Op                              | Cloud (Tailscale)  | Isaac ROS local           |
| ------------------------------- | ------------------ | ------------------------- |
| FoundationPose @ 5 Hz RGBD      | 200-500 ms RTT     | **~60 ms**                |
| Object detection @ 10 Hz 640²   | 80-150 ms RTT      | **~25 ms**                |
| AprilTag detect @ 30 Hz         | not viable         | **~5 ms**                 |
| H.264 encode 1080p              | 30 ms CPU          | **<5 ms** NVENC           |

#### Where the compose file lives

Per the standing rule (skills + agents + ROS nodes live in innate-os; harness is orchestration only), `docker-compose.isaac.yml` lands in `innate-os/` alongside the existing `docker-compose.{dev,prod,test}.yml`. The harness only references the compose service names via env vars.

---

