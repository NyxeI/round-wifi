#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Installs round-wifi for the current user and starts it from ~/.xinitrc.
# Usage: ./install.sh            install or update
#        ./install.sh --uninstall
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN="$HOME/.local/bin/round-wifi"
RC="$HOME/.xinitrc"

if [[ "${1:-}" == "--uninstall" ]]; then
  rm -f "$BIN"
  [[ -f "$RC" ]] && sed -i '\|/\.local/bin/round-wifi|d' "$RC"
  echo "round-wifi removed. Saved Wi-Fi networks stay."
  exit 0
fi

if ! systemctl is-active --quiet NetworkManager; then
  echo "NetworkManager is not running. On Raspberry Pi OS 11 switch to it first:" >&2
  echo "sudo raspi-config → Advanced Options → Network Config → NetworkManager" >&2
  exit 1
fi

sudo apt-get update -q
sudo apt-get install -y python3-tk fonts-jetbrains-mono
install -Dm755 "$SRC/round_wifi.py" "$BIN"

# From ~/.xinitrc, not as a service: it ends with the display, and only programs of the logged-in
# session may change networks without a password.
if [[ ! -f "$RC" ]]; then
  echo "No ~/.xinitrc found. Add this line where your display session starts:"
  echo "  \"$BIN\" &"
elif ! grep -qF "$BIN" "$RC"; then
  cp "$RC" "$RC.bak"
  if [[ "$(head -n 1 "$RC")" == '#!'* ]]; then at=1a; else at=1i; fi
  sed -i "$at \"$BIN\" &" "$RC"
  echo "Added to ~/.xinitrc (old version: ~/.xinitrc.bak)"
fi

if command -v raspi-config >/dev/null && [[ -z "$(raspi-config nonint get_wifi_country 2>/dev/null)" ]]; then
  echo "Note: no Wi-Fi country is set, so Wi-Fi stays off. Set it with:"
  echo "  sudo raspi-config → Localisation Options → WLAN Country"
fi
echo "Done. Restart the display (pkill -x Xorg) or reboot."
