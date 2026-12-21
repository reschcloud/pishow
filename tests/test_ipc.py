# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
import socket
import stat
import tempfile
from pathlib import Path

import pytest

from pishow import ipc


@pytest.fixture
def sock_path():
    # a short path: Unix socket names are limited to about 107 bytes
    with tempfile.TemporaryDirectory(prefix="ipc") as folder:
        yield Path(folder) / "d.sock"


def test_request_and_answer(sock_path):
    server = ipc.serve(sock_path, lambda m: {"ok": True, "echo": m})
    try:
        assert stat.S_IMODE(sock_path.stat().st_mode) == 0o600  # only the pishow user
        answer = ipc.request(sock_path, "status", value=3)
        assert answer == {"ok": True, "echo": {"cmd": "status", "value": 3}}
    finally:
        server.shutdown()
        server.server_close()


def test_a_failing_handler_and_a_bad_line_give_an_error_answer(sock_path):
    def handler(message):
        raise KeyError("boom")

    server = ipc.serve(sock_path, handler)
    try:
        answer = ipc.request(sock_path, "x")
        assert answer["ok"] is False and "boom" in answer["error"]
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(3)
            sock.connect(str(sock_path))
            sock.sendall(b"[1, 2]\n")  # JSON, but not an object
            assert b'"ok": false' in sock.recv(4096)
    finally:
        server.shutdown()
        server.server_close()


def test_too_long_answer_and_no_display(sock_path):
    server = ipc.serve(sock_path, lambda m: {"ok": True, "blob": "x" * (ipc.MAX_LINE + 10)})
    try:
        with pytest.raises(ipc.IpcError, match="too long"):
            ipc.request(sock_path, "status")
    finally:
        server.shutdown()
        server.server_close()
    sock_path.unlink(missing_ok=True)
    with pytest.raises(ipc.IpcError):  # the display is not running
        ipc.request(sock_path, "status", timeout=0.5)
