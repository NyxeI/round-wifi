#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Wi-Fi setup for a round 720×720 touch screen.

Waits in the background and covers the screen while the computer is offline: pick a network, type
the password, done. Talks to NetworkManager through nmcli. Started from ~/.xinitrc (install.sh).
"""
import os
import re
import subprocess
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor

GRACE_S = 30      # offline this long before the screen appears (booting, short dropouts)
SNOOZE_S = 600    # × hides it for this long
CHECK_MS = 5000

SIZE, SAFE = 720, 350  # the round display, and the radius everything tappable stays within
INK, RULE, RAISE, MID, TEXT, ALERT = "#0b0c0d", "#3a3d40", "#26292c", "#9aa1a8", "#ffffff", "#ff4a4a"

# ---------------------------------------------------------------- NetworkManager


def nmcli(*args):
    try:
        return subprocess.run(
            ["nmcli", *args], capture_output=True, text=True, errors="replace", timeout=60,
            stdin=subprocess.DEVNULL,
            env={**os.environ, "LC_ALL": "C.UTF-8"})  # English states and errors to compare with
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 1, "", "timeout")


def fields(line):
    """Split a line of `nmcli -t`; it escapes ":" and "\\" inside values with a backslash."""
    return [re.sub(r"\\(.)", r"\1", f) for f in re.findall(r"(?:^|:)((?:\\.|[^:\\])*)", line)]


def online():
    rows = map(fields, nmcli("-t", "-f", "TYPE,STATE", "device").stdout.splitlines())
    return any(r[0] in ("wifi", "ethernet") and r[1].startswith("connected") for r in rows)


def networks():
    """Visible networks as {name: (signal, security)}, strongest first."""
    best = {}
    out = nmcli("-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan", "auto").stdout
    for row in map(fields, out.splitlines()):
        if len(row) != 3 or not row[0] or not row[1].isdigit():  # hidden, or a line break in the name
            continue
        ssid, signal, sec = row[0], int(row[1]), row[2]
        if "802.1X" in sec:  # company networks need more than a password
            continue
        if ssid not in best or signal > best[ssid][0]:
            best[ssid] = (signal, sec)
    return dict(sorted(best.items(), key=lambda n: -n[1][0]))


def saved():
    """Stored profiles as {network name: [uuid]}; a profile can be named differently."""
    found = {}
    for row in map(fields, nmcli("-t", "-f", "UUID,TYPE", "connection", "show").stdout.splitlines()):
        if row[1:] == ["802-11-wireless"]:
            ssid = nmcli("-e", "no", "-g", "802-11-wireless.ssid", "connection", "show", row[0]).stdout
            found.setdefault(ssid.rstrip("\n"), []).append(row[0])
    return found


def forget(ssid):
    for uuid in saved().get(ssid, []):
        nmcli("connection", "delete", "uuid", uuid)


def connect(ssid, password="", hidden=False):
    """Connect with the password, or with the stored one if it is empty. Returns None or the
    reason it failed."""
    known = saved().get(ssid)
    if known and not password:
        r = nmcli("--wait", "45", "connection", "up", "uuid", known[0])
    else:
        # An old profile makes nmcli fail with "key-mgmt: property is missing" on some versions.
        forget(ssid)
        # The password is visible in the process list meanwhile: `nmcli --ask` doesn't read it from
        # a pipe here (tested with 1.52), and nobody else is logged in on a kiosk.
        r = nmcli("--wait", "45", "device", "wifi", "connect", ssid,
                  *(("password", password) if password else ()), *(("hidden", "yes") if hidden else ()))
        if r.returncode:
            forget(ssid)  # nmcli keeps the profile with the wrong password
    return None if r.returncode == 0 else reason(r.stderr)


def reason(err):
    if "Secrets were required" in err or "psk: property is invalid" in err:
        return "Das Passwort stimmt nicht"
    if "No network with SSID" in err or "could not be found" in err:
        return "Netzwerk nicht gefunden"
    if "ot authorized" in err or "nsufficient privileges" in err:
        return "Keine Berechtigung für das Netzwerk"
    lines = err.strip().splitlines()
    return cut("Fehler: " + lines[-1].replace("Error: ", ""), 46) if lines else "Verbindung fehlgeschlagen"


# ---------------------------------------------------------------- keyboard

LETTERS = ["1234567890", "qwertzuiop", "asdfghjkl", "⇧yxcvbnm⌫"]
SYMBOLS = ["!?.,:;-_", "@#$%&*+=", "()[]{}<>", "/\\|~^`'\"⌫"]
PITCH, KEY_W, KEY_H = 61, 56, 64


def keyboard(symbols, shift):
    """Keys as (label, x0, y0, x1, y1), each row centred; a one-letter label types itself."""
    keys = []
    for i, row in enumerate(SYMBOLS if symbols else LETTERS):
        units = [1.5 if k in "⇧⌫" else 1 for k in row]
        x, y = (SIZE - sum(units) * PITCH) / 2, 206 + i * 70
        for k, u in zip(row, units):
            keys.append((k.upper() if shift else k, x, y, x + u * PITCH - PITCH + KEY_W, y + KEY_H))
            x += u * PITCH
    return keys + [("abc" if symbols else "#+=", 82, 486, 192, 550), (" ", 198, 486, 638, 550)]


# ---------------------------------------------------------------- screen


def cut(text, n):
    return text if len(text) <= n else text[:n - 1] + "…"


class Popup:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.overrideredirect(True)  # above every window, with or without a window manager
        self.root.configure(bg=INK, cursor="none")
        # A program that starts later (Squawk needs a while) opens its window on top: go above it.
        self.root.bind("<Visibility>", lambda e: e.state != "VisibilityUnobscured" and self.root.lift())
        self.c = tk.Canvas(self.root, width=SIZE, height=SIZE, bg=INK, highlightthickness=0)
        self.c.place(relx=.5, rely=.5, anchor="center")
        self.c.bind("<Button-1>", self.tap)
        self.pool = ThreadPoolExecutor(3)
        self.screen = None  # None (not shown) | list | keys | busy
        self.offline_since, self.snooze_until = None, 0
        self.nets, self.known, self.page, self.message = {}, {}, 0, ""
        self.tick()

    def job(self, fn, done, *args):
        """Run fn(*args) in the background, then done(result) here."""
        future = self.pool.submit(fn, *args)

        def poll():
            if future.done():
                done(future.result())
            else:
                self.root.after(100, poll)
        poll()

    # ------------------------------------------------ when to show
    def tick(self):
        self.root.after(CHECK_MS, self.tick)
        self.job(online, self.on_state)

    def on_state(self, is_online):
        now = time.monotonic()
        if is_online:
            self.offline_since = None
            if self.screen in ("list", "keys"):
                self.hide()
            return
        if self.offline_since is None:
            self.offline_since = now
        if self.screen is None and now - self.offline_since >= GRACE_S and now >= self.snooze_until:
            self.show()
        elif self.screen == "list":
            self.refresh()

    def show(self):
        self.pool.submit(nmcli, "radio", "wifi", "on")
        self.root.geometry(f"{self.root.winfo_screenwidth()}x{self.root.winfo_screenheight()}+0+0")
        self.root.deiconify()
        self.root.lift()
        self.nets, self.page = {}, 0
        self.show_list()
        self.refresh()

    def hide(self):
        self.screen = None
        self.root.withdraw()

    def snooze(self):
        self.snooze_until = time.monotonic() + SNOOZE_S
        self.hide()

    def refresh(self):
        self.job(lambda: (networks(), saved()), self.on_networks)

    def on_networks(self, result):
        new, self.known = result
        # Keep the order while the list is open, or a row moves away under the finger.
        self.nets = {**{s: new[s] for s in self.nets if s in new}, **new}
        if self.screen == "list":
            self.show_list(self.message)

    # ------------------------------------------------ drawing
    def clear(self, screen):
        self.screen = screen
        self.c.delete("all")
        self.hits = []

    def text(self, x, y, text, size=18, color=TEXT, anchor="center", bold=False, **kw):
        font = ("JetBrains Mono", -size, "bold" if bold else "normal")
        return self.c.create_text(x, y, text=text, font=font, fill=color, anchor=anchor, **kw)

    def button(self, box, label, command, size=20, fill=INK, color=TEXT, outline=RULE):
        rect = self.c.create_rectangle(*box, fill=fill, outline=outline)
        text = self.text((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, label, size, color)
        self.hits.append((box, rect, command))
        return rect, text

    def tap(self, event):
        for (x0, y0, x1, y1), rect, command in self.hits:
            if x0 - 3 <= event.x <= x1 + 3 and y0 - 3 <= event.y <= y1 + 3:  # gaps count, too
                fill = self.c.itemcget(rect, "fill")
                self.c.itemconfigure(rect, fill=MID)
                self.c.after(120, lambda: self.c.itemcget(rect, "fill") == MID
                             and self.c.itemconfigure(rect, fill=fill))
                command()
                return

    def show_list(self, message=""):
        self.clear("list")
        self.message = message
        self.button((332, 18, 388, 60), "×", self.snooze, 26, outline=INK)
        self.text(360, 88, "WLAN auswählen", 28, bold=True)
        self.text(360, 122, message or "Keine Verbindung", 16, ALERT if message else MID)
        names, rows = list(self.nets), 5
        pages = max(1, -(-len(names) // rows))
        self.page = min(self.page, pages - 1)
        if not names:
            self.text(360, 340, "Suche Netzwerke …", 20, MID)
        for i, ssid in enumerate(names[self.page * rows:][:rows]):
            signal, sec = self.nets[ssid]
            y = 148 + i * 80
            rect = self.c.create_rectangle(96, y, 624, y + 76, fill=INK, outline=INK)
            self.c.create_line(96, y + 78, 624, y + 78, fill=RULE)
            note = "gespeichert" if ssid in self.known else "" if sec else "offen"
            self.text(112, y + (26 if note else 38), cut(ssid, 30), 22, anchor="w")
            self.text(112, y + 55, note, 15, MID, "w")
            for b in range(4):
                self.c.create_rectangle(572 + b * 10, y + 46 - b * 7, 578 + b * 10, y + 54, width=0,
                                        fill=TEXT if signal > b * 25 else RULE)
            self.hits.append(((96, y, 624, y + 76), rect, lambda s=ssid, k=sec: self.pick(s, k)))
        if pages > 1:
            self.text(360, 586, f"{self.page + 1}/{pages}", 18, MID)
            for x, label, step in ((190, "‹", -1), (430, "›", 1)):
                self.button((x, 558, x + 100, 614), label, lambda s=step: self.turn(s, pages), 28)
        self.button((240, 628, 480, 674), "Anderes Netzwerk", lambda: self.show_keys(), 17)

    def turn(self, step, pages):
        self.page = (self.page + step) % pages
        self.show_list(self.message)

    def pick(self, ssid, sec):
        if ssid in self.known or not sec:
            self.join(ssid, sec)
        else:
            self.show_keys(ssid, sec)

    def show_keys(self, ssid=None, sec="", hidden=False, value="", error=""):
        """Type the password for a network, or with no ssid the name of a hidden one."""
        self.ssid, self.sec, self.hidden, self.value, self.error = ssid, sec, hidden, value, error
        self.symbols, self.shift, self.masked = False, 0, False  # shift: 0 off, 1 next key, 2 locked
        self.draw_keys()

    def draw_keys(self):
        self.clear("keys")
        self.button((290, 18, 430, 60), "Zurück", lambda: self.show_list(), 17, outline=INK)
        self.text(360, 88, cut(self.ssid or "Anderes Netzwerk", 24), 24, bold=True)
        hint = ("Name des Netzwerks" if self.ssid is None else
                "Passwort, leer lassen falls offen" if self.hidden else "Passwort")
        self.text(360, 121, self.error or hint, 16, ALERT if self.error else MID)
        self.c.create_rectangle(120, 142, 600, 194, fill=RAISE, outline=RULE)
        self.entry = self.text(134, 168, "", 22, anchor="w")
        if self.ssid is not None:
            self.button((500, 143, 599, 193), "Zeigen" if self.masked else "Verbergen", self.mask, 14,
                        RAISE, MID, RAISE)
        for label, *box in keyboard(self.symbols, self.shift):
            on = label == "⇧" and self.shift
            self.button(box, "Leerzeichen" if label == " " else "⇪" if on == 2 else label,
                        lambda k=label: self.key(k), 15 if label == " " else 24,
                        TEXT if on else INK, INK if on else MID if label == " " else TEXT)
        self.go = self.button((210, 562, 510, 626), "Weiter" if self.ssid is None else "Verbinden",
                              self.submit, 22)
        self.update_entry()

    def update_entry(self):
        shown = "•" * len(self.value) if self.masked else self.value
        self.c.itemconfigure(self.entry, text=(shown if len(shown) < 26 else "…" + shown[-24:]) + "▏")
        ok = self.valid()
        self.c.itemconfigure(self.go[0], fill=TEXT if ok else INK)
        self.c.itemconfigure(self.go[1], fill=INK if ok else MID)

    def valid(self):
        if self.ssid is None:
            return bool(self.value)
        if self.hidden and not self.value:
            return True
        return len(self.value) >= (8 if self.hidden or "WPA" in self.sec else 1)

    def mask(self):
        self.masked = not self.masked
        self.draw_keys()

    def key(self, k):
        if k in ("#+=", "abc"):
            self.symbols, self.shift = not self.symbols, 0
            self.draw_keys()
        elif k == "⇧":
            self.shift = (self.shift + 1) % 3
            self.draw_keys()
        else:
            self.value = self.value[:-1] if k == "⌫" else self.value + k
            if self.shift == 1 and k != "⌫":
                self.shift = 0
                self.draw_keys()
            else:
                self.update_entry()

    def submit(self):
        if not self.valid():
            return
        if self.ssid is None:
            self.show_keys(self.value, hidden=True)
        else:
            self.join(self.ssid, self.sec, self.value, self.hidden)

    def join(self, ssid, sec, password="", hidden=False):
        self.clear("busy")
        self.text(360, 318, "Verbinde mit", 18, MID)
        self.text(360, 360, cut(ssid, 30), 28, bold=True)
        dots = self.text(360, 410, "•", 22, MID)

        def animate(n=0):
            if self.c.type(dots):  # gone with the screen
                self.c.itemconfigure(dots, text="• " * n + "•")
                self.root.after(500, animate, (n + 1) % 3)
        animate()

        def done(error):
            if error is None:
                self.offline_since = None
                self.clear("busy")
                self.text(360, 360, "Verbunden", 28, bold=True)
                self.root.after(1500, self.hide)
            elif sec or hidden:
                self.show_keys(ssid, sec, hidden, password, error)  # fix the typo, don't retype
            else:
                self.show_list(error)
        self.job(connect, done, ssid, password, hidden)


if __name__ == "__main__":
    time.sleep(10)  # Tk reads the screen size once: let ~/.xinitrc set it with xrandr first
    Popup().root.mainloop()
