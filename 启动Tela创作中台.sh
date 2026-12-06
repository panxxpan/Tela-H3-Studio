#!/usr/bin/env bash
# Tela Studio 一键启动 / one-click launcher for Linux.
set -e
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$ROOT_DIR/studio/bootstrap.sh" "$@"
