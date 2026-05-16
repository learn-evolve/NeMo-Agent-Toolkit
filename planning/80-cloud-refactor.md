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

---

