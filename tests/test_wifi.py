# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
from pishow import wifi


def test_split_terse_unescapes():
    assert wifi.split_terse(r"Heim\:Netz:72:WPA2") == ["Heim:Netz", "72", "WPA2"]
    assert wifi.split_terse(r"a\\b::") == ["a\\b", "", ""]


def test_parse_networks_strongest_first_once():
    text = "\n".join([
        "Nachbar:40:WPA2",
        "Heim:55:WPA2",
        "Heim:80:WPA2",
        ":90:WPA2",            # hidden network
        "pishow-ab12:99:WPA2",  # our own setup network
        "Cafe:30:",
        "Kaputt:x:--",
    ])
    nets = wifi.parse_networks(text)
    assert [n.ssid for n in nets] == ["Heim", "Nachbar", "Cafe", "Kaputt"]
    assert nets[0].signal == 80 and nets[0].secured
    assert not nets[2].secured and not nets[3].secured


def test_qr_text_escapes():
    assert wifi.qr_text("pishow-ab12", "abc") == "WIFI:T:WPA;S:pishow-ab12;P:abc;;"
    assert wifi.qr_text('a;b,c:"d\\', "") == r'WIFI:T:nopass;S:a\;b\,c\:\"d\\;P:;;'


def test_connect_rejects_newlines(monkeypatch):
    calls = []
    monkeypatch.setattr(wifi, "_helper", lambda *a, **k: calls.append((a, k)) or (True, ""))
    assert wifi.connect("a\nb", "secret123", False) == (False, "invalid input")
    assert wifi.connect("Heim", "secret123", True) == (True, "")
    assert calls == [(("connect",), {"stdin": "Heim\nsecret123\n1\n"})]


def test_python_and_the_helper_agree_on_names_and_limits():
    import re
    from pathlib import Path

    script = (Path(wifi.__file__).parent / "sbin" / "pishow-wifi").read_text()
    values = dict(re.findall(r"^([A-Z_]+)=(\S+)", script, re.M))
    assert values["AP"] == wifi.AP_NAME
    assert int(values["MAX_NETWORKS"]) == wifi.MAX_NETWORKS
    assert values["PUBLIC"] == "$STATE/public"
    assert values["STATE"] + "/public" == str(wifi.PUBLIC)
    assert wifi.AP_NAME.startswith("pishow-")  # parse_networks hides it by this prefix


def test_state_reads_nmcli_and_the_published_files(monkeypatch, tmp_path):
    (tmp_path / "ap").write_text('{"active": false, "ssid": "pishow-ab12"}')
    (tmp_path / "result").write_text("ok\nHeim\n2026-12-21T10:00:00Z\n")
    (tmp_path / "fallback").write_text("off\n")
    monkeypatch.setattr(wifi, "PUBLIC", tmp_path)
    monkeypatch.setattr(wifi.shutil, "which", lambda name: "/usr/bin/nmcli")
    monkeypatch.setattr(wifi, "HELPER", __file__)  # exists
    answers = {
        ("-f", "DEVICE,TYPE", "device"): "wlan0:wifi\neth0:ethernet\n",
        ("-f", "ACTIVE,SSID", "device", "wifi"): "yes:Heim\nno:Nachbar\n",
        ("-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list"): "Heim:70:WPA2\n",
        ("-f", "NAME,TYPE,AUTOCONNECT-PRIORITY", "connection", "show"):
            "Arbeit:802-11-wireless:10\nHeim:802-11-wireless:20\n"
            "pishow-setup:802-11-wireless:0\nWired:802-3-ethernet:0\n",
    }
    monkeypatch.setattr(wifi, "_nmcli", lambda *a: answers.get(a, ""))
    st = wifi.state()
    assert st.available and st.device and not st.fallback
    assert st.connected_ssid == "Heim" and [n.ssid for n in st.networks] == ["Heim"]
    assert st.saved == ["Heim", "Arbeit"]  # highest priority first, without the setup net
    assert st.ssids == {"Heim": "Heim", "Arbeit": "Arbeit"}
    assert st.result == ("ok", "Heim", "2026-12-21T10:00:00Z")


def test_order_forget_and_move_up(monkeypatch):
    calls = []
    monkeypatch.setattr(wifi, "_helper", lambda *a, **k: calls.append((a, k)) or (True, ""))
    assert wifi.move_up(["a", "b", "c"], "c") == ["a", "c", "b"]
    assert wifi.move_up(["a", "b"], "a") == ["a", "b"] == wifi.move_up(["a", "b"], "x")
    assert wifi.order(["a", "b"]) == (True, "")
    assert wifi.order(["a"] * (wifi.MAX_NETWORKS + 1))[0] is False
    assert wifi.forget("a\nb")[0] is False and wifi.forget("a") == (True, "")
    assert wifi.set_fallback(False) == (True, "")
    assert calls == [(("order",), {"stdin": "a\nb\n"}), (("forget",), {"stdin": "a\n"}),
                     (("fallback", "off"), {})]


def test_helper_reports_its_error(monkeypatch):
    import subprocess

    def fake(args, **kw):
        return subprocess.CompletedProcess(args, 4, "", "pishow-wifi: already 3 saved\n")

    monkeypatch.setattr(wifi.subprocess, "run", fake)
    assert wifi.scan() == (False, "already 3 saved")
