#!/usr/bin/env python3
"""OpenAI-compatible HTTP shim backed by the Innate cloud proxy."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


def _add_innate_client_paths() -> None:
    root = os.environ.get("INNATE_OS_ROOT", "/home/jetson1/innate-os")
    for rel in (
        "ros2_ws/src/cloud/clients/proxy-client",
        "ros2_ws/src/cloud/clients/auth-client",
    ):
        path = os.path.join(root, rel)
        if os.path.isdir(path) and path not in sys.path:
            sys.path.insert(0, path)


async def _proxy_chat(payload: dict[str, Any]) -> dict[str, Any]:
    _add_innate_client_paths()
    from innate_proxy import ProxyClient

    proxy = ProxyClient()
    response = await proxy.request_async("openai", "/v1/chat/completions", json=payload)
    return response.json()


class Handler(BaseHTTPRequestHandler):
    server: ShimServer

    def do_GET(self) -> None:  # noqa: N802
        if self.path.rstrip("/") == "/v1/models":
            self._json(
                {
                    "object": "list",
                    "data": [
                        {"id": model, "object": "model", "created": 0, "owned_by": "innate-openai-proxy"}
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
            if not body.get("model"):
                body["model"] = self.server.models[0]
            self._json(asyncio.run(_proxy_chat(body)))
        except Exception as exc:
            self._json(
                {
                    "id": f"chatcmpl-cloud-error-{int(time.time())}",
                    "error": {"message": str(exc), "type": type(exc).__name__},
                },
                status=500,
            )

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"[cloud-shim:{self.server.server_port}] {fmt % args}", flush=True)

    def _json(self, payload: dict[str, Any], *, status: int = 200) -> None:
        raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class ShimServer(ThreadingHTTPServer):
    def __init__(self, address: tuple[str, int], *, models: list[str]) -> None:
        super().__init__(address, Handler)
        self.models = models


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--models", default=os.environ.get("HARNESS_CLOUD_SHIM_MODELS", "gpt-4o-mini,gpt-4o,gpt-5"))
    args = parser.parse_args()
    models = [model.strip() for model in args.models.split(",") if model.strip()] or ["gpt-4o-mini"]
    server = ShimServer((args.host, args.port), models=models)
    print(f"cloud shim up host={args.host} port={args.port} models={','.join(models)} provider=innate-openai-proxy", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
