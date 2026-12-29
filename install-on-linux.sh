#!/usr/bin/env bash
# Installs AlwaysOnAgent Lite on Linux and opens it. Run it from a terminal in this folder:  bash install-on-linux.sh
cd "$(dirname "$0")" && exec bash scripts/install_unix.sh "$@"
