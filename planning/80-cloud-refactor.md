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

### 12.6 NVIDIA Isaac ROS — additive `innate_*` nodes that wrap GPU containers

The existing `ros2_ws/src/cloud/` packages (`innate_uninavid`, `innate_logger`, `innate_training_node`, `innate_cloud_msgs`, `clients`) are the canonical "innate cloud" pattern: a thin ROS node that owns its endpoint, a config dir, a `package.xml`, an `ws_client.py`, etc. **We do not swap or replace any of them.** New nodes follow the same pattern and live alongside them as **additions**.

The Jetson's GPU lets us back several of those new nodes with locally-running Isaac ROS containers instead of remote endpoints. The node interface is unchanged — only the place its data comes from changes.

| New `innate_*` node               | Where it pulls data from (deploy mode)                                                                | What it publishes                       |
| --------------------------------- | ----------------------------------------------------------------------------------------------------- | --------------------------------------- |
| `innate_pose`                     | `local`: `isaac_ros_foundationpose` container on same Jetson · `live`: remote endpoint · `stub`: canned | 6-DoF poses on `~/poses`               |
| `innate_vlm`                      | `local`: `isaac_ros_object_detection` / `isaac_ros_dnn_inference` · `live`: remote · `stub`: empty   | `SemanticObs` on `~/detections`        |
| `innate_apriltag` (calibration)   | `local`: `isaac_ros_apriltag` (GPU) · `stub`: CPU AprilTag fallback                                  | tag poses on `~/tags`                  |
| `innate_compression` (preview)    | `local`: `isaac_ros_compression` (NVENC) · `stub`: CPU jpeg/h264                                     | encoded frames on `~/encoded`          |
| `innate_slam` (optional)          | `local`: `isaac_ros_visual_slam` (cuVSLAM)                                                            | publishes the `world` frame to TF      |
| `innate_vla` (when ready)         | `live`: remote (no Isaac equivalent yet)                                                              | action chunks on `~/traj`              |

Each new node is **additive** — added to `ros2_ws/src/cloud/` next to `innate_uninavid`. The naming, the `ws_client.py` style, the `params.yaml`, the launch file all mirror the existing template.

#### Endpoint-policy update (additive — no existing node changes)

Each new `innate_*` node ships with the four deploy modes (no existing node is altered):

- `disabled` — node runs, publishes nothing.
- `stub` — canned data, useful for dev without GPU.
- `live` — remote endpoint (Tailscale).
- `local` — Isaac ROS container on the same Jetson (new mode).

#### Where the Isaac compose file lives

`innate-os/docker-compose.isaac.yml` is a **new** file (not an edit to the existing `docker-compose.{dev,prod,test}.yml`). It defines the Isaac containers the new `innate_*` nodes can pull from. Bringing it up is opt-in.

```yaml
# innate-os/docker-compose.isaac.yml (new file when we wire this up)
services:
  foundationpose:
    image: nvcr.io/nvidia/isaac/foundationpose:3.2-d
    runtime: nvidia
    network_mode: host
```

#### Latency expectations (for the `local` mode of each new node)

| Op                              | `live` (cloud, Tailscale) | `local` (Isaac ROS on Jetson) |
| ------------------------------- | ------------------------- | ----------------------------- |
| FoundationPose @ 5 Hz RGBD      | 200-500 ms RTT            | **~60 ms**                    |
| Object detection @ 10 Hz 640²   | 80-150 ms RTT             | **~25 ms**                    |
| AprilTag detect @ 30 Hz         | not viable                | **~5 ms**                     |
| H.264 encode 1080p              | 30 ms CPU                 | **<5 ms** NVENC               |

---

