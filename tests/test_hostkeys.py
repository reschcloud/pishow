# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Host keys of SFTP servers (ADR 0084), with a stand-in for ssh-keyscan and rclone."""

import subprocess

import pytest

from pishow import cache, config
from pishow.sources import hostkeys, rclone

SRC = config.Source(id="nas", name="NAS", type="sftp", host="nas.example", port=2222)
SCAN = ("# nas.example:2222 SSH-2.0-OpenSSH\n"
        "[nas.example]:2222 ssh-ed25519 QUJD\n[nas.example]:2222 ssh-rsa REVG\n")


@pytest.fixture
def scans(monkeypatch):
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, SCAN, "")

    monkeypatch.setattr(hostkeys.subprocess, "run", run)
    return calls


def test_the_first_connection_stores_the_keys_and_later_ones_keep_them(tmp_path, scans):
    conf = tmp_path / "rclone.conf"
    hostkeys.ensure(SRC, conf)
    stored = hostkeys.known_hosts(SRC, conf)
    assert stored.read_text() == ("[nas.example]:2222 ssh-ed25519 QUJD\n"
                                  "[nas.example]:2222 ssh-rsa REVG\n")
    hostkeys.ensure(SRC, conf)
    assert len(scans) == 1  # never read again by itself
    assert [k for k, _ in hostkeys.fingerprints(SRC, conf)] == ["ssh-ed25519", "ssh-rsa"]
    # sha256("ABC"), base64 without padding, as ssh-keygen -l prints it
    assert hostkeys.fingerprints(SRC, conf)[0][1] == (
        "SHA256:tdQEXD9Gb6kf4sxqvnkjKhpXzfEE96JucW4KHieJ33g")
    section = rclone.remote_section(SRC, None, conf)
    assert section["known_hosts_file"] == str(stored)
    hostkeys.forget(SRC, conf)
    assert not stored.exists() and hostkeys.fingerprints(SRC, conf) == []


def test_port_22_uses_the_plain_name_and_other_types_need_no_key(tmp_path, scans):
    conf = tmp_path / "rclone.conf"
    src = config.Source(id="a", name="A", type="sftp", host="nas.example")
    hostkeys.ensure(src, conf)
    assert hostkeys.known_hosts(src, conf).read_text().startswith("nas.example ssh-ed25519 ")
    hostkeys.ensure(config.Source(id="b", name="B", type="smb", host="nas"), conf)
    assert len(scans) == 1


def test_no_connection_without_a_host_key(paths, monkeypatch):
    monkeypatch.setattr(hostkeys, "_scan", lambda host, port: [])
    assert rclone.run_test(SRC, paths.rclone_config) == (False, "host_key_unreadable")
    with pytest.raises(cache.FetchError, match="host_key_unreadable"):
        list(cache.stream_original(paths, SRC, "a.jpg"))
    assert not hostkeys.known_hosts(SRC, paths.rclone_config).exists()


@pytest.mark.parametrize("host", ["-f/etc/passwd", "a,b", "a b", ""])
def test_odd_host_names_are_not_given_to_ssh_keyscan(tmp_path, scans, host):
    src = config.Source(id="x", name="X", type="sftp", host=host)
    with pytest.raises(hostkeys.HostKeyError):
        hostkeys.ensure(src, tmp_path / "rclone.conf")
    assert scans == []


def test_a_changed_key_is_named_in_the_error():
    assert hostkeys.explain("NewFs: couldn't connect SSH: ssh: handshake failed: "
                            "knownhosts: key mismatch") == "host_key_changed"
    assert hostkeys.explain("directory not found") == "directory not found"
