#!/bin/sh
# Installs or updates the PC program and its systemd user service. Independent of this folder afterwards.
set -eu

here=$(cd "$(dirname "$0")" && pwd)
units="$HOME/.config/systemd/user"
config="$HOME/.config/cyd-pc-status.conf"

systemctl --user disable --now cyd-pc-status.service 2> /dev/null || true
rm -f "$units/cyd-pc-status.service"  # Could be a link to another place.
install -D -m 755 "$here/cyd_pc_status.py" "$HOME/.local/bin/cyd-pc-status"
install -D -m 644 "$here/cyd-pc-status.service" "$units/cyd-pc-status.service"
if [ ! -e "$config" ]; then
    echo 'CYD_OPTIONS=--disk System=/' > "$config"
fi
systemctl --user daemon-reload
systemctl --user enable cyd-pc-status.service
systemctl --user start cyd-pc-status.service
echo "Installed. Options: $config"
