# SPDX-License-Identifier: GPL-3.0-only
"""Run with: python3 -m pytest -q (no display or network needed)"""
from math import hypot
from subprocess import CompletedProcess

import round_wifi as rw


def fake(monkeypatch, outputs):
    """Replace nmcli: the first key of `outputs` found in the command line gives its result."""
    calls = []

    def nmcli(*args):
        line = " ".join(args)
        calls.append(line)
        out = next((v for k, v in outputs.items() if k in line), "")
        return CompletedProcess(args, *((1, "", out[1]) if isinstance(out, tuple) else (0, out, "")))
    monkeypatch.setattr(rw, "nmcli", nmcli)
    return calls


def test_fields():
    assert rw.fields(r"Heim\:Netz:82:WPA2") == ["Heim:Netz", "82", "WPA2"]
    assert rw.fields(r"back\\:40:") == ["back\\", "40", ""]
    assert rw.fields(":82:WPA2") == ["", "82", "WPA2"]


def test_networks(monkeypatch):
    fake(monkeypatch, {"wifi list": "A:30:WPA2\n:99:WPA2\nB:50:\nA:70:WPA2\nFirma:90:WPA2 802.1X\n"
                                    "Zeilen\numbruch:80:WPA2\n"})
    assert list(rw.networks().items())[:3] == [("umbruch", (80, "WPA2")), ("A", (70, "WPA2")), ("B", (50, ""))]


def test_online(monkeypatch):
    for out, want in (("wifi:connected\nloopback:connected (externally)\n", True),
                      ("wifi:disconnected\nethernet:unavailable\nloopback:connected (externally)\n", False),
                      ("wifi:connecting (getting IP configuration)\n", False),
                      ("ethernet:connected\nwifi:disconnected\n", True), ("", False)):
        fake(monkeypatch, {"device": out})
        assert rw.online() is want, out


STORED = {"UUID,TYPE": "u1:802-11-wireless\nu2:802-3-ethernet\n", "wireless.ssid": "Heim\n"}


def test_stored_password_is_kept_when_it_fails(monkeypatch):
    calls = fake(monkeypatch, {**STORED, "connection up": ("", "Error: timeout")})
    assert rw.connect("Heim") == "Fehler: timeout"
    assert not any("delete" in c for c in calls)


def test_wrong_password_leaves_no_profile(monkeypatch):
    calls = fake(monkeypatch, {**STORED, "wifi connect": (
        "", "Error: Connection activation failed: Secrets were required, but not provided.")})
    assert rw.connect("Heim", "falsch123") == "Das Passwort stimmt nicht"
    do = [c for c in calls if "delete" in c or "wifi connect" in c]
    assert do == ["connection delete uuid u1", "--wait 45 device wifi connect Heim password falsch123",
                  "connection delete uuid u1"]


def test_new_network(monkeypatch):
    calls = fake(monkeypatch, STORED)
    assert rw.connect("Gast", "geheim 123", hidden=True) is None
    assert calls[-1] == "--wait 45 device wifi connect Gast password geheim 123 hidden yes"
    assert not any("delete" in c for c in calls)


def test_keyboard_types_every_ascii_character():
    chars = {k[0] for sym, shift in ((0, 0), (0, 1), (1, 0)) for k in rw.keyboard(sym, shift)}
    assert chars >= {chr(c) for c in range(32, 127)}


def test_keyboard_fits_the_circle():
    for symbols in (False, True):
        keys = rw.keyboard(symbols, 0)
        for label, x0, y0, x1, y1 in keys:
            assert all(hypot(x - 360, y - 360) <= rw.SAFE for x in (x0, x1) for y in (y0, y1)), label
        for i, (a, x0, y0, x1, y1) in enumerate(keys):  # and no two keys overlap
            assert not any(x0 < u1 and u0 < x1 and y0 < v1 and v0 < y1 for _, u0, v0, u1, v1 in keys[:i]), a
