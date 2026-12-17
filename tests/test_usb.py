# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
import json
import subprocess

from pishow import usb

LSBLK = {"blockdevices": [
    {"name": "mmcblk0", "type": "disk", "tran": None, "size": 31914983424, "children": [
        {"name": "mmcblk0p2", "type": "part", "mountpoint": "/", "label": "rootfs"}]},
    {"name": "sda", "type": "disk", "tran": "usb", "size": "32015679488", "vendor": "SanDisk ",
     "model": "Ultra_Fit", "children": [
         {"name": "sda1", "type": "part", "label": "pishow-cache",
          "mountpoint": "/media/pishow-cache"}]},
    {"name": "sdb", "type": "disk", "tran": "usb", "size": 64023257088, "vendor": "",
     "model": "0x1234", "children": [
         {"name": "sdb1", "type": "part", "label": "FOTOS", "mountpoint": "/mnt/fotos"}]},
    {"name": "sdc", "type": "disk", "tran": "usb", "size": 0, "model": "Card Reader"},
    {"name": "sdd", "type": "disk", "tran": "usb", "size": 500107862016,
     "vendor": "Samsung", "model": "Portable SSD T7"},
]}


def test_lists_usb_drives_with_names_people_understand():
    drives = usb.parse_lsblk(json.dumps(LSBLK), system_disks={"sdd"})
    assert [d.name for d in drives] == ["sda", "sdb"]  # no SD card, no empty reader, no system
    stick, other = drives
    assert (stick.title, stick.size_gb, stick.is_cache, stick.mounted) == (
        "SanDisk Ultra Fit", 32, True, True)
    assert stick.used_at == []
    assert (other.title, other.size_gb, other.is_cache, other.used_at) == (
        "", 64, False, ["/mnt/fotos"])
    assert usb.parse_lsblk("not json", set()) == []


def test_helper_errors_have_names(monkeypatch):
    calls = []

    def run(args, **kw):
        calls.append(args)
        return subprocess.CompletedProcess(args, 4, "", "sda holds the system")

    monkeypatch.setattr(usb.subprocess, "run", run)
    assert usb.format_drive("sda") == "system"
    assert calls == [["sudo", "-n", usb.HELPER, "format", "sda"]]
    assert usb.format_drive("mmcblk0") == "invalid" and len(calls) == 1
    assert usb.format_drive("sda; reboot") == "invalid"


def test_mount_reports_its_own_error(monkeypatch):
    class Result:
        returncode, stderr = 8, "mount failed"

    monkeypatch.setattr(usb.subprocess, "run", lambda *a, **k: Result())
    assert usb.mount() == "mount_failed"
