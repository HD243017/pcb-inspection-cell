#!/bin/sh
set -eu
cd "$(dirname "$0")"
exec python3 photo_server.py --host "${PHOTO_HOST:-0.0.0.0}"
