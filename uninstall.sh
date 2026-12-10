#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${HOME}/.local/share/airpods-check"
BIN_PATH="${HOME}/.local/bin/airpods-checker"
DESKTOP_PATH="${HOME}/.local/share/applications/airpods-checker.desktop"
ICON_ROOT="${HOME}/.local/share/icons/hicolor"

rm -rf -- "$APP_DIR"
rm -f -- "$BIN_PATH" "$DESKTOP_PATH" \
  "$ICON_ROOT/scalable/apps/airpods-checker.svg" \
  "$ICON_ROOT/192x192/apps/airpods-checker.png" \
  "$ICON_ROOT/512x512/apps/airpods-checker.png"
printf 'AirPods Check をアンインストールしました。\n'
