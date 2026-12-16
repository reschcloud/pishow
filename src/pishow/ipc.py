# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Commands from the server to the display: one JSON line in, one JSON line out, over a
Unix socket that only the pishow user can open."""

from __future__ import annotations

import json
import logging
import os
import socket
import socketserver
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

Handler = Callable[[dict[str, Any]], dict[str, Any]]
MAX_LINE = 64 * 1024


class IpcError(RuntimeError):
    """The display did not answer (not running, restarting or busy)."""


def request(path: Path, command: str, timeout: float = 3.0, **args: Any) -> dict[str, Any]:
    payload = json.dumps({"cmd": command, **args}).encode() + b"\n"
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(str(path))
            sock.sendall(payload)
            data = b""
            while not data.endswith(b"\n"):
                chunk = sock.recv(65536)
                if not chunk:
                    break
                data += chunk
                if len(data) > MAX_LINE:
                    raise IpcError("answer too long")
    except OSError as exc:
        raise IpcError(str(exc)) from exc
    try:
        return json.loads(data)
    except ValueError as exc:
        raise IpcError("invalid answer") from exc


class _RequestHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        line = self.rfile.readline(MAX_LINE)
        try:
            message = json.loads(line)
            if not isinstance(message, dict):
                raise ValueError("not an object")
            answer = self.server.handler(message)  # type: ignore[attr-defined]
        except Exception as exc:
            log.warning("ipc: %s", exc)
            answer = {"ok": False, "error": str(exc)}
        try:
            self.wfile.write(json.dumps(answer).encode() + b"\n")
        except OSError:
            # the server gave up waiting (the display was busy, e.g. opening the screen)
            log.debug("ipc: client gone before the answer")


class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def serve(path: Path, handler: Handler) -> socketserver.BaseServer:
    """Start answering on ``path`` in a background thread."""
    path.unlink(missing_ok=True)
    old_umask = os.umask(0o177)
    try:
        server = _Server(str(path), _RequestHandler)
    finally:
        os.umask(old_umask)
    server.handler = handler  # type: ignore[attr-defined]
    threading.Thread(target=server.serve_forever, name="ipc", daemon=True).start()
    return server
