# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
import io
import json
from datetime import UTC, datetime

from pishow import notify

TOKEN = "123456:" + "C" * 35


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def test_uploads_photos_from_allowed_chats_and_remembers_offset(paths, tmp_path):
    jpeg = b"\xff\xd8 test photo"
    requests = []
    updates = [{
        "update_id": 10,
        "message": {
            "date": int(datetime(2026, 12, 18, 10, 0, tzinfo=UTC).timestamp()),
            "chat": {"id": 42},
            "photo": [
                {"file_id": "small", "file_size": 10, "width": 10, "height": 10},
                {"file_id": "big", "file_size": 99, "width": 100, "height": 80},
            ],
        },
    }, {
        "update_id": 11,
        "message": {"chat": {"id": 99}, "photo": [{"file_id": "bad"}]},
    }]

    def opener(request, timeout):
        url = request.full_url
        requests.append(url)
        if "/getUpdates" in url:
            return Response(json.dumps({"ok": True, "result": updates}).encode())
        if "/getFile?" in url:
            assert "file_id=big" in url
            return Response(json.dumps(
                {"ok": True, "result": {"file_path": "photos/a.jpg"}}).encode())
        if "/file/bot" in url and url.endswith("/photos/a.jpg"):
            return Response(jpeg)
        raise AssertionError(url)

    stored = []

    def store(name, data, size):
        stored.append((name, data.read(), size))
        return name, ""

    state = paths.data_dir / "telegram.json"
    uploader = notify.Uploads(state, lambda: (True, TOKEN, ["42"], "frame"), store, opener=opener)
    assert uploader.poll_once() == 1
    assert stored == [("telegram-20261218-100000.jpg", jpeg, len(jpeg))]
    assert json.loads(state.read_text()) == {"offset": 11}

    # the next poll asks for later updates only
    requests.clear()
    updates[:] = []
    assert uploader.poll_once() == 0
    assert any("offset=12" in url for url in requests)


def test_uploads_do_nothing_while_telegram_is_off(paths):
    def opener(request, timeout):
        raise AssertionError("must not call Telegram")

    uploader = notify.Uploads(paths.data_dir / "telegram.json",
                              lambda: (False, TOKEN, ["42"], "frame"),
                              lambda *a: ("", ""), opener=opener)
    assert uploader.poll_once() == 0


def test_uploads_keep_a_photo_whose_download_failed(paths):
    updates = [{"update_id": 20, "message": {"chat": {"id": 42}, "photo": [{"file_id": "p"}]}}]
    tries = []

    def opener(request, timeout):
        url = request.full_url
        if "/getUpdates" in url:
            tries.append(url)
            return Response(json.dumps({"ok": True, "result": updates}).encode())
        if "/getFile?" in url:
            return Response(json.dumps(
                {"ok": True, "result": {"file_path": "photos/p.jpg"}}).encode())
        raise OSError("network down")

    state = paths.data_dir / "telegram.json"
    uploader = notify.Uploads(state, lambda: (True, TOKEN, ["42"], "frame"),
                              lambda *a: ("x", ""), opener=opener)
    for _ in range(notify.UPLOAD_TRIES - 1):
        assert uploader.poll_once() == 0
        assert uploader.offset is None  # asked again at the next poll
    assert uploader.poll_once() == 0
    assert uploader.offset == 20  # given up: later photos must not wait forever
    assert len(tries) == notify.UPLOAD_TRIES
