#!/bin/bash
# Compatibility bootstrap; the single installer owns configuration and backups.
set -Eeuo pipefail
SCRIPT_DIR=$(cd -- "$(dirname -- "$0")" && pwd -P)
exec bash "$SCRIPT_DIR/install.sh" "$@"
