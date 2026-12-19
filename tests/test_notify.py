# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
import io
import json
import urllib.error
from datetime import UTC, datetime, timedelta

import pytest

from pishow import notify

TOKEN = "123456:" + "A" * 35


def test_message_has_six_lines_with_the_name_of_the_frame():
    text = notify.format_message("error", "Source <Fotos> failed", "Wohnzimmer & Co",
                                 "2026-12-17 10:00:00 UTC")
    assert text.split("\n") == ["<b>pishow</b>", "Wohnzimmer &amp; Co", "",
                                "❌ Source &lt;Fotos&gt; failed", "", "2026-12-17 10:00:00 UTC"]


class Opener:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(json.dumps(answer).encode())


def test_send_to_every_chat_and_never_show_the_token(monkeypatch):
    monkeypatch.setattr(notify.time, "sleep", lambda s: None)
    opener = Opener({"ok": True}, {"ok": True})
    notify.send(TOKEN, ["1", "-2"], "x", opener=opener)
    assert [r.data.decode().split("&")[0] for r in opener.requests] == ["chat_id=1",
                                                                        "chat_id=-2"]
    failing = Opener(urllib.error.HTTPError("u", 401, "no", None, None),
                     *[OSError(f"cannot reach /bot{TOKEN}/sendMessage")] * 3)
    with pytest.raises(RuntimeError) as err:
        notify.send(TOKEN, ["1", "2"], "x", opener=failing)
    assert "HTTP 401" in str(err.value) and TOKEN not in str(err.value)
    assert "***" in str(err.value)


def test_find_chats_that_wrote_to_the_bot():
    opener = Opener({"ok": True, "result": [
        {"message": {"chat": {"id": 42}}}, {"message": {"chat": {"id": 42}}},
        {"my_chat_member": {"chat": {"id": -100}}}, {"edited_message": {}}]})
    assert notify.find_chats(TOKEN, opener=opener) == ["42", "-100"]
    with pytest.raises(RuntimeError) as err:
        notify.find_chats(TOKEN, opener=Opener(OSError(TOKEN)))
    assert TOKEN not in str(err.value)


def notifier(on=True):
    n = notify.Notifier(lambda: (on, TOKEN, ["1"], "frame"))
    sent = []
    n.post = lambda status, message: sent.append((status, message))  # type: ignore[method-assign]
    return n, sent


def test_only_changes_are_sent():
    n, sent = notifier()
    assert not n.change("sync:a", "ok", "fine")  # ok from the start: no news
    assert n.change("sync:a", "error", "failed")
    assert not n.change("sync:a", "error", "failed again")
    assert n.change("sync:a", "ok", "works again")
    assert sent == [("error", "failed"), ("ok", "works again")]


def test_nothing_is_queued_before_it_is_set_up():
    n = notify.Notifier(lambda: (True, "", ["1"], "frame"))
    n.post("error", "x")
    assert n._queue.empty()
    n = notify.Notifier(lambda: (False, TOKEN, ["1"], "frame"))
    n.post("error", "x")
    assert n._queue.empty()
    assert notify.Notifier(lambda: (True, TOKEN, [], "x")).test() == "missing"


def test_watcher_reports_disk_display_and_update_once(tmp_path):
    n, sent = notifier()
    disk = {"total": 100 * 1024**3, "free": 10 * 1024**2}
    up = [True]
    now = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)
    state = {"running": False, "last_result": "rolled back",
             "last_run": (now - timedelta(minutes=5)).isoformat()}
    w = notify.Watcher(n, tmp_path / "notify.json", disk=lambda: disk,
                       display_up=lambda: up[0], update_state=lambda: state,
                       update_version=lambda: "0.3.0", current="0.2.2")
    w.check(now)
    assert sent == [("warn", "SD card almost full: 10 MB free."),
                    ("warn", "Update to pishow 0.3.0 failed. The previous version runs again.")]
    sent.clear()
    up[0] = False
    for _ in range(notify.DISPLAY_DOWN_CHECKS):
        w.check(now)
    assert [s for s, _ in sent] == ["error"]  # the display, after 3 checks; update only once
    sent.clear()
    disk["free"] = 50 * 1024**3
    up[0] = True
    w.check(now)
    assert [s for s, _ in sent] == ["ok", "ok"]
    # an old result after a restart is no news
    w2 = notify.Watcher(n, tmp_path / "other.json", disk=lambda: None,
                        display_up=lambda: True, update_state=lambda: state,
                        update_version=lambda: "0.3.0", current="0.2.2")
    sent.clear()
    w2.check(now + timedelta(days=1))
    assert sent == []


def test_watcher_reports_changes_for_the_logs(tmp_path):
    n, _ = notifier()
    disk = {"total": 100 * 1024**3, "free": 10 * 1024**2}
    now = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)
    state = {"running": False, "last_result": "rolled back",
             "last_run": (now - timedelta(minutes=5)).isoformat()}
    events = []
    w = notify.Watcher(
        n, tmp_path / "notify.json", disk=lambda: disk, display_up=lambda: False,
        update_state=lambda: state, update_version=lambda: "0.3.0", current="0.2.2",
        on_event=lambda kind, level, data: events.append((kind, level, data)))
    for _ in range(notify.DISPLAY_DOWN_CHECKS):
        w.check(now)
    assert events == [
        ("disk_low", "warn", {"mb": 10}),
        ("update_rolled_back", "warn", {"version": "0.3.0"}),
        ("display_down", "error", {}),
    ]
    events.clear()
    disk["free"] = 50 * 1024**3
    w.display_up = lambda: True
    w.check(now)
    assert events == [("disk_ok", "ok", {}), ("display_ok", "ok", {})]
