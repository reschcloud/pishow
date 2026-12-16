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
