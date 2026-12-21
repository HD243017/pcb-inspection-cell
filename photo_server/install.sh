#!/bin/sh
set -eu
cd "$(dirname "$0")"
units="$HOME/.config/systemd/user"
mkdir -p "$units"
ln -sfnT "$(pwd -P)" "$HOME/.config/pcb-photo"
cp photo-server.service photo-clean.service photo-clean.timer "$units/"
systemctl --user daemon-reload
systemctl --user enable --now photo-server.service
echo 'Review cleanup.py preview before enabling photo-clean.timer.'
