# round-wifi

A Wi-Fi setup screen for a Raspberry Pi with a round 720×720 touch display and no keyboard. While the
Pi is offline it covers the screen: pick a network, type the password, done. Then it gets out of the way.

| ![List of networks](docs/list.png) | ![On-screen keyboard](docs/keyboard.png) |
|---|---|

It was made for a kiosk that shows [Squawk](https://github.com/NyxeI/squawk), but doesn't need it or
know about it: it works on top of any program in an X session. Texts are in German, the keyboard is QWERTZ.

## Install

Needs Raspberry Pi OS 12 or newer (NetworkManager) and an X session started from `~/.xinitrc`.

```sh
git clone https://github.com/NyxeI/round-wifi.git
cd round-wifi
./install.sh            # update: git pull && ./install.sh
pkill -x Xorg           # restart the display, or reboot
```

The installer adds two small packages (`python3-tk`, `fonts-jetbrains-mono`), copies the program to
`~/.local/bin/round-wifi` and adds one line to `~/.xinitrc`. `./install.sh --uninstall` takes the program
and the line out again.

**Try it:** `nmcli device disconnect wlan0`. The screen appears after about 30 seconds.

## How it behaves

- It appears after 30 seconds without a Wi-Fi or Ethernet connection, so not for a short dropout.
- It disappears by itself once there is a connection, also when a known network comes back.
- **×** hides it for 10 minutes.
- Saved networks connect with a tap. If the stored password no longer works, the keyboard opens.
- **Anderes Netzwerk** is for networks that hide their name.
- A failed attempt leaves nothing behind; a working network is remembered by NetworkManager.

Not supported: company networks with user names (802.1X; not listed), login pages as in hotels, and
changing the network while connected. It checks for a connection to the network, not whether the
internet behind it works.

## Problems

| Problem | Solution |
|---|---|
| No networks appear | Set the Wi-Fi country: `sudo raspi-config` → *Localisation Options* → *WLAN Country* |
| "Keine Berechtigung für das Netzwerk" | Start it from the session on the display (`~/.xinitrc`), not over SSH or as a service |
| Picture not centred | It reads the screen size 10 seconds after the start; set the resolution earlier in `~/.xinitrc` |

## Development

One file, Python 3.9+ with Tkinter, controls NetworkManager through `nmcli`. Tests need neither a display
nor a network: `python3 -m pytest -q`.

## License

Copyright (C) 2026 Nyxel

This program is free software: you can redistribute it and/or modify it under the terms of the GNU
General Public License, version 3, as published by the Free Software Foundation. It comes with
ABSOLUTELY NO WARRANTY. See [LICENSE](LICENSE).
