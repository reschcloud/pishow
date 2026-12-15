# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
import json
from datetime import time
from importlib import resources

from pishow import db, i18n, schedule
from pishow.config import Source
from pishow.credentials import hash_password, verify_password
from pishow.display.screen import connected_outputs
from pishow.sources import rclone


def test_dictionaries_have_the_same_keys():
    de = json.loads(resources.files("pishow").joinpath("locales/de.json").read_text())
    en = json.loads(resources.files("pishow").joinpath("locales/en.json").read_text())
    assert set(de) == set(en)


def test_pick_language():
    assert i18n.pick_language("de-DE,de;q=0.9,en;q=0.8") == "de"
    assert i18n.pick_language("fr,en;q=0.5,de;q=0.4") == "en"
    assert i18n.pick_language(None) == "en"


def test_schedule():
    assert schedule.wanted_on(time(8), "07:00", "23:00")
    assert not schedule.wanted_on(time(23, 30), "07:00", "23:00")
    assert schedule.wanted_on(time(0, 30), "07:00", "01:00")
    assert not schedule.wanted_on(time(3), "07:00", "01:00")
    assert schedule.wanted_on(time(3), "07:00", "07:00")


def test_password_hash():
    stored = hash_password("geheim123")
    assert verify_password("geheim123", stored)
    assert not verify_password("falsch", stored)
    assert not verify_password("x", "garbage")


def test_migration_is_idempotent(tmp_path):
    conn = db.open_db(tmp_path / "x.db")
    db.migrate(conn)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)


def test_connected_outputs(tmp_path):
    for name, status, modes in (("card0-HDMI-A-1", "disconnected", ""),
                                ("card1-HDMI-A-2", "connected", "1920x1080\n1280x720\n"),
                                ("card1-Composite-1", "connected", "720x576\n")):
        d = tmp_path / name
        d.mkdir()
        (d / "status").write_text(status + "\n")
        (d / "modes").write_text(modes)
    outputs = connected_outputs(tmp_path)
    assert [(o.card, o.connector, o.mode) for o in outputs] == [
        (1, "HDMI-A-2", "1920x1080"), (1, "Composite-1", "720x576")]


def test_rclone_remote_path():
    src = Source(id="nas", type="smb", host="nas", share="fotos", path="/urlaub/")
    assert rclone.remote_path(src) == "src-nas:fotos/urlaub"


def test_sync_command_limits_deletions(monkeypatch, tmp_path):
    monkeypatch.setattr(rclone, "binary", lambda: "rclone")
    src = Source(id="nc", type="webdav", url="https://x/remote.php/dav/files/u/", mode="mirror")
    cmd = rclone.sync_command(src, tmp_path / "r.conf", tmp_path / "lib", 100, None)
    assert cmd[1] == "sync" and cmd[cmd.index("--max-delete") + 1] == "50"
    src.mode = "copy"
    cmd = rclone.sync_command(src, tmp_path / "r.conf", tmp_path / "lib", 100, 5)
    assert cmd[1] == "copy" and "--max-delete" not in cmd and "--max-transfer" in cmd


def test_passwd_stdin_and_clear(paths, monkeypatch):
    import io

    from pishow import cli
    from pishow.credentials import CredentialStore

    monkeypatch.setattr("sys.stdin", io.StringIO("neues-passwort\n"))
    assert cli.main(["passwd", "--stdin"]) == 0
    store = CredentialStore(paths.credentials_file)
    assert verify_password("neues-passwort", store.load().admin_password)
    monkeypatch.setattr("sys.stdin", io.StringIO("kurz\n"))
    assert cli.main(["passwd", "--stdin"]) == 1
    assert cli.main(["passwd", "--clear"]) == 0
    assert store.load().admin_password == ""


def test_auto_updates_state(monkeypatch, tmp_path):
    import subprocess

    from pishow import system

    values = {"APT::Periodic::Update-Package-Lists": "1", "APT::Periodic::Unattended-Upgrade": "1"}

    def fake_run(args, timeout=10):
        return subprocess.CompletedProcess(args, 0, f"V='{values[args[3]]}'\n", "")

    helper = tmp_path / "helper"
    helper.write_text("")
    monkeypatch.setattr(system, "_run", fake_run)
    monkeypatch.setattr(system.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(system, "AUTO_UPDATES_HELPER", str(helper))
    monkeypatch.setattr(system, "UNATTENDED_STAMP", tmp_path / "missing")
    assert system.auto_updates() == {"available": True, "enabled": True, "last_run": None}
    values["APT::Periodic::Unattended-Upgrade"] = "0"
    assert system.auto_updates()["enabled"] is False


def test_set_auto_updates_uses_sudo_rule(monkeypatch):
    import subprocess

    from pishow import system

    calls = []
    monkeypatch.setattr(system, "_run", lambda args, timeout=10: calls.append(args)
                        or subprocess.CompletedProcess(args, 0, "", ""))
    assert system.set_auto_updates(True)
    assert calls == [["sudo", "-n", system.AUTO_UPDATES_HELPER, "on"]]
