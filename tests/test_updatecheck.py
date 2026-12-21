# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
import io
import json

import pytest

from pishow import updatecheck


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(updatecheck, "_latest", None)
    monkeypatch.setattr(updatecheck, "_checked_at", 0.0)


def github(monkeypatch, payload=None, error=None):
    asked = []

    def urlopen(request, timeout):
        asked.append(request)
        if error is not None:
            raise error
        return io.BytesIO(json.dumps(payload).encode())

    monkeypatch.setattr(updatecheck.urllib.request, "urlopen", urlopen)
    return asked


def test_parse_versions():
    assert updatecheck.parse("v1.2.3") == (1, 2, 3) == updatecheck.parse(" 1.2.3 ")
    assert updatecheck.parse("1.2") is None and updatecheck.parse("1.2.3-dev") is None


def test_a_newer_release_is_found_and_kept_when_offline(monkeypatch):
    asked = github(monkeypatch, {"tag_name": "v0.30.0", "html_url": "https://x.invalid/r"})
    release = updatecheck.check_now("0.23.0")
    assert release == updatecheck.Release("0.30.0", "https://x.invalid/r")
    assert asked[0].full_url.endswith(f"/repos/{updatecheck.REPOSITORY}/releases/latest")
    assert asked[0].get_header("User-agent") == "pishow/0.23.0"  # nothing else about us
    assert updatecheck.REPOSITORY in release.command
    github(monkeypatch, error=OSError("offline"))
    assert updatecheck.check_now("0.23.0") == release  # silent, keeps the last answer
    assert updatecheck.available("0.30.0") is None  # not newer than itself


def test_no_check_for_other_versions_and_odd_answers(monkeypatch):
    asked = github(monkeypatch, {"tag_name": "nightly"})
    assert updatecheck.check_now("0.23.0-dev") is None and not asked
    assert updatecheck.check_now("0.23.0") is None  # a tag that is not a version
    github(monkeypatch, ["not", "an", "object"])
    assert updatecheck.check_now("0.23.0") is None


def test_switch_in_the_environment(monkeypatch):
    monkeypatch.setenv(updatecheck.ENV_SWITCH, "off")
    assert not updatecheck.env_enabled()
    monkeypatch.setenv(updatecheck.ENV_SWITCH, "true")
    assert updatecheck.env_enabled()
