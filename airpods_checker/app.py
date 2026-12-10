"""Small, dependency-free local web server for the AirPods Check UI."""

from __future__ import annotations

import ipaddress
import json
import mimetypes
import platform
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any

from . import __version__
from .bluetooth import BluetoothUnavailable, ScanBusy, bluetooth_status, scan_nearby_devices


STATIC_DIR = Path(__file__).resolve().parent / "static"


def _architecture_name() -> str:
    machine = platform.machine().lower()
    return {"aarch64": "arm64", "arm64": "arm64", "amd64": "x86_64"}.get(machine, machine or "unknown")


def _json_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


class AirPodsHTTPServer(ThreadingHTTPServer):
    daemon_threads = False
    allow_reuse_address = True


class AirPodsRequestHandler(BaseHTTPRequestHandler):
    server_version = f"AirPodsCheck/{__version__}"
    sys_version = ""

    def _send_bytes(
        self,
        body: bytes,
        content_type: str,
        status: int = 200,
        cache_control: str = "no-store",
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self'; "
            "script-src 'self'; connect-src 'self'; manifest-src 'self'; "
            "object-src 'none'; base-uri 'self'; frame-ancestors 'none'",
        )
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        self._send_bytes(_json_bytes(payload), "application/json; charset=utf-8", status)

    def _request_origin_is_same_host(self) -> bool:
        host = self.headers.get("Host")
        if not host:
            return False
        if not getattr(self.server, "allow_remote", False):
            try:
                parsed_host = urlsplit(f"//{host}")
                hostname = parsed_host.hostname
                host_port = parsed_host.port
                is_loopback = hostname == "localhost"
                if hostname and not is_loopback:
                    is_loopback = ipaddress.ip_address(hostname).is_loopback
                bound_port = self.server.server_address[1]
                if not is_loopback or host_port not in {None, bound_port}:
                    return False
            except ValueError:
                return False

        origin = self.headers.get("Origin")
        if not origin:
            return True
        try:
            parsed_origin = urlsplit(origin)
            return parsed_origin.scheme in {"http", "https"} and parsed_origin.netloc.lower() == host.lower()
        except ValueError:
            return False

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        path = urlsplit(self.path).path
        if path == "/api/status":
            status = bluetooth_status()
            self._send_json(
                {
                    "ok": True,
                    "ready": status["ready"],
                    "reason": status["reason"],
                    "message": status["message"],
                    "setup": status.get("setup", []),
                    "platform": platform.system(),
                    "architecture": _architecture_name(),
                    "version": __version__,
                }
            )
            return

        if path in {"/", "/index.html"}:
            self._send_static(STATIC_DIR / "index.html", cache_control="no-cache")
            return

        if path == "/sw.js":
            self._send_static(
                STATIC_DIR / "sw.js",
                cache_control="no-cache",
                extra_headers={"Service-Worker-Allowed": "/"},
            )
            return

        if path.startswith("/static/"):
            asset_name = path.removeprefix("/static/")
            if not asset_name or "/" in asset_name or "\\" in asset_name or asset_name.startswith("."):
                self._send_json({"ok": False, "error": "not_found"}, 404)
                return
            self._send_static(STATIC_DIR / asset_name)
            return

        self._send_json({"ok": False, "error": "not_found"}, 404)

    def _send_static(
        self,
        file_path: Path,
        cache_control: str = "public, max-age=3600",
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        try:
            resolved = file_path.resolve(strict=True)
            resolved.relative_to(STATIC_DIR.resolve())
            if not resolved.is_file():
                raise FileNotFoundError
            body = resolved.read_bytes()
        except (OSError, ValueError):
            self._send_json({"ok": False, "error": "not_found"}, 404)
            return
        content_type = mimetypes.guess_type(resolved.name)[0] or "application/octet-stream"
        if resolved.suffix == ".webmanifest":
            content_type = "application/manifest+json"
        if resolved.suffix in {".js", ".css", ".svg"}:
            content_type += "; charset=utf-8"
        self._send_bytes(body, content_type, cache_control=cache_control, extra_headers=extra_headers)

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        path = urlsplit(self.path).path
        if path not in {"/api/scan", "/api/shutdown"}:
            self._send_json({"ok": False, "error": "not_found"}, 404)
            return
        if not self._request_origin_is_same_host():
            self._send_json({"ok": False, "error": "cross_origin_request"}, 403)
            return
        if path == "/api/shutdown":
            self._send_json({"ok": True})
            threading.Thread(target=self.server.shutdown, name="airpods-shutdown", daemon=True).start()
            return

        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            self._send_json({"ok": False, "error": "expected_json"}, 415)
            return
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            content_length = 0
        if content_length < 0 or content_length > 4096:
            self._send_json({"ok": False, "error": "request_too_large"}, 413)
            return
        try:
            body = self.rfile.read(content_length)
            request = json.loads(body.decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json({"ok": False, "error": "invalid_json"}, 400)
            return
        if not isinstance(request, dict):
            self._send_json({"ok": False, "error": "invalid_request"}, 400)
            return
        seconds = request.get("seconds", 12)
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
            self._send_json({"ok": False, "error": "invalid_scan_duration"}, 400)
            return
        seconds = max(5, min(30, int(seconds)))
        try:
            result = scan_nearby_devices(seconds)
            self._send_json(result)
        except ScanBusy as exc:
            self._send_json({"ok": False, "error": "scan_busy", "message": str(exc)}, 409)
        except BluetoothUnavailable as exc:
            self._send_json(
                {
                    "ok": False,
                    "error": exc.code,
                    "message": exc.message,
                    "setup": exc.setup,
                },
                503,
            )
        except Exception as exc:  # Keep details out of the browser response.
            self._send_json(
                {
                    "ok": False,
                    "error": "scan_failed",
                    "message": "スキャンを完了できませんでした。Bluetooth サービスの状態を確認して再度お試しください。",
                },
                500,
            )
            self.log_error("Bluetooth scan failed: %s", exc)

    def log_message(self, format: str, *args: Any) -> None:
        # Keep the local launcher quiet; diagnostics are available in the UI.
        return


def create_server(
    host: str = "127.0.0.1", port: int = 8787, allow_remote: bool = False
) -> AirPodsHTTPServer:
    server = AirPodsHTTPServer((host, port), AirPodsRequestHandler)
    server.allow_remote = allow_remote
    return server
