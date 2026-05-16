"""FakeSensorPublisher and FakeRobotConsumer behaviour tests."""

from __future__ import annotations

from harness_control.channels import (
    ACT_CMD, ACT_CHUNK, OBS_IMAGE_CAM_1, OBS_PROPRIO, OBS_IMAGE_PREFIX,
)
from harness_control.robot_fake import FakeRobotConsumer
from harness_control.sensors_fake import FakeSensorPublisher
from harness_control.testing import FakeClock, InMemoryBus


# T2: lock the channel-name convention -- prefix + cam_N == canonical constant.
assert f"{OBS_IMAGE_PREFIX}.cam_1" == OBS_IMAGE_CAM_1


class _DictShm:
    """In-memory shm used by these tests; matches the FakeSensorPublisher API."""

    def __init__(self) -> None:
        """Initialize an empty backing dict."""
        self.store: dict[str, bytes] = {}

    def write(self, rel_path: str, data: bytes) -> str:
        """Store bytes at `rel_path`; return a virtual fully-qualified path."""
        self.store[rel_path] = bytes(data)
        return f"/tmp/harness-shm/{rel_path}"


def _yield_sleep(_dt: float) -> None:
    """No-op sleep that yields the GIL so the publisher thread can react."""
    import time as _time
    _time.sleep(0)


def _pump_clock(clock, total_s: float = 1.0, step_s: float = 0.005) -> None:
    """Advance `clock` in tiny steps, yielding the GIL between each."""
    import time as _time
    n = int(total_s / step_s) + 20
    for _ in range(n):
        clock.advance(step_s)
        _time.sleep(0.001)  # let the publisher thread catch up


def test_fake_sensors_one_second_at_correct_rates() -> None:
    """Drive a synthetic second with FakeClock and count emissions."""
    bus = InMemoryBus()
    shm = _DictShm()
    clock = FakeClock()
    sensors = FakeSensorPublisher(
        bus=bus, shm=shm, trial_id="t1", n_joints=6,
        proprio_hz=50.0, image_hz=10.0,
        image_hw=(8, 8), cameras=("cam_1", "cam_2"),
        clock=clock.now, sleep=_yield_sleep,
    )
    sensors.start(run_for_s=1.0)
    # Pump the fake clock past the 1s deadline so the run loop exits.
    _pump_clock(clock, total_s=1.0, step_s=0.005)
    sensors.stop()
    p = sensors.proprio_count
    assert 49 <= p <= 51, f"expected ~50 proprio frames, got {p}"
    for cam in ("cam_1", "cam_2"):
        c = sensors.image_counts[cam]
        assert 9 <= c <= 11, f"expected ~10 image frames on {cam}, got {c}"


def test_fake_sensors_publish_on_expected_channels() -> None:
    """Each manual tick emits on obs.proprio / obs.image.cam_N."""
    bus = InMemoryBus()
    shm = _DictShm()
    sensors = FakeSensorPublisher(
        bus=bus, shm=shm, trial_id="tx", n_joints=4,
        image_hw=(8, 8), cameras=("cam_1", "cam_2"),
    )
    sensors.tick_proprio(t_robot=0.0, seq=0)
    sensors.tick_image("cam_1", t_robot=0.0, seq=0)
    sensors.tick_image("cam_2", t_robot=0.0, seq=0)

    assert any(c == OBS_PROPRIO for c, _ in bus.published)
    assert any(c == f"{OBS_IMAGE_PREFIX}.cam_1" for c, _ in bus.published)
    assert any(c == f"{OBS_IMAGE_PREFIX}.cam_2" for c, _ in bus.published)
    cam_keys = [k for k in shm.store.keys() if k.startswith("tx/")]
    assert len(cam_keys) == 2


def test_fake_robot_consumes_acts_and_emits_obs() -> None:
    """Publishing act.cmd / act.chunk triggers state update + obs.proprio echo."""
    bus = InMemoryBus()
    robot = FakeRobotConsumer(bus=bus, trial_id="t-r", n_joints=3)
    robot.start()

    bus.publish(ACT_CMD, {"kind": "joint", "vec": [0.1, 0.2, 0.3], "source": "skill"})
    bus.publish(ACT_CHUNK, {"kind": "joint", "vec": [0.4, 0.5, 0.6]})
    bus.publish(ACT_CMD, {"kind": "joint", "vec": [0.7, 0.8, 0.9]})

    robot.stop()

    assert robot.cmd_count == 2
    assert robot.chunk_count == 1
    assert robot.state()["qpos"] == [0.7, 0.8, 0.9]

    proprio_frames = [p for c, p in bus.published if c == OBS_PROPRIO]
    assert len(proprio_frames) >= 3
    log_lines = [p for c, p in bus.published if c == "evt.log"]
    assert len(log_lines) >= 3
