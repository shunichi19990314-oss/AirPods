#!/usr/bin/env python3
"""Launch AirPods Check on Linux (Python standard library only)."""

from __future__ import annotations

import argparse
import ipaddress
import platform
import webbrowser
from airpods_checker.app import create_server


def _is_loopback_host(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="AirPods Bluetooth inspection app for Linux")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8787, help="HTTP port (default: 8787)")
    parser.add_argument("--open", action="store_true", help="open the local app in the default browser")
    parser.add_argument(
        "--allow-remote",
        action="store_true",
        help="allow a non-loopback bind; exposes the local Bluetooth scanner to that network",
    )
    args = parser.parse_args()

    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    if not _is_loopback_host(args.host) and not args.allow_remote:
        parser.error("non-loopback hosts require --allow-remote; keep the default loopback bind for local use")

    try:
        server = create_server(args.host, args.port, allow_remote=args.allow_remote)
    except OSError as exc:
        parser.error(f"could not start local server: {exc}")

    bound_host, bound_port = server.server_address[:2]
    if bound_host in {"0.0.0.0", "::"}:
        open_host = "127.0.0.1" if bound_host == "0.0.0.0" else "[::1]"
    else:
        open_host = f"[{bound_host}]" if ":" in bound_host else bound_host
    url = f"http://{open_host}:{bound_port}/"
    print(f"AirPods Check を起動しました: {url}")
    print(f"Linux {platform.machine()} · 終了するには Ctrl+C を押してください")
    if args.allow_remote:
        print("警告: 非ローカル接続を許可しています。信頼できるネットワークでのみ使用してください。")
    if args.open:
        webbrowser.open(url)

    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\nAirPods Check を終了します。")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
