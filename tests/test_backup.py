# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
import base64
import json

import pytest

from pishow import backup, config
from pishow.credentials import Credentials, hash_password


def sample_config():
    cfg = config.Config()
    cfg.system.name = "Wohnzimmer"
    cfg.slideshow.interval_s = 45
    cfg.sources = [
        config.Source(id="local", name="Fotos", path="/srv/fotos"),
        config.Source(id="nas", name="NAS", type="smb", host="nas", share="fotos",
                      path="urlaub"),
    ]
    return cfg


def sample_creds():
    return Credentials(
        admin_password=hash_password("secret123"), api_token="token-123",
        session_key="session-key-must-not-leave", telegram_token="123456:" + "A" * 35,
        source_passwords={"nas": "nas-password"}, query_secrets={"weather": "owm-key-1"})


def test_plain_backup_roundtrip_without_secrets():
    cfg = sample_config()
    data = backup.export(cfg)
    obj = json.loads(data)
    assert obj["format"] == "pishow-settings" and obj["encrypted"] is False
    assert "secrets" not in obj and b"password" not in data.lower()
    got, secrets = backup.load(data)
    assert got == cfg and secrets is None


def test_encrypted_backup_roundtrip_with_secrets():
    cfg, creds = sample_config(), sample_creds()
    data = backup.export(cfg, creds, "backup-pass")
    raw = data.decode()
    assert "secret123" not in raw and "token-123" not in raw and "nas-password" not in raw
    assert "owm-key-1" not in raw
    assert "session-key-must-not-leave" not in raw
    obj = json.loads(data)
    assert obj["encrypted"] is True and obj["kdf"] == "scrypt"
    got, secrets = backup.load(data, "backup-pass")
    assert got == cfg
    assert secrets == {
        "admin_password": creds.admin_password, "api_token": creds.api_token,
        "telegram_token": creds.telegram_token,
        "source_passwords": creds.source_passwords, "query_secrets": creds.query_secrets}


def test_encrypted_backup_needs_the_password_and_detects_changes():
    cfg, creds = sample_config(), sample_creds()
    data = backup.export(cfg, creds, "backup-pass")
    with pytest.raises(backup.BackupError) as err:
        backup.load(data)
    assert err.value.code == "password_required"
    with pytest.raises(backup.BackupError) as err:
        backup.load(data, "wrong-pass")
    assert err.value.code == "wrong_password"
    obj = json.loads(data)
    # flip one bit: replacing a character could leave it as it was (1 time in 64)
    raw = bytearray(base64.b64decode(obj["ciphertext"]))
    raw[0] ^= 0x01
    obj["ciphertext"] = base64.b64encode(bytes(raw)).decode()
    with pytest.raises(backup.BackupError) as err:
        backup.load(json.dumps(obj).encode(), "backup-pass")
    assert err.value.code == "wrong_password"
    # damaged parameters are refused before scrypt allocates memory
    obj = json.loads(data)
    obj["n"] = 2**24
    with pytest.raises(backup.BackupError) as err:
        backup.load(json.dumps(obj).encode(), "backup-pass")
    assert err.value.code == "invalid_file"


def test_plain_export_never_takes_secrets_and_rejects_raw_secrets():
    cfg = sample_config()
    data = backup.export(cfg, sample_creds(), None)
    assert b"secrets" not in data
    obj = json.loads(backup.export(cfg))
    obj["secrets"] = {"api_token": "x"}
    with pytest.raises(backup.BackupError) as err:
        backup.load(json.dumps(obj).encode())
    assert err.value.code == "invalid_file"
    with pytest.raises(ValueError):
        backup.export(cfg, None, "backup-pass")


def test_bad_files_and_versions():
    for data, code in ((b"not json", "invalid_file"),
                       (b"{}", "invalid_file"),
                       (json.dumps({"format": "other", "version": 1}).encode(), "invalid_file"),
                       (json.dumps({"format": "pishow-settings", "version": 2}).encode(),
                        "unsupported_version")):
        with pytest.raises(backup.BackupError) as err:
            backup.load(data)
        assert err.value.code == code
    bad = json.dumps({"format": "pishow-settings", "version": 1, "encrypted": False,
                      "config": {"slideshow": {"interval_s": 1}}}).encode()
    with pytest.raises(backup.BackupError) as err:
        backup.load(bad)
    assert err.value.code == "invalid_config"
    with pytest.raises(backup.BackupError) as err:
        backup.load(b"x" * (backup.MAX_BYTES + 1))
    assert err.value.code == "too_large"
