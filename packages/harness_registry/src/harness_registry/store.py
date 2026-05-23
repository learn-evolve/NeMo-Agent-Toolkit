"""SQLite-backed rewrite registry."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

TriggerKind = Literal["streak", "episode", "operator"]
ArtifactKind = Literal["tree", "skill", "prompt"]
RewriteStatus = Literal["proposed", "tested", "promoted", "rejected", "retired"]

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_DB_PATH = REPO_ROOT / "runs" / "registry.db"


SCHEMA = """
CREATE TABLE IF NOT EXISTS rewrites (
    id                   INTEGER PRIMARY KEY,
    trigger_kind         TEXT NOT NULL CHECK (trigger_kind IN ('streak', 'episode', 'operator')),
    trigger_payload_ref  TEXT NOT NULL,
    captured_window_ref  TEXT NOT NULL,
    artifact_kind        TEXT NOT NULL CHECK (artifact_kind IN ('tree', 'skill', 'prompt')),
    artifact_path        TEXT NOT NULL,
    parent_artifact_id   INTEGER REFERENCES rewrites(id),
    oe_iters             INTEGER NOT NULL DEFAULT 0,
    oe_score             REAL,
    eval_score           REAL,
    status               TEXT NOT NULL CHECK (status IN ('proposed', 'tested', 'promoted', 'rejected', 'retired')),
    created_at           TEXT NOT NULL,
    promoted_at          TEXT,
    retired_at           TEXT
);

CREATE INDEX IF NOT EXISTS idx_rewrites_status        ON rewrites(status);
CREATE INDEX IF NOT EXISTS idx_rewrites_artifact_kind ON rewrites(artifact_kind);
CREATE INDEX IF NOT EXISTS idx_rewrites_created_at    ON rewrites(created_at);

CREATE TABLE IF NOT EXISTS skills_catalog (
    skill_name           TEXT PRIMARY KEY,
    current_rewrite_id   INTEGER REFERENCES rewrites(id),
    last_eval_score      REAL,
    promotion_count      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS bt_trees_catalog (
    tree_name            TEXT PRIMARY KEY,
    current_rewrite_id   INTEGER REFERENCES rewrites(id),
    current_path         TEXT NOT NULL,
    last_eval_score      REAL,
    promotion_count      INTEGER NOT NULL DEFAULT 0
);
"""


@dataclass(frozen=True)
class Rewrite:
    id: int
    trigger_kind: TriggerKind
    trigger_payload_ref: str
    captured_window_ref: str
    artifact_kind: ArtifactKind
    artifact_path: str
    parent_artifact_id: int | None
    oe_iters: int
    oe_score: float | None
    eval_score: float | None
    status: RewriteStatus
    created_at: str
    promoted_at: str | None
    retired_at: str | None

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Rewrite:
        return cls(**dict(row))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "trigger_kind": self.trigger_kind,
            "trigger_payload_ref": self.trigger_payload_ref,
            "captured_window_ref": self.captured_window_ref,
            "artifact_kind": self.artifact_kind,
            "artifact_path": self.artifact_path,
            "parent_artifact_id": self.parent_artifact_id,
            "oe_iters": self.oe_iters,
            "oe_score": self.oe_score,
            "eval_score": self.eval_score,
            "status": self.status,
            "created_at": self.created_at,
            "promoted_at": self.promoted_at,
            "retired_at": self.retired_at,
        }


class RegistryStore:
    """Small synchronous SQLite registry API."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    def initialize(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def add_rewrite(
        self,
        *,
        trigger_kind: TriggerKind,
        trigger_payload_ref: str,
        captured_window_ref: str,
        artifact_kind: ArtifactKind,
        artifact_path: str,
        parent_artifact_id: int | None = None,
        oe_iters: int = 0,
        oe_score: float | None = None,
        eval_score: float | None = None,
        status: RewriteStatus = "proposed",
    ) -> Rewrite:
        self.initialize()
        created_at = _now()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO rewrites (
                    trigger_kind, trigger_payload_ref, captured_window_ref,
                    artifact_kind, artifact_path, parent_artifact_id,
                    oe_iters, oe_score, eval_score, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trigger_kind,
                    trigger_payload_ref,
                    captured_window_ref,
                    artifact_kind,
                    artifact_path,
                    parent_artifact_id,
                    oe_iters,
                    oe_score,
                    eval_score,
                    status,
                    created_at,
                ),
            )
            rewrite_id = int(cursor.lastrowid)
        return self.get_rewrite(rewrite_id)

    def get_rewrite(self, rewrite_id: int) -> Rewrite:
        self.initialize()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM rewrites WHERE id = ?", (rewrite_id,)).fetchone()
        if row is None:
            raise KeyError(f"rewrite {rewrite_id} not found")
        return Rewrite.from_row(row)

    def list_rewrites(
        self,
        *,
        status: RewriteStatus | None = None,
        artifact_kind: ArtifactKind | None = None,
        limit: int = 100,
    ) -> list[Rewrite]:
        self.initialize()
        clauses: list[str] = []
        params: list[Any] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if artifact_kind is not None:
            clauses.append("artifact_kind = ?")
            params.append(artifact_kind)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM rewrites {where} ORDER BY created_at DESC, id DESC LIMIT ?",
                params,
            ).fetchall()
        return [Rewrite.from_row(row) for row in rows]

    def retire_rewrite(self, rewrite_id: int, *, reason: str | None = None) -> Rewrite:
        self.initialize()
        retired_at = _now()
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE rewrites SET status = 'retired', retired_at = ? WHERE id = ?",
                (retired_at, rewrite_id),
            )
            if cursor.rowcount == 0:
                raise KeyError(f"rewrite {rewrite_id} not found")
            if reason:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS rewrite_notes (
                        rewrite_id INTEGER NOT NULL REFERENCES rewrites(id),
                        created_at TEXT NOT NULL,
                        note TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    "INSERT INTO rewrite_notes (rewrite_id, created_at, note) VALUES (?, ?, ?)",
                    (rewrite_id, retired_at, reason),
                )
        return self.get_rewrite(rewrite_id)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn


def rewrites_to_dicts(rewrites: Iterable[Rewrite]) -> list[dict[str, Any]]:
    return [rewrite.to_dict() for rewrite in rewrites]


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
