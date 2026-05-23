#!/usr/bin/env python3
"""OpenAI-compatible HTTP shim backed by `claude --print`.

Runs Claude Code non-interactively and exposes the small subset of the
OpenAI chat API used by the robot harness.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


def _message_text(messages: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for msg in messages:
        role = msg.get("role", "user")
        content = msg.get("content", "")
        if isinstance(content, str):
            parts.append(f"{role}: {content}")
        elif isinstance(content, list):
            chunks = []
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text":
                    chunks.append(str(item.get("text", "")))
                elif isinstance(item, dict) and item.get("type") in {"image_url", "input_image"}:
                    chunks.append("[image omitted by local shim]")
            parts.append(f"{role}: {' '.join(chunks)}")
    return "\n".join(part for part in parts if part.strip())


def _extract_json(text: str) -> Any:
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`").strip()
        if stripped.lower().startswith("json"):
            stripped = stripped[4:].strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start >= 0 and end > start:
        return json.loads(stripped[start : end + 1])
    raise ValueError("no JSON object in Claude output")


def _tool_prompt(body: dict[str, Any]) -> str:
    tools = body.get("tools") or []
    tool_names = [str(tool.get("name")) for tool in tools if isinstance(tool, dict) and tool.get("name")]
    return (
        "You are serving an Anthropic-compatible tool-call endpoint for a robot harness.\n"
        "Return JSON only, with this exact shape:\n"
        "{\"tool_calls\":[{\"name\":\"<tool name>\",\"input\":{...}}]}\n"
        "Do not include markdown or prose.\n\n"
        f"Available tools:\n{json.dumps(tools, indent=2)}\n\n"
        f"Allowed tool names: {', '.join(tool_names)}\n\n"
        "System:\n"
        f"{json.dumps(body.get('system') or '')}\n\n"
        "Messages:\n"
        f"{_message_text(body.get('messages') or [])}"
    )


def _fallback_tool_calls(body: dict[str, Any], reason: str) -> list[dict[str, Any]]:
    tools = body.get("tools") or []
    names = [tool.get("name") for tool in tools if isinstance(tool, dict)]
    if "skip_tick" in names:
        return [{"name": "skip_tick", "input": {"rationale": f"shim fallback: {reason}"}}]
    calls: list[dict[str, Any]] = []
    for name in names:
        if name == "emit_trial":
            calls.append(
                {
                    "name": "emit_trial",
                    "input": {
                        "trial_id": f"claude-plan-{int(time.time())}",
                        "skill": "observe",
                        "params": {},
                        "rationale": f"shim fallback: {reason}",
                    },
                }
            )
        elif name == "summarize":
            calls.append({"name": "summarize", "input": {"markdown": f"Shim fallback summary: {reason}\n"}})
        elif name == "propose":
            calls.append({"name": "propose", "input": {"markdown": "No safe proposal from shim fallback.\n"}})
        elif name == "diff":
            calls.append({"name": "diff", "input": {"diff": ""}})
    return calls or [{"name": str(names[0] if names else "noop"), "input": {"rationale": f"shim fallback: {reason}"}}]


def _fallback_text(reason: str) -> str:
    return f"Claude shim backend unavailable: {reason}"


def _normalize_tool_calls(raw: Any, body: dict[str, Any]) -> list[dict[str, Any]]:
    if isinstance(raw, dict) and isinstance(raw.get("tool_calls"), list):
        candidates = raw["tool_calls"]
    elif isinstance(raw, dict) and raw.get("name") and isinstance(raw.get("input"), dict):
        candidates = [raw]
    elif isinstance(raw, list):
        candidates = raw
    else:
        return _fallback_tool_calls(body, "tool JSON did not contain tool_calls")

    allowed = {tool.get("name") for tool in body.get("tools") or [] if isinstance(tool, dict)}
    calls: list[dict[str, Any]] = []
    for item in candidates:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        inp = item.get("input")
        if name not in allowed or not isinstance(inp, dict):
            continue
        calls.append({"name": name, "input": inp})
    return calls or _fallback_tool_calls(body, "all tool calls failed shape validation")


def _anthropic_message_payload(
    *,
    model: str,
    content_blocks: list[dict[str, Any]],
    stop_reason: str = "end_turn",
) -> dict[str, Any]:
    return {
        "id": f"msg_claude_shim_{int(time.time() * 1000)}",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": content_blocks,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 0, "output_tokens": 0},
    }


def _sse(obj: dict[str, Any], event: str | None = None) -> bytes:
    prefix = f"event: {event}\n" if event else ""
    return f"{prefix}data: {json.dumps(obj, separators=(',', ':'))}\n\n".encode()


def _claude(prompt: str, *, model: str, timeout_s: float, cwd: str) -> str:
    cmd = [
        "claude",
        "--print",
        "--bare",
        "--dangerously-skip-permissions",
        "--permission-mode",
        "dontAsk",
        "--model",
        model,
        prompt,
    ]
    completed = subprocess.run(
        cmd,
        cwd=cwd,
        text=True,
        capture_output=True,
        timeout=timeout_s,
        check=False,
    )
    text = completed.stdout.strip()
    if completed.returncode != 0:
        err = completed.stderr.strip() or text or f"claude exited {completed.returncode}"
        raise RuntimeError(err[-1000:])
    return text


class Handler(BaseHTTPRequestHandler):
    server: ShimServer

    def do_GET(self) -> None:  # noqa: N802
        if self.path.rstrip("/") == "/v1/models":
            self._json(
                {
                    "object": "list",
                    "data": [
                        {"id": model, "object": "model", "created": 0, "owned_by": "claude"}
                        for model in self.server.models
                    ],
                }
            )
            return
        self.send_error(404)

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.rstrip("/")
        if path in {"/v1/messages", "/messages"}:
            self._anthropic_messages()
            return
        if path != "/v1/chat/completions":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            model = str(body.get("model") or self.server.models[0])
            try:
                content = _claude(
                    _message_text(body.get("messages") or []),
                    model=self.server.claude_model or model,
                    timeout_s=self.server.timeout_s,
                    cwd=self.server.cwd,
                )
            except Exception as exc:
                content = _fallback_text(str(exc))
            now = int(time.time())
            self._json(
                {
                    "id": f"chatcmpl-claude-{now}",
                    "object": "chat.completion",
                    "created": now,
                    "model": model,
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": content},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                }
            )
        except Exception as exc:
            self._json({"error": {"message": str(exc), "type": type(exc).__name__}}, status=500)

    def _anthropic_messages(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            model = str(body.get("model") or self.server.models[0])
            actual_model = self.server.claude_model or model
            tools = body.get("tools") or []
            if tools:
                try:
                    raw_text = _claude(
                        _tool_prompt(body),
                        model=actual_model,
                        timeout_s=self.server.timeout_s,
                        cwd=self.server.cwd,
                    )
                    calls = _normalize_tool_calls(_extract_json(raw_text), body)
                except Exception as exc:
                    calls = _fallback_tool_calls(body, str(exc))
                blocks = [
                    {
                        "type": "tool_use",
                        "id": f"toolu_claude_shim_{idx}_{int(time.time() * 1000)}",
                        "name": call["name"],
                        "input": call["input"],
                    }
                    for idx, call in enumerate(calls)
                ]
                stop_reason = "tool_use"
            else:
                try:
                    text = _claude(
                        _message_text(body.get("messages") or []),
                        model=actual_model,
                        timeout_s=self.server.timeout_s,
                        cwd=self.server.cwd,
                    )
                except Exception as exc:
                    text = _fallback_text(str(exc))
                blocks = [{"type": "text", "text": text}]
                stop_reason = "end_turn"

            if body.get("stream") is True:
                self._anthropic_stream(model=model, blocks=blocks, stop_reason=stop_reason)
            else:
                self._json(_anthropic_message_payload(model=model, content_blocks=blocks, stop_reason=stop_reason))
        except Exception as exc:
            self._json({"type": "error", "error": {"type": type(exc).__name__, "message": str(exc)}}, status=500)

    def _anthropic_stream(self, *, model: str, blocks: list[dict[str, Any]], stop_reason: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        message = _anthropic_message_payload(model=model, content_blocks=[], stop_reason=None)
        self.wfile.write(_sse({"type": "message_start", "message": message}, "message_start"))
        for idx, block in enumerate(blocks):
            self.wfile.write(
                _sse(
                    {"type": "content_block_start", "index": idx, "content_block": {**block, "text": block.get("text", "")}},
                    "content_block_start",
                )
            )
            if block.get("type") == "text":
                text = str(block.get("text") or "")
                if text:
                    self.wfile.write(
                        _sse(
                            {"type": "content_block_delta", "index": idx, "delta": {"type": "text_delta", "text": text}},
                            "content_block_delta",
                        )
                    )
            elif block.get("type") == "tool_use":
                self.wfile.write(
                    _sse(
                        {
                            "type": "content_block_delta",
                            "index": idx,
                            "delta": {
                                "type": "input_json_delta",
                                "partial_json": json.dumps(block.get("input") or {}, separators=(",", ":")),
                            },
                        },
                        "content_block_delta",
                    )
                )
            self.wfile.write(
                _sse(
                    {"type": "content_block_stop", "index": idx, "content_block": block},
                    "content_block_stop",
                )
            )
        self.wfile.write(
            _sse(
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                    "usage": {"output_tokens": 0},
                },
                "message_delta",
            )
        )
        self.wfile.write(_sse({"type": "message_stop"}, "message_stop"))

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"[claude-shim:{self.server.server_port}] {fmt % args}", flush=True)

    def _json(self, payload: dict[str, Any], *, status: int = 200) -> None:
        raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class ShimServer(ThreadingHTTPServer):
    def __init__(self, address: tuple[str, int], *, models: list[str], claude_model: str, timeout_s: float, cwd: str) -> None:
        super().__init__(address, Handler)
        self.models = models
        self.claude_model = claude_model
        self.timeout_s = timeout_s
        self.cwd = cwd


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--models", default=os.environ.get("HARNESS_CLAUDE_SHIM_MODELS", "claude-sonnet-4-6,sonnet,opus"))
    parser.add_argument("--claude-model", default=os.environ.get("HARNESS_CLAUDE_MODEL", ""))
    parser.add_argument("--timeout-s", type=float, default=float(os.environ.get("HARNESS_CLAUDE_SHIM_TIMEOUT_S", "60")))
    parser.add_argument("--cwd", default=os.environ.get("HARNESS_ROOT", os.getcwd()))
    args = parser.parse_args()
    models = [model.strip() for model in args.models.split(",") if model.strip()] or ["sonnet"]
    server = ShimServer(
        (args.host, args.port),
        models=models,
        claude_model=args.claude_model,
        timeout_s=args.timeout_s,
        cwd=args.cwd,
    )
    print(
        f"claude shim up host={args.host} port={args.port} models={','.join(models)} "
        f"claude_model={args.claude_model or '<request-model>'} dangerously_skip_permissions=true",
        flush=True,
    )
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
