"""Unit tests for harness_control.sft.adapter_swap (AdapterSwap + Modelfile)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest

from harness_control.errors import HarnessError
from harness_control.sft.adapter_swap import (
    AdapterSwap,
    MODELFILE_TEMPLATE,
    render_modelfile,
)


# ---------------------------------------------------------------------------
# Fake httpx client (mock Ollama API)
# ---------------------------------------------------------------------------


@dataclass
class _FakeResponse:
    """Stand-in for httpx.Response with the methods AdapterSwap actually calls."""

    status_code: int
    body: Any = b""

    @property
    def text(self) -> str:
        if isinstance(self.body, bytes):
            return self.body.decode("utf-8", errors="ignore")
        return str(self.body)

    def json(self) -> Any:
        if isinstance(self.body, (bytes, str)):
            return json.loads(self.body)
        return self.body


@dataclass
class FakeHttpxClient:
    """Minimal stand-in: records all requests, returns scripted responses."""

    tags_body: Any = field(default_factory=lambda: {"models": [
        {"name": "qwen2.5:3b", "size": 1},
        {"name": "orch-v1", "size": 2},
    ]})
    create_status: int = 200
    create_should_raise: bool = False
    calls: list[tuple[str, str, dict | None]] = field(default_factory=list)

    def get(self, url: str) -> _FakeResponse:
        self.calls.append(("GET", url, None))
        if url.endswith("/api/tags"):
            return _FakeResponse(200, body=json.dumps(self.tags_body).encode())
        return _FakeResponse(404, body=b"unknown")

    def post(self, url: str, json: dict | None = None) -> _FakeResponse:
        self.calls.append(("POST", url, json))
        if self.create_should_raise:
            raise httpx.ConnectError("boom")
        return _FakeResponse(self.create_status, body=b"{}")

    def close(self) -> None:
        return None


# ---------------------------------------------------------------------------
# Modelfile templating
# ---------------------------------------------------------------------------


def test_render_modelfile_format() -> None:
    """Renders exactly 'FROM <base>\\nADAPTER <path>\\n'."""
    body = render_modelfile("qwen2.5:3b", "/state/lora/exp-1.gguf")
    assert body == "FROM qwen2.5:3b\nADAPTER /state/lora/exp-1.gguf\n"
    assert "FROM" in MODELFILE_TEMPLATE and "ADAPTER" in MODELFILE_TEMPLATE


def test_render_modelfile_rejects_empty_base() -> None:
    """Empty base or adapter_path raises HarnessError."""
    with pytest.raises(HarnessError):
        render_modelfile("", "/x.gguf")
    with pytest.raises(HarnessError):
        render_modelfile("qwen2.5:3b", "")


# ---------------------------------------------------------------------------
# list_models + create_modelfile
# ---------------------------------------------------------------------------


def test_list_models_returns_parsed_list(tmp_path: Path) -> None:
    """list_models returns the `models` array from /api/tags."""
    fake = FakeHttpxClient()
    swap = AdapterSwap(state_dir=tmp_path, client=fake)
    models = swap.list_models()
    assert [m["name"] for m in models] == ["qwen2.5:3b", "orch-v1"]
    assert fake.calls[0] == ("GET", "http://127.0.0.1:11434/api/tags", None)


def test_list_models_http_error_raises(tmp_path: Path) -> None:
    """A non-200 from /api/tags surfaces as HarnessError."""
    fake = FakeHttpxClient()
    fake.tags_body = "not-json-body"  # makes resp.json() raise
    # tweak GET behavior to return 500
    orig_get = fake.get
    def _get(url: str) -> _FakeResponse:  # noqa: ANN001
        fake.calls.append(("GET", url, None))
        return _FakeResponse(500, body=b"internal")
    fake.get = _get  # type: ignore[assignment]
    swap = AdapterSwap(state_dir=tmp_path, client=fake)
    with pytest.raises(HarnessError):
        swap.list_models()


def test_create_modelfile_writes_and_posts(tmp_path: Path) -> None:
    """create_modelfile writes a Modelfile and POSTs /api/create to Ollama."""
    fake = FakeHttpxClient()
    swap = AdapterSwap(
        state_dir=tmp_path, modelfile_dir=tmp_path / "mf", client=fake,
    )
    out = swap.create_modelfile("qwen2.5:3b", "/x.gguf", "orch-v2")
    assert out.is_file()
    assert out.read_text(encoding="utf-8") == "FROM qwen2.5:3b\nADAPTER /x.gguf\n"
    # POST occurred with name + modelfile body.
    posts = [c for c in fake.calls if c[0] == "POST"]
    assert len(posts) == 1
    method, url, body = posts[0]
    assert url == "http://127.0.0.1:11434/api/create"
    assert body is not None and body["name"] == "orch-v2"
    assert "FROM qwen2.5:3b" in body["modelfile"]


def test_create_modelfile_transport_error_raises(tmp_path: Path) -> None:
    """An httpx.HTTPError during create surfaces as HarnessError."""
    fake = FakeHttpxClient(create_should_raise=True)
    swap = AdapterSwap(state_dir=tmp_path, client=fake)
    with pytest.raises(HarnessError):
        swap.create_modelfile("qwen2.5:3b", "/x.gguf", "orch-v2")


def test_create_modelfile_non_2xx_raises(tmp_path: Path) -> None:
    """A 400/500 response surfaces as HarnessError."""
    fake = FakeHttpxClient(create_status=400)
    swap = AdapterSwap(state_dir=tmp_path, client=fake)
    with pytest.raises(HarnessError):
        swap.create_modelfile("qwen2.5:3b", "/x.gguf", "orch-v2")


def test_create_modelfile_empty_tag_raises(tmp_path: Path) -> None:
    """An empty tag is rejected up-front."""
    fake = FakeHttpxClient()
    swap = AdapterSwap(state_dir=tmp_path, client=fake)
    with pytest.raises(HarnessError):
        swap.create_modelfile("qwen2.5:3b", "/x.gguf", "")


# ---------------------------------------------------------------------------
# swap + rollback round-trip
# ---------------------------------------------------------------------------


def test_swap_creates_pointer_when_missing(tmp_path: Path) -> None:
    """swap() with no existing pointer writes a v1 pointer with no history."""
    fake = FakeHttpxClient()
    swap = AdapterSwap(state_dir=tmp_path, client=fake)
    result = swap.swap("pick_socks", "orch-v1")
    assert result.skill == "pick_socks"
    assert result.tag == "orch-v1"
    assert result.previous_tag is None
    data = json.loads(Path(result.pointer_path).read_text())
    assert data["active_adapter"] == "orch-v1"
    assert data["baseline_adapter"] is None
    assert data["history"] == []
    assert data["version"] == 1


def test_swap_records_previous_in_history(tmp_path: Path) -> None:
    """Second swap puts the old active into history with the right version."""
    fake = FakeHttpxClient()
    swap = AdapterSwap(state_dir=tmp_path, client=fake)
    swap.swap("pick_socks", "orch-v1")
    swap.swap("pick_socks", "orch-v2")
    ptr = json.loads((tmp_path / "pick_socks_active_adapter.json").read_text())
    assert ptr["active_adapter"] == "orch-v2"
    assert ptr["baseline_adapter"] == "orch-v1"
    assert ptr["version"] == 2
    assert len(ptr["history"]) == 1
    assert ptr["history"][0]["active_adapter"] == "orch-v1"


def test_swap_then_rollback_restores_previous(tmp_path: Path) -> None:
    """swap v1 → swap v2 → rollback brings back v1 as active."""
    fake = FakeHttpxClient()
    swap = AdapterSwap(state_dir=tmp_path, client=fake)
    swap.swap("pick_socks", "orch-v1")
    swap.swap("pick_socks", "orch-v2")
    result = swap.rollback("pick_socks")
    assert result.tag == "orch-v1"
    assert result.previous_tag == "orch-v2"
    ptr = json.loads((tmp_path / "pick_socks_active_adapter.json").read_text())
    assert ptr["active_adapter"] == "orch-v1"
    # v2 is now in history (so it could be redone).
    in_hist = [h["active_adapter"] for h in ptr["history"]]
    assert "orch-v2" in in_hist


def test_rollback_no_pointer_raises(tmp_path: Path) -> None:
    """rollback() on a missing pointer file → HarnessError."""
    fake = FakeHttpxClient()
    swap = AdapterSwap(state_dir=tmp_path, client=fake)
    with pytest.raises(HarnessError):
        swap.rollback("pick_socks")


def test_rollback_empty_history_raises(tmp_path: Path) -> None:
    """rollback() with a single swap (no history) → HarnessError."""
    fake = FakeHttpxClient()
    swap = AdapterSwap(state_dir=tmp_path, client=fake)
    swap.swap("pick_socks", "orch-v1")
    with pytest.raises(HarnessError):
        swap.rollback("pick_socks")


def test_swap_reads_existing_lora_promoter_pointer(tmp_path: Path) -> None:
    """AdapterSwap consumes the pointer schema LoraPromoter writes."""
    # Simulate what LoraPromoter wrote.
    pointer = {
        "skill": "pick_socks",
        "active_adapter": "candidate-v3",
        "baseline_adapter": "orch-v2",
        "version": 3,
        "promoted_at": "2026-05-16T20:10:30Z",
        "history": [
            {"version": 2, "active_adapter": "orch-v2", "baseline_adapter": "orch-v1",
             "promoted_at": "2026-05-16T18:00:00Z"},
        ],
    }
    (tmp_path / "pick_socks_active_adapter.json").write_text(json.dumps(pointer))
    fake = FakeHttpxClient()
    swap = AdapterSwap(state_dir=tmp_path, client=fake)
    # rollback should return us to orch-v2.
    result = swap.rollback("pick_socks")
    assert result.tag == "orch-v2"
    ptr = json.loads((tmp_path / "pick_socks_active_adapter.json").read_text())
    assert ptr["active_adapter"] == "orch-v2"


def test_close_is_safe(tmp_path: Path) -> None:
    """AdapterSwap is a context manager; close()/__exit__ never raise."""
    fake = FakeHttpxClient()
    with AdapterSwap(state_dir=tmp_path, client=fake) as swap:
        swap.swap("s", "t")
    # Re-close is a no-op.
    swap.close()


def test_swap_validates_args(tmp_path: Path) -> None:
    """Empty skill or tag → HarnessError up-front."""
    fake = FakeHttpxClient()
    swap = AdapterSwap(state_dir=tmp_path, client=fake)
    with pytest.raises(HarnessError):
        swap.swap("", "tag")
    with pytest.raises(HarnessError):
        swap.swap("skill", "")
