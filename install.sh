#!/usr/bin/env bash
set -euo pipefail

SOURCE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${HOME}/.local/share/airpods-check"
BIN_DIR="${HOME}/.local/bin"
DESKTOP_DIR="${HOME}/.local/share/applications"
ICON_ROOT="${HOME}/.local/share/icons/hicolor"

if ! command -v python3 >/dev/null 2>&1; then
  echo "エラー: Python 3 が必要です。" >&2
  exit 1
fi
python3 - <<'PY'
import sys
if sys.version_info < (3, 9):
    print("エラー: Python 3.9 以上が必要です。", file=sys.stderr)
    raise SystemExit(1)
PY

mkdir -p "$APP_DIR" "$BIN_DIR" "$DESKTOP_DIR" \
  "$ICON_ROOT/scalable/apps" "$ICON_ROOT/192x192/apps" "$ICON_ROOT/512x512/apps"
install -m 755 "$SOURCE_DIR/run.py" "$APP_DIR/run.py"
cp -R "$SOURCE_DIR/airpods_checker" "$APP_DIR/"
install -m 644 "$SOURCE_DIR/README.md" "$APP_DIR/README.md"

cat > "$BIN_DIR/airpods-checker" <<EOF
#!/usr/bin/env sh
exec python3 "$APP_DIR/run.py" --open "\$@"
EOF
chmod 755 "$BIN_DIR/airpods-checker"

install -m 644 "$APP_DIR/airpods_checker/static/icon.svg" \
  "$ICON_ROOT/scalable/apps/airpods-checker.svg"
install -m 644 "$APP_DIR/airpods_checker/static/icon-192.png" \
  "$ICON_ROOT/192x192/apps/airpods-checker.png"
install -m 644 "$APP_DIR/airpods_checker/static/icon-512.png" \
  "$ICON_ROOT/512x512/apps/airpods-checker.png"

cat > "$DESKTOP_DIR/airpods-checker.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=AirPods Check
GenericName=Bluetooth device checker
Comment=AirPods の Bluetooth 公開情報を確認します（純正認証ではありません）
Exec="$BIN_DIR/airpods-checker"
Icon=airpods-checker
Terminal=false
Categories=Utility;AudioVideo;
Keywords=AirPods;Bluetooth;BlueZ;authenticity;
StartupNotify=true
EOF
chmod 644 "$DESKTOP_DIR/airpods-checker.desktop"

printf 'AirPods Check をインストールしました。\n'
printf 'アプリ一覧から「AirPods Check」を起動するか、%s を実行してください。\n' "$BIN_DIR/airpods-checker"
if ! command -v bluetoothctl >/dev/null 2>&1; then
  printf 'Bluetooth スキャンには BlueZ が必要です。Debian / Ubuntu: sudo apt install bluez\n'
fi
