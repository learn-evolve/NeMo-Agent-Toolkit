"""Anatomy: capsule-based body model loaded from URDF (or JSON fallback).

URDF parsing via `yourdfpy` is lazy-imported. When unavailable (e.g. unit
tests), a minimal JSON schema is loaded instead. Build result is cached at
state/anatomy_<bot>.pkl on first build (§20.1).
"""

from __future__ import annotations

import json
import math
import os
import pickle
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:  # Spine settings.
    from harness_control.config import settings  # type: ignore
except Exception:  # pragma: no cover
    class _Settings:
        bot_id: str = os.environ.get("HARNESS_BOT_ID", "maurice-01")
        harness_root: str = os.environ.get(
            "HARNESS_ROOT", os.path.expanduser("~/.learning-harness")
        )
        urdf_path: str | None = os.environ.get("HARNESS_URDF_PATH")

    settings = _Settings()  # type: ignore[assignment]


_DEFAULT_URDF_REL: str = "innate-os/ros2_ws/src/maurice_bot/maurice_description/"
_DEFAULT_CAPSULE_RADIUS: float = 0.03


@dataclass
class Capsule:
    """A simple sphere/cylinder capsule used for fast self-collision SDF."""

    name: str
    parent: str | None
    origin_xyz: tuple[float, float, float]
    length: float
    radius: float


@dataclass
class Anatomy:
    """Per-link capsule model with cache and self-collision check."""

    bot_id: str
    capsules: list[Capsule] = field(default_factory=list)
    source: str = "json"  # urdf | json
    qdd_max: list[float] = field(default_factory=list)

    # -- loaders ----------------------------------------------------------

    @classmethod
    def load_or_build(
        cls,
        bot_id: str | None = None,
        urdf_path: str | os.PathLike | None = None,
        cache_path: str | os.PathLike | None = None,
        force_rebuild: bool = False,
    ) -> "Anatomy":
        """Return cached Anatomy or build it from URDF/JSON, then cache."""
        bot = bot_id or getattr(settings, "bot_id", "maurice-01")
        root = Path(getattr(settings, "harness_root", os.path.expanduser("~/.learning-harness")))
        cache = Path(cache_path) if cache_path else root / "state" / f"anatomy_{bot}.pkl"
        if not force_rebuild and cache.exists():
            try:
                with open(cache, "rb") as f:
                    obj = pickle.load(f)
                if isinstance(obj, Anatomy):
                    return obj
            except Exception:
                pass  # Fall through and rebuild.
        anat = cls._build(bot, urdf_path)
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            with open(cache, "wb") as f:
                pickle.dump(anat, f)
        except Exception:
            pass  # Cache is best-effort.
        return anat

    @classmethod
    def _build(cls, bot: str, urdf_path: str | os.PathLike | None) -> "Anatomy":
        """Build an Anatomy from URDF if possible; else from JSON fallback."""
        # Resolve a candidate URDF path.
        if urdf_path is None:
            env_path = getattr(settings, "urdf_path", None) or os.environ.get("HARNESS_URDF_PATH")
            if env_path:
                urdf_path = env_path
            else:
                root = Path(getattr(settings, "harness_root", os.path.expanduser("~/.learning-harness")))
                urdf_path = str(root / _DEFAULT_URDF_REL)
        # Lazy URDF parse.
        capsules = cls._try_urdf(urdf_path) if urdf_path else None
        if capsules is not None:
            return cls(bot_id=bot, capsules=capsules, source="urdf")
        # JSON fallback.
        caps = cls._load_json(urdf_path)
        return cls(bot_id=bot, capsules=caps, source="json")

    @staticmethod
    def _try_urdf(urdf_path: str | os.PathLike) -> list[Capsule] | None:
        """Attempt URDF parse via yourdfpy; return None on any failure."""
        try:
            import yourdfpy  # type: ignore  # noqa: F401
        except Exception:
            return None
        p = Path(urdf_path)
        if p.is_dir():
            urdfs = sorted(p.rglob("*.urdf"))
            if not urdfs:
                return None
            p = urdfs[0]
        if not p.exists():
            return None
        try:
            import yourdfpy  # type: ignore

            urdf = yourdfpy.URDF.load(str(p))
            caps: list[Capsule] = []
            for link in urdf.link_map.values():
                origin = (0.0, 0.0, 0.0)
                length = 0.05
                radius = _DEFAULT_CAPSULE_RADIUS
                if link.visuals:
                    geom = link.visuals[0].geometry
                    cyl = getattr(geom, "cylinder", None)
                    sph = getattr(geom, "sphere", None)
                    box = getattr(geom, "box", None)
                    if cyl is not None:
                        radius = float(cyl.radius)
                        length = float(cyl.length)
                    elif sph is not None:
                        radius = float(sph.radius)
                        length = 0.0
                    elif box is not None:
                        sx, sy, sz = box.size
                        length = float(max(sx, sy, sz))
                        radius = float(min(sx, sy, sz) / 2.0)
                parent = None
                for j in urdf.joint_map.values():
                    if j.child == link.name:
                        parent = j.parent
                        break
                caps.append(Capsule(
                    name=link.name,
                    parent=parent,
                    origin_xyz=origin,
                    length=length,
                    radius=radius,
                ))
            return caps
        except Exception:
            return None

    @staticmethod
    def _load_json(path: str | os.PathLike | None) -> list[Capsule]:
        """Load capsules from a small JSON schema. Returns [] if missing."""
        if not path:
            return _default_capsules()
        p = Path(path)
        if p.is_dir():
            j = p / "anatomy.json"
            p = j
        if not p.exists() or p.suffix != ".json":
            return _default_capsules()
        try:
            with open(p, "r") as f:
                data = json.load(f)
        except Exception:
            return _default_capsules()
        caps: list[Capsule] = []
        for c in data.get("capsules", []):
            caps.append(Capsule(
                name=str(c.get("name", f"link_{len(caps)}")),
                parent=c.get("parent"),
                origin_xyz=tuple(c.get("origin_xyz", (0.0, 0.0, 0.0))),  # type: ignore[arg-type]
                length=float(c.get("length", 0.05)),
                radius=float(c.get("radius", _DEFAULT_CAPSULE_RADIUS)),
            ))
        return caps or _default_capsules()

    # -- self-collision --------------------------------------------------

    def self_collision(self, qpos: list[float]) -> list[tuple[str, str, float]]:
        """Return (link_a, link_b, distance_m) for capsule pairs.

        A trivial chain-FK is applied: each capsule is translated along the
        x-axis by the corresponding qpos value scaled by the parent length.
        This is intentionally coarse; the production path replaces it once
        URDF FK is wired. Adjacent (parent/child) pairs are skipped.
        """
        positions: dict[str, tuple[float, float, float]] = {}
        for i, c in enumerate(self.capsules):
            base = positions.get(c.parent or "", (0.0, 0.0, 0.0)) if c.parent else (0.0, 0.0, 0.0)
            ang = qpos[i] if i < len(qpos) else 0.0
            # Translate along link length, then offset by capsule origin.
            x = base[0] + math.cos(ang) * c.length + c.origin_xyz[0]
            y = base[1] + math.sin(ang) * c.length + c.origin_xyz[1]
            z = base[2] + c.origin_xyz[2]
            positions[c.name] = (x, y, z)
        results: list[tuple[str, str, float]] = []
        caps = self.capsules
        for i in range(len(caps)):
            a = caps[i]
            ax, ay, az = positions[a.name]
            for j in range(i + 1, len(caps)):
                b = caps[j]
                if a.parent == b.name or b.parent == a.name:
                    continue
                bx, by, bz = positions[b.name]
                d = math.sqrt((ax - bx) ** 2 + (ay - by) ** 2 + (az - bz) ** 2) - (a.radius + b.radius)
                results.append((a.name, b.name, d))
        return results


def _default_capsules() -> list[Capsule]:
    """A 5-link toy chain used when URDF/JSON aren't available."""
    chain = ["base", "link1", "link2", "link3", "link4"]
    out: list[Capsule] = []
    for i, name in enumerate(chain):
        out.append(Capsule(
            name=name,
            parent=chain[i - 1] if i > 0 else None,
            origin_xyz=(0.0, 0.0, 0.05 * i),
            length=0.1,
            radius=_DEFAULT_CAPSULE_RADIUS,
        ))
    return out
