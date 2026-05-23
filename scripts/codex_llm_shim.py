#!/usr/bin/env python3
"""Tiny OpenAI-compatible HTTP shim backed by `codex exec --yolo`.

This is intentionally small: it satisfies the harness-local `/v1/models`
health check and forwards `/v1/chat/completions` prompts to Codex for robot
skills that expect a local OpenAI-style endpoint.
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
            chunks: list[str] = []
            for item in content:
                if not isinstance(item, dict):
                    continue
                if item.get("type") == "text":
                    chunks.append(str(item.get("text", "")))
                elif item.get("type") in {"image_url", "input_image"}:
                    chunks.append("[image omitted by local shim]")
            parts.append(f"{role}: {' '.join(chunks)}")
        else:
            parts.append(f"{role}: {content!r}")
    return "\n".join(part for part in parts if part.strip())


def _codex(prompt: str, *, model: str, timeout_s: float, cwd: str) -> str:
    cmd = [
        "codex",
        "--yolo",
        "exec",
        "--skip-git-repo-check",
    ]
    if model:
        cmd.extend(["--model", model])
    cmd.append(prompt)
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
        err = completed.stderr.strip() or text or f"codex exited {completed.returncode}"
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
                        {
                            "id": model,
                            "object": "model",
                            "created": 0,
                            "owned_by": "codex",
                        }
                        for model in self.server.models
                    ],
                }
            )
            return
        self.send_error(404)

    def do_POST(self) -> None:  # noqa: N802
        if self.path.rstrip("/") != "/v1/chat/completions":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            messages = body.get("messages") or []
            prompt = _message_text(messages)
            model = str(body.get("model") or self.server.models[0])
            codex_model = self.server.codex_model
            content = _codex(
                prompt,
                model=codex_model,
                timeout_s=self.server.timeout_s,
                cwd=self.server.cwd,
            )
            now = int(time.time())
            self._json(
                {
                    "id": f"chatcmpl-codex-{now}",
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
                    "usage": {
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                        "total_tokens": 0,
                    },
                }
            )
        except Exception as exc:
            self._json({"error": {"message": str(exc), "type": type(exc).__name__}}, status=500)

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"[codex-shim:{self.server.server_port}] {fmt % args}", flush=True)

    def _json(self, payload: dict[str, Any], *, status: int = 200) -> None:
        raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class ShimServer(ThreadingHTTPServer):
    def __init__(
        self,
        address: tuple[str, int],
        *,
        models: list[str],
        codex_model: str,
        timeout_s: float,
        cwd: str,
    ) -> None:
        super().__init__(address, Handler)
        self.models = models
        self.codex_model = codex_model
        self.timeout_s = timeout_s
        self.cwd = cwd


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument(
        "--models",
        default=os.environ.get("HARNESS_CODEX_SHIM_MODELS", "gpt-5.5-fast,gpt-5.5,codex-default,gpt-5,gpt-5.1"),
        help="Comma-separated model IDs to advertise on /v1/models.",
    )
    parser.add_argument(
        "--codex-model",
        default=os.environ.get("HARNESS_CODEX_MODEL", ""),
        help="Actual Codex CLI model. Defaults to Codex CLI account/config default.",
    )
    parser.add_argument("--timeout-s", type=float, default=float(os.environ.get("HARNESS_CODEX_SHIM_TIMEOUT_S", "60")))
    parser.add_argument("--cwd", default=os.environ.get("HARNESS_ROOT", str(os.getcwd())))
    args = parser.parse_args()
    models = [model.strip() for model in args.models.split(",") if model.strip()]

    server = ShimServer(
        (args.host, args.port),
        models=models or ["gpt-5"],
        codex_model=args.codex_model,
        timeout_s=args.timeout_s,
        cwd=args.cwd,
    )
    print(
        f"codex shim up host={args.host} port={args.port} models={','.join(models)} "
        f"codex_model={args.codex_model or '<request-model>'} yolo=true",
        flush=True,
    )
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
