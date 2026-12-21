# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
import json
from datetime import time
from importlib import resources

import pytest

from pishow import db, i18n, schedule
from pishow.config import Source
from pishow.credentials import hash_password, verify_password
from pishow.display.screen import connected_outputs
from pishow.sources import rclone


def test_dictionaries_have_the_same_keys():
    de = json.loads(resources.files("pishow").joinpath("locales/de.json").read_text())
    en = json.loads(resources.files("pishow").joinpath("locales/en.json").read_text())
    assert set(de) == set(en)
    # the help page: the same topics in the same order, the same links
    assert [h["id"] for h in de["help"]] == [h["id"] for h in en["help"]]
    assert [[href for _, href in h.get("links", [])] for h in de["help"]] == [
        [href for _, href in h.get("links", [])] for h in en["help"]]


def test_system_usage_labels_stay_short_and_keep_units_together():
    de = json.loads(resources.files("pishow").joinpath("locales/de.json").read_text())
    en = json.loads(resources.files("pishow").joinpath("locales/en.json").read_text())
    assert (de["memory"], de["cpu_temp"]) == ("RAM", "Temperatur")
    assert (en["memory"], en["cpu_temp"]) == ("RAM", "Temperature")
    # a line break never separates the number from its unit
    for dictionary in (de, en):
        assert dictionary["disk_used"] == "{used}\u00a0/\u00a0{total}\u00a0GB"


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


def test_week_with_a_line_per_day_and_several_windows():
    from datetime import datetime

    from pishow import schedule

    week = "mon-fri 07:00-12:00 14:00-23:00\nsat 08:00-24:00\nsun 00:00-02:00"
    assert schedule.parse_week(week)[6] == [(0, 120)]
    for bad in ("mon 07:00", "mon 12:00-07:00", "son 07:00-08:00", "fri-mon 07:00-08:00",
                "mon 07:00-24:30", "mon 24:00-24:00", "mon-tue-wed 07:00-08:00"):
        with pytest.raises(ValueError):
            schedule.parse_week(bad)
    assert schedule.parse_week("") == [[]] * 7  # off every day
    friday, saturday, monday = (datetime(2026, 12, 18, 12, 0), datetime(2026, 12, 19, 12, 0),
                               datetime(2026, 12, 21, 12, 0))
    assert not schedule.wanted_on_week(friday, week)  # gap 12-14
    assert schedule.wanted_on_week(saturday, week)
    assert schedule.wanted_on_week(monday.replace(hour=10), week)
    # Saturday until midnight and Sunday after it: on across midnight
    assert schedule.wanted_on_week(datetime(2026, 12, 19, 23, 59), week)
    assert schedule.wanted_on_week(datetime(2026, 12, 20, 0, 30), week)
    assert not schedule.wanted_on_week(datetime(2026, 12, 20, 2, 30), week)
    assert schedule.next_on_week(datetime(2026, 12, 20, 2, 30), week) == datetime(
        2026, 12, 21, 7, 0)
    assert schedule.next_on_week(friday, "") is None
    # the shortest text: equal neighbours share a line, overlaps merge
    assert schedule.normalize("tue 08:00-09:00\nmon 08:00-08:30 08:15-09:00\n"
                              "wed,fri 10:00-11:00") == (
        "mon-tue 08:00-09:00\nwed 10:00-11:00\nfri 10:00-11:00")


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
    monkeypatch.setattr(system, "run", fake_run)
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
    monkeypatch.setattr(system, "run", lambda args, timeout=10: calls.append(args)
                        or subprocess.CompletedProcess(args, 0, "", ""))
    assert system.set_auto_updates(True)
    assert calls == [["sudo", "-n", system.AUTO_UPDATES_HELPER, "on"]]


def _updater(tmp_path, monkeypatch, **system_cfg):
    from datetime import datetime

    from pishow import config, selfupdate, updatecheck

    cfg = config.Config(system=config.System(auto_update=True, **system_cfg))
    monkeypatch.setattr(updatecheck, "available",
                        lambda current: updatecheck.Release("9.9.9", "https://example.invalid"))
    monkeypatch.setattr(updatecheck, "env_enabled", lambda: True)
    monkeypatch.setattr(selfupdate.system, "time_synchronized", lambda: True)
    monkeypatch.setattr(selfupdate, "available", lambda: True)
    monkeypatch.setattr(selfupdate, "running", lambda: False)
    started = []
    monkeypatch.setattr(selfupdate, "start", lambda: started.append(1) or True)
    updater = selfupdate.AutoUpdater(tmp_path, lambda: cfg, "1.0.0")
    return updater, started, datetime


def test_auto_update_only_in_window_and_once_per_version(tmp_path, monkeypatch):
    updater, started, datetime = _updater(tmp_path, monkeypatch)
    notices = []
    updater.on_start = notices.append  # Telegram message before the update starts
    assert not updater.tick(datetime(2026, 12, 16, 12, 0))  # outside 03:00–05:00
    assert updater.tick(datetime(2026, 12, 16, 3, 30))
    assert started == [1] and notices == ["9.9.9"]
    assert updater.last_attempt()["version"] == "9.9.9"
    # failed and rolled back: the same version is not tried again by itself
    assert not updater.tick(datetime(2026, 12, 17, 3, 30))
    assert started == [1]


def test_update_by_hand_notices_before_start(tmp_path, monkeypatch):
    from pishow import selfupdate

    updater, started, _ = _updater(tmp_path, monkeypatch)
    events = []
    monkeypatch.setattr(selfupdate, "start", lambda: events.append("start") or True)
    updater.on_start = lambda version: events.append(f"notice:{version}")
    assert updater.install_now() == "started"
    assert events == ["notice:9.9.9", "start"]


def test_self_update_needs_room_on_the_card(tmp_path, monkeypatch):
    import shutil
    from collections import namedtuple

    from pishow import selfupdate

    updater, started, datetime = _updater(tmp_path, monkeypatch)
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(selfupdate.shutil, "disk_usage", lambda path: usage(10**10, 10**10, 0))
    assert updater.install_now() == "disk_full"
    assert not updater.tick(datetime(2026, 12, 16, 3, 30))
    assert started == [] and updater.last_attempt() is None
    # room enough, but the note cannot be written (full for the pishow user, read only)
    monkeypatch.setattr(selfupdate.shutil, "disk_usage", shutil.disk_usage)
    updater.attempts_file = tmp_path / "missing" / "self-update.json"
    assert updater.install_now() == "disk_full"
    assert not updater.tick(datetime(2026, 12, 16, 3, 30))
    assert started == []


def test_auto_update_window_past_midnight_and_switches(tmp_path, monkeypatch):
    from pishow import selfupdate, updatecheck

    updater, started, datetime = _updater(tmp_path, monkeypatch, update_from="23:00",
                                          update_until="01:00")
    assert updater.due(datetime(2026, 12, 16, 0, 30)) is not None
    assert updater.due(datetime(2026, 12, 16, 2, 0)) is None
    monkeypatch.setattr(selfupdate, "running", lambda: True)
    assert updater.due(datetime(2026, 12, 16, 0, 30)) is None
    monkeypatch.setattr(selfupdate, "running", lambda: False)
    monkeypatch.setattr(updatecheck, "env_enabled", lambda: False)  # no check, no update
    assert updater.due(datetime(2026, 12, 16, 0, 30)) is None


def test_auto_update_off_by_default(tmp_path, monkeypatch):
    from pishow import config, selfupdate

    updater, started, datetime = _updater(tmp_path, monkeypatch)
    updater.config = lambda: config.Config()
    assert updater.due(datetime(2026, 12, 16, 4, 0)) is None
    assert selfupdate.AutoUpdater(tmp_path, config.Config, "1.0.0").last_attempt() is None


def test_self_update_state_reads_the_log(tmp_path, monkeypatch):
    import subprocess

    from pishow import selfupdate

    log = tmp_path / "update.log"
    log.write_text("pishow-self-update: started\n==> Installing pishow\n"
                   "pishow-self-update: rolled back\n")
    helper = tmp_path / "helper"
    helper.write_text("")
    monkeypatch.setattr(selfupdate, "LOG", log)
    monkeypatch.setattr(selfupdate, "HELPER", str(helper))
    monkeypatch.setattr(selfupdate.shutil, "which", lambda name: f"/usr/bin/{name}")
    calls = []

    def fake_run(args, timeout=10):
        calls.append(args)
        return subprocess.CompletedProcess(args, 3, "inactive\n", "")

    monkeypatch.setattr(selfupdate, "run", fake_run)
    state = selfupdate.state()
    assert state["available"] and not state["running"]
    assert state["last_result"] == "rolled back" and len(state["log"]) == 3
    assert ["systemctl", "is-active", selfupdate.UNIT] in calls
    log.write_text("pishow-self-update: failed (1)\n")
    assert selfupdate.state()["last_result"] == "failed"
    calls.clear()
    monkeypatch.setattr(selfupdate, "run", lambda args, timeout=10: calls.append(args)
                        or subprocess.CompletedProcess(args, 0, "", ""))
    assert selfupdate.start()
    assert calls == [["sudo", "-n", "/usr/bin/systemctl", "start", "--no-block",
                      selfupdate.UNIT]]


def test_sleep_seconds():
    from datetime import datetime

    night = datetime(2026, 12, 16, 23, 30)
    # off 23:00–07:00: sleep until 07:00
    week = "mon-fri 07:00-23:00\nsat-sun 08:00-23:00"
    assert schedule.sleep_seconds_week(night, week) == 7.5 * 3600
    assert schedule.sleep_seconds_week(datetime(2026, 12, 16, 12, 0), week) is None
    # the update window wakes it earlier and keeps it awake while it lasts
    assert schedule.sleep_seconds_week(night, week, ("03:00", "05:00")) == 3.5 * 3600
    assert schedule.sleep_seconds_week(datetime(2026, 12, 17, 4, 0), week,
                                       ("03:00", "05:00")) is None
    # not worth it a few minutes before the on time; on all day: never off
    assert schedule.sleep_seconds_week(datetime(2026, 12, 17, 6, 57), week) is None
    assert schedule.sleep_seconds_week(night, "mon-sun 00:00-24:00") is None
    # Friday night to Saturday 08:00
    assert schedule.sleep_seconds_week(datetime(2026, 12, 18, 23, 30), week) == 8.5 * 3600


def test_suspend_available_and_helper_call(monkeypatch, tmp_path):
    import subprocess

    from pishow import system

    state, alarm, helper = tmp_path / "state", tmp_path / "wakealarm", tmp_path / "helper"
    state.write_text("freeze mem disk\n")
    monkeypatch.setattr(system, "POWER_STATE", state)
    monkeypatch.setattr(system, "WAKE_ALARM", alarm)
    monkeypatch.setattr(system, "SLEEP_HELPER", str(helper))
    assert not system.suspend_available()  # no RTC alarm, no helper
    alarm.write_text("")
    helper.write_text("")
    assert system.suspend_available()
    state.write_text("freeze\n")
    assert not system.suspend_available()
    calls = []
    monkeypatch.setattr(system, "run", lambda args, timeout=10: calls.append(args)
                        or subprocess.CompletedProcess(args, 0, "", ""))
    assert system.suspend_for(3600)
    assert calls == [["sudo", "-n", str(helper), "3600"]]


def test_texture_limit_and_fit_mode(tmp_path):
    from pishow.display import screen

    for card, driver in (("card0", "v3d"), ("card1", "vc4")):
        (tmp_path / "drivers" / driver).mkdir(parents=True)
        (tmp_path / card / "device").mkdir(parents=True)
        (tmp_path / card / "device" / "driver").symlink_to(tmp_path / "drivers" / driver)
    assert screen.drm_drivers(tmp_path) == {"v3d", "vc4"}
    assert screen.max_texture({"v3d", "vc4"}) == 4096
    assert screen.max_texture({"vc4"}) == 2048
    assert screen.max_texture({"i915"}) is None
    modes = [(2560, 1440), (1920, 1200), (1920, 1080), (1280, 720)]
    assert screen.fit_mode((2560, 1440), modes, 2048) == (1920, 1200)
    assert screen.fit_mode((1920, 1080), modes, 2048) == (1920, 1080)
    assert screen.fit_mode((3840, 2160), modes, 4096) == (3840, 2160)
    assert screen.fit_mode((2560, 1440), modes, None) == (2560, 1440)
    assert screen.fit_mode((2560, 1440), [(2560, 1440)], 2048) == (2560, 1440)


def test_gl_problems_names_missing_dri_driver(monkeypatch):
    from pishow.display import screen

    monkeypatch.setattr(screen.ctypes.util, "find_library", lambda name: None)
    monkeypatch.setattr(screen.glob, "glob", lambda pattern: [])
    problems = screen.gl_problems({"vc4"})
    assert "libGL" in problems and "vc4_dri.so" in problems


def test_dates_in_european_order():
    from datetime import datetime

    from pishow import i18n

    taken = datetime(2026, 12, 6, 15, 4)
    assert i18n.format_date("en", taken) == "6 December 2026"
    assert i18n.format_date("en", taken, "short") == "06/12/2026"
    assert i18n.format_time("en", taken) == "15:04"
    assert i18n.format_date("de", taken, "short") == "06.12.2026"


def test_bytes_written_to_the_card(tmp_path):
    import os

    from pishow import system

    dev = os.stat(tmp_path).st_dev
    stat = tmp_path / "sys" / "dev" / "block" / f"{os.major(dev)}:{os.minor(dev)}" / "stat"
    stat.parent.mkdir(parents=True)
    stat.write_text("  100 0 2000 50  300 0 4096 70 0 100 120\n")
    assert system.disk_writes(tmp_path, str(tmp_path / "sys")) == 4096 * 512
    assert system.disk_writes(tmp_path, str(tmp_path / "nothing")) is None


def test_stable_ipv6_addresses_only():
    from pishow import system

    text = (
        "2: eth0    inet6 2001:db8::10/64 scope global dynamic mngtmpaddr noprefixroute \\"
        "       valid_lft 86000sec preferred_lft 14000sec\n"
        "2: eth0    inet6 2001:db8::abcd:1234/64 scope global temporary dynamic \\"
        "       valid_lft 86000sec preferred_lft 14000sec\n"
        "3: wlan0    inet6 fd00::5/64 scope global noprefixroute \\       valid_lft forever\n"
        "3: wlan0    inet6 2001:db8::99/64 scope global deprecated dynamic \\ valid_lft 1sec\n")
    assert system.parse_ip6(text) == ["2001:db8::10", "fd00::5"]


def test_listen_takes_ipv4_and_ipv6():
    import socket

    from pishow.server.app import listen

    sock = listen("::", 0)
    try:
        port = sock.getsockname()[1]
        if sock.family == socket.AF_INET6:
            with socket.create_connection(("::1", port), timeout=2):
                pass
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            pass
    finally:
        sock.close()
    sock = listen("127.0.0.1", 0)
    assert sock.family == socket.AF_INET
    sock.close()


def test_auto_updater_wakes_up_at_once(tmp_path, monkeypatch):
    import time as time_mod

    from pishow import selfupdate

    updater, started, datetime = _updater(tmp_path, monkeypatch)
    ticks = []
    monkeypatch.setattr(updater, "tick", lambda now=None: ticks.append(1))
    thread = updater.start()
    updater.wake()
    for _ in range(50):
        if ticks:
            break
        time_mod.sleep(0.02)
    updater.stop()
    thread.join(2)
    assert ticks and not thread.is_alive() and selfupdate.TICK_S > 60


def test_update_state_without_an_answer_from_systemd(tmp_path, monkeypatch):
    """A busy Pi: systemctl times out during the update. The page must not see "done"
    (it would reload while the installer stops the server), nor may a second update
    start."""
    from pishow import selfupdate

    log = tmp_path / "update.log"
    monkeypatch.setattr(selfupdate, "LOG", log)
    monkeypatch.setattr(selfupdate, "available", lambda: True)
    monkeypatch.setattr(selfupdate, "run", lambda *a, **k: None)  # timeout
    assert selfupdate.running() is None
    log.write_text("pishow-self-update: started 2026-12-17 20:00:00 CET\nBuilding\n")
    assert selfupdate.state()["running"] is True
    log.write_text(log.read_text() + "pishow-self-update: ok\n")
    state = selfupdate.state()
    assert state["running"] is False and state["last_result"] == "ok"
    log.write_text(log.read_text() + "pishow-self-update: started 2026-12-18 03:00:00 CET\n")
    assert selfupdate.state()["running"] is True


def test_no_second_update_while_systemd_does_not_answer(tmp_path, monkeypatch):
    from pishow import selfupdate

    updater, started, datetime = _updater(tmp_path, monkeypatch)
    monkeypatch.setattr(selfupdate, "running", lambda: False)
    assert updater.due(datetime(2026, 12, 16, 3, 0)) is not None
    monkeypatch.setattr(selfupdate, "running", lambda: None)
    assert updater.due(datetime(2026, 12, 16, 3, 0)) is None
    monkeypatch.setattr(selfupdate, "available", lambda: True)
    assert updater.install_now() == "running"


def test_ip4_of_the_home_network_comes_before_tunnels():
    from pishow import system

    text = """3: wg0    inet 10.8.0.2/24 scope global wg0\\       valid_lft forever
2: wlan0    inet 192.168.1.20/24 scope global dynamic wlan0\\       valid_lft 8sec
4: tailscale0    inet 100.101.1.2/32 scope global tailscale0\\       valid_lft forever
5: eth0    inet 192.168.1.21/24 brd 192.168.1.255 scope global eth0\\       valid_lft forever
"""
    assert system.parse_ip4(text) == ["192.168.1.20", "192.168.1.21", "10.8.0.2", "100.101.1.2"]


def test_usb_keeper_mounts_the_cache_drive_again(tmp_path, monkeypatch):
    from pishow import usb

    label = tmp_path / "pishow-cache"
    monkeypatch.setattr(usb, "LABEL_DEVICE", label)
    monkeypatch.setattr(usb, "available", lambda: True)
    monkeypatch.setattr(usb, "mounted", lambda: False)
    tries = []
    monkeypatch.setattr(usb, "mount", lambda: tries.append(1) or "mount_failed")
    keeper = usb.Keeper(tmp_path, lambda: str(usb.MOUNT_POINT))
    assert keeper.check(now=0) is None and not tries  # no drive plugged in
    label.touch()
    assert keeper.check(now=0) == "mount_failed" and tries == [1]
    assert keeper.check(now=60) is None  # waits after a failure
    monkeypatch.setattr(usb, "mount", lambda: tries.append(2))
    assert keeper.check(now=usb.RETRY_S + 1) == "ok"
    usb.ejected_flag(tmp_path).touch()  # ejected by hand: left alone until pulled out
    assert keeper.check(now=10**6) is None
    label.unlink()
    keeper.check(now=10**6)
    assert not usb.ejected_flag(tmp_path).exists()


def test_auto_update_that_did_not_start_is_tried_on_another_day(tmp_path, monkeypatch):
    from datetime import date

    from pishow import selfupdate

    updater, started, datetime = _updater(tmp_path, monkeypatch)
    monkeypatch.setattr(selfupdate, "start", lambda: started.append(1) and False)
    today = date.today()
    assert not updater.tick(datetime(today.year, today.month, today.day, 3, 30))
    assert started == [1] and updater.last_attempt()["start_failed"]
    # not again on the same day (no message every 5 minutes) ...
    assert not updater.tick(datetime(today.year, today.month, today.day, 3, 35))
    assert started == [1]
    # ... but in the window of another day
    other = date.fromordinal(today.toordinal() + 1)
    monkeypatch.setattr(selfupdate, "start", lambda: started.append(2) or True)
    assert updater.tick(datetime(other.year, other.month, other.day, 3, 30))
    assert started == [1, 2] and "start_failed" not in updater.last_attempt()


def test_cec_switches_the_tv_with_its_physical_address(monkeypatch):
    import subprocess

    from pishow import system

    calls = []

    def fake_run(args, timeout=10):
        calls.append(args[3:])
        out = "Physical Address : 3.0.0.0\n" if len(args) == 3 else ""
        return subprocess.CompletedProcess(args, 0, out, "")

    monkeypatch.setattr(system, "cec_available", lambda: True)
    monkeypatch.setattr(system, "run", fake_run)
    assert system.cec(True)
    assert ["--to", "0", "--image-view-on"] in calls
    assert ["--to", "0", "--active-source", "phys-addr=3.0.0.0"] in calls
    calls.clear()
    assert system.cec(False) and ["--to", "0", "--standby"] in calls
    monkeypatch.setattr(system, "run", lambda args, timeout=10: None)  # cec-ctl hangs
    assert not system.cec(False)
    assert system._phys_addr(["cec-ctl"]) == "1.0.0.0"  # the default address
    monkeypatch.setattr(system, "cec_available", lambda: False)
    assert not system.cec(True)


def test_fb_blank_writes_the_dpms_value(monkeypatch, tmp_path):
    from pishow import system

    target = tmp_path / "blank"
    real = system.Path
    monkeypatch.setattr(system, "Path", lambda p: target if p.endswith("/blank") else real(p))
    assert system.fb_blank(True) and target.read_text() == "4"
    assert system.fb_blank(False) and target.read_text() == "0"
    monkeypatch.setattr(system, "Path", lambda p: tmp_path / "missing" / "blank")
    assert not system.fb_blank(True)
