"""Bluetooth discovery helpers backed by BlueZ's bluetoothctl command.

The data collected here is useful for comparing public Bluetooth advertising
hints. It cannot authenticate an Apple product.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import threading
import time
from collections import OrderedDict
from typing import Any


class BluetoothUnavailable(RuntimeError):
    """Raised when BlueZ or a powered Bluetooth adapter is unavailable."""

    def __init__(self, code: str, message: str, setup: list[str] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.setup = setup or []


class ScanBusy(RuntimeError):
    """Raised when another scan is already in progress."""


_SCAN_LOCK = threading.Lock()
_DEVICE_LINE_RE = re.compile(
    r"^\s*(?:\[[^\]]+\]\s*)?Device\s+([0-9a-fA-F:]{17})(?:\s+(.*?))?\s*$"
)
_UUID_RE = re.compile(
    r"(?i)\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b"
)
_SHORT_UUID_RE = re.compile(r"(?i)\b0x([0-9a-f]{4})\b")
_AIRPODS_NAME_RE = re.compile(r"air\s*pods?", re.IGNORECASE)
_AUDIO_UUIDS = {
    "00001108-0000-1000-8000-00805f9b34fb",  # Headset
    "0000110a-0000-1000-8000-00805f9b34fb",  # Audio Source
    "0000110b-0000-1000-8000-00805f9b34fb",  # Audio Sink
    "0000110c-0000-1000-8000-00805f9b34fb",  # A/V Remote Control
    "0000110d-0000-1000-8000-00805f9b34fb",  # Advanced Audio Distribution
    "0000110e-0000-1000-8000-00805f9b34fb",  # A/V Remote Control Target
    "0000111e-0000-1000-8000-00805f9b34fb",  # Handsfree
    "0000111f-0000-1000-8000-00805f9b34fb",  # Handsfree Audio Gateway
}


def _run_show(bluetoothctl: str) -> tuple[int, str]:
    try:
        result = subprocess.run(
            [bluetoothctl, "show"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=6,
            check=False,
        )
        return result.returncode, (result.stdout or "") + "\n" + (result.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "Timed out while contacting bluetoothd"
    except OSError as exc:
        return 127, str(exc)


def bluetooth_status() -> dict[str, Any]:
    """Return a concise, non-sensitive view of the local BlueZ adapter."""
    executable = shutil.which("bluetoothctl")
    if not executable:
        return {
            "ready": False,
            "reason": "missing_bluetoothctl",
            "message": "BlueZ の bluetoothctl が見つかりません。先に BlueZ をインストールしてください。",
            "setup": [
                "Debian / Ubuntu: sudo apt install bluez",
                "Fedora: sudo dnf install bluez",
                "Arch Linux: sudo pacman -S bluez bluez-utils",
            ],
        }

    returncode, output = _run_show(executable)
    if "No default controller available" in output or not re.search(
        r"(?im)^\s*Controller\s+[0-9a-f:]{17}", output
    ):
        return {
            "ready": False,
            "reason": "no_adapter",
            "message": "Bluetooth アダプターが見つからないか、bluetoothd に接続できません。アダプターと Bluetooth サービスを確認してください。",
            "setup": [
                "USB / 内蔵 Bluetooth アダプターが認識されているか確認",
                "Debian / Ubuntu: sudo systemctl enable --now bluetooth",
                "Bluetooth をオンにしてから「状態を再確認」を押す",
            ],
        }

    powered_match = re.search(r"(?im)^\s*Powered:\s*(yes|no)\s*$", output)
    powered = bool(powered_match and powered_match.group(1).lower() == "yes")
    if not powered:
        return {
            "ready": False,
            "reason": "adapter_off",
            "message": "Bluetooth アダプターは見つかりましたが、電源がオフです。Linux の Bluetooth 設定でオンにしてください。",
            "setup": [
                "デスクトップの Bluetooth 設定で Bluetooth をオンにする",
                "または端末で bluetoothctl power on を実行する",
            ],
        }

    return {
        "ready": True,
        "reason": "ready",
        "message": "Bluetooth アダプターの準備ができています。",
        "setup": [],
        "powered": True,
        "bluetoothctl_available": True,
        "controller_name": _parse_controller_name(output),
    }


def _parse_controller_name(output: str) -> str | None:
    match = re.search(r"(?im)^\s*Alias:\s*(.+?)\s*$", output)
    return match.group(1) if match else None


def _empty_device(address: str) -> dict[str, Any]:
    return {
        "address": address.upper(),
        "name": "",
        "rssi": None,
        "uuids": set(),
        "manufacturer_ids": set(),
        "manufacturer_data": {},
        "service_data": {},
        "connected": False,
    }


def _normalize_manufacturer_id(raw: str) -> str | None:
    token_match = re.search(r"(?i)(?:0x)?([0-9a-f]{1,4})", raw.strip())
    if not token_match:
        return None
    try:
        return f"{int(token_match.group(1), 16):04x}"
    except ValueError:
        return None


def _normalize_uuid(raw: str) -> str | None:
    uuid_match = _UUID_RE.search(raw)
    if uuid_match:
        return uuid_match.group(1).lower()
    short_match = _SHORT_UUID_RE.search(raw)
    if short_match:
        short = short_match.group(1).lower()
        return f"0000{short}-0000-1000-8000-00805f9b34fb"
    return None


def parse_bluetoothctl_output(output: str) -> list[dict[str, Any]]:
    """Parse device names, RSSI, UUIDs and company identifiers from BlueZ text.

    bluetoothctl's human-readable output differs slightly by BlueZ version, so
    parsing is intentionally tolerant. It only retains a few public fields.
    """
    devices: OrderedDict[str, dict[str, Any]] = OrderedDict()
    current_address: str | None = None
    active_data: tuple[str, str] | None = None

    def get_device(address: str) -> dict[str, Any]:
        normalized = address.upper()
        if normalized not in devices:
            devices[normalized] = _empty_device(normalized)
        return devices[normalized]

    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        device_match = _DEVICE_LINE_RE.match(raw_line)
        property_line = line
        if device_match:
            current_address = device_match.group(1).upper()
            item = get_device(current_address)
            property_line = (device_match.group(2) or "").strip()
            if not property_line:
                active_data = None
                continue
            # A scan event can carry the device name on the same line.
            if not re.match(
                r"(?i)^(?:Name|Alias|RSSI|TxPower|UUID|Connected)\s*:|"
                r"^(?:ManufacturerData|ServiceData)\.(?:Key|Value)\s*:",
                property_line,
            ):
                if property_line.lower() not in {"(public)", "(random)"}:
                    item["name"] = property_line
                active_data = None
                continue
        else:
            # Some versions print a device address in a property event.
            event_match = re.match(
                r"(?i)^\[(?:NEW|CHG|DEL)\]\s+Device\s+"
                r"([0-9a-f:]{17})\s+(.+)$",
                line,
            )
            if event_match:
                current_address = event_match.group(1).upper()
                get_device(current_address)
                property_line = event_match.group(2).strip()
            elif current_address is None:
                continue

        if current_address is None:
            continue
        item = get_device(current_address)

        key_match = re.match(
            r"(?i)^(ManufacturerData|ServiceData)\.Key:\s*(.*?)\s*$",
            property_line,
        )
        if key_match:
            kind = key_match.group(1).lower()
            raw_key = key_match.group(2).strip()
            normalized_key = (
                _normalize_manufacturer_id(raw_key)
                if kind == "manufacturerdata"
                else (_normalize_uuid(raw_key) or raw_key.lower())
            )
            if normalized_key:
                store = "manufacturer_data" if kind == "manufacturerdata" else "service_data"
                item[store].setdefault(normalized_key, "")
                if kind == "manufacturerdata":
                    item["manufacturer_ids"].add(normalized_key)
                active_data = (store, normalized_key)
            else:
                active_data = None
            continue

        value_match = re.match(
            r"(?i)^(ManufacturerData|ServiceData)\.Value:\s*(.*?)\s*$",
            property_line,
        )
        if value_match:
            kind = value_match.group(1).lower()
            store = "manufacturer_data" if kind == "manufacturerdata" else "service_data"
            raw_value = value_match.group(2).strip()
            if active_data and active_data[0] == store:
                prior = item[store].get(active_data[1], "")
                item[store][active_data[1]] = " ".join(part for part in (prior, raw_value) if part)
            active_data = active_data if not raw_value else None
            continue

        # Multiline byte arrays are sometimes indented on the line after Value.
        if active_data and re.match(r"^(?:0x[0-9a-fA-F]{2}|[0-9a-fA-F]{2})(?:\s|$)", property_line):
            store, key = active_data
            prior = item[store].get(key, "")
            item[store][key] = " ".join(part for part in (prior, property_line) if part)
            continue

        active_data = None
        name_match = re.match(r"(?i)^(?:Name|Alias):\s*(.*?)\s*$", property_line)
        if name_match:
            if name_match.group(1):
                item["name"] = name_match.group(1)
            continue

        rssi_match = re.match(r"(?i)^RSSI:\s*(-?\d+)\s*$", property_line)
        if rssi_match:
            item["rssi"] = int(rssi_match.group(1))
            continue

        connected_match = re.match(r"(?i)^Connected:\s*(yes|no)\s*$", property_line)
        if connected_match:
            item["connected"] = connected_match.group(1).lower() == "yes"
            continue

        if re.match(r"(?i)^UUID:", property_line):
            uuid = _normalize_uuid(property_line)
            if uuid:
                item["uuids"].add(uuid)

    result: list[dict[str, Any]] = []
    for item in devices.values():
        # Prefer a friendly Alias/Name discovered in `info` over an empty name.
        item["uuids"] = sorted(item["uuids"])
        item["manufacturer_ids"] = sorted(item["manufacturer_ids"])
        item["manufacturer_data"] = sorted(item["manufacturer_data"].keys())
        item["service_data"] = sorted(item["service_data"].keys())
        result.append(item)
    return result


def _masked_address(address: str) -> str:
    pieces = address.split(":")
    if len(pieces) == 6:
        return ":".join(pieces[:3] + ["••", "••", "••"])
    return address


def analyze_device(device: dict[str, Any]) -> dict[str, Any]:
    """Add transparent hints without claiming a genuine/counterfeit verdict."""
    name = str(device.get("name") or "")
    uuids = {str(value).lower() for value in device.get("uuids", [])}
    manufacturer_ids = {
        str(value).lower().removeprefix("0x")
        for value in device.get("manufacturer_ids", [])
    }
    has_airpods_name = bool(_AIRPODS_NAME_RE.search(name))
    has_apple_id = "004c" in manufacturer_ids or "4c" in manufacturer_ids
    has_audio_profile = bool(uuids.intersection(_AUDIO_UUIDS))

    checks = [
        {
            "id": "airpods_name",
            "label": "デバイス名に「AirPods」を含む",
            "observed": has_airpods_name,
            "note": "表示名は自由に変更・偽装できます。",
        },
        {
            "id": "apple_company_id",
            "label": "Apple の製造元 ID (0x004C)",
            "observed": has_apple_id,
            "note": "公開されている ID であり、単独では Apple 製品の証明になりません。",
        },
        {
            "id": "audio_profile",
            "label": "Bluetooth 音声プロファイル",
            "observed": has_audio_profile,
            "note": "一般的な Bluetooth 音声機器にも使われる情報です。",
        },
    ]

    if has_airpods_name and has_apple_id:
        summary = "AirPods の表示名と Apple の製造元 ID が見つかりました。いずれも偽装可能な参考情報です。"
    elif has_airpods_name:
        summary = "AirPods の表示名が見つかりました。表示名だけでは純正かどうか確認できません。"
    elif has_apple_id:
        summary = "Apple の製造元 ID が見つかりました。AirPods 固有の証拠ではありません。"
    elif has_audio_profile:
        summary = "Bluetooth 音声プロファイルが見つかりました。AirPods 固有の情報ではありません。"
    else:
        summary = "真贋の判断に使える Bluetooth の手がかりを十分に取得できませんでした。"

    return {
        "address": str(device.get("address", "")),
        "masked_address": _masked_address(str(device.get("address", ""))),
        "name": name or "名前未公開のデバイス",
        "rssi": device.get("rssi"),
        "uuids": device.get("uuids", []),
        "manufacturer_ids": device.get("manufacturer_ids", []),
        "candidate": has_airpods_name,
        "has_apple_manufacturer_id": has_apple_id,
        "has_audio_profile": has_audio_profile,
        "connected": bool(device.get("connected", False)),
        "verdict": "未検証",
        "summary": summary,
        "checks": checks,
    }


def _send_command(process: subprocess.Popen[str], command: str) -> None:
    if process.stdin is None:
        raise RuntimeError("bluetoothctl の入力ストリームを開けませんでした")
    process.stdin.write(command + "\n")
    process.stdin.flush()


def _collect_scan_output(seconds: int, bluetoothctl: str) -> str:
    """Run bluetoothctl in interactive mode so discovery can be stopped cleanly."""
    try:
        process = subprocess.Popen(
            [bluetoothctl],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
    except OSError as exc:
        raise BluetoothUnavailable(
            "bluetoothctl_error",
            f"bluetoothctl を起動できませんでした: {exc}",
        ) from exc

    output: list[str] = []
    output_lock = threading.Lock()

    def read_output() -> None:
        assert process.stdout is not None
        for line in process.stdout:
            with output_lock:
                output.append(line)

    reader = threading.Thread(target=read_output, name="bluetoothctl-output", daemon=True)
    reader.start()
    try:
        _send_command(process, "scan on")
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            time.sleep(min(0.2, max(0.0, deadline - time.monotonic())))
        _send_command(process, "scan off")
        # Give BlueZ time to flush the final Changed/Device lines before asking
        # for verbose Device1 properties (RSSI, UUID and ManufacturerData).
        time.sleep(0.25)
        with output_lock:
            first_pass = "".join(output)
        addresses = [device["address"] for device in parse_bluetoothctl_output(first_pass)]
        for address in addresses[:50]:
            _send_command(process, f"info {address}")
        _send_command(process, "quit")
        try:
            process.wait(timeout=6)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        reader.join(timeout=2)
        with output_lock:
            return "".join(output)
    except (BrokenPipeError, OSError) as exc:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)
        reader.join(timeout=1)
        raise BluetoothUnavailable(
            "bluetoothctl_error",
            "Bluetooth スキャン中に bluetoothctl との接続が切れました。Bluetooth サービスを確認してください。",
        ) from exc


def scan_nearby_devices(seconds: int = 12) -> dict[str, Any]:
    """Scan nearby Bluetooth devices and return cautious, explainable hints."""
    seconds = max(5, min(30, int(seconds)))
    if not _SCAN_LOCK.acquire(blocking=False):
        raise ScanBusy("別の Bluetooth スキャンが実行中です。完了してから再度お試しください。")

    started = time.monotonic()
    try:
        status = bluetooth_status()
        if not status["ready"]:
            raise BluetoothUnavailable(
                status["reason"], status["message"], status.get("setup", [])
            )
        executable = shutil.which("bluetoothctl")
        if not executable:
            raise BluetoothUnavailable(
                "missing_bluetoothctl",
                "bluetoothctl が見つかりません。BlueZ をインストールしてください。",
            )

        raw_output = _collect_scan_output(seconds, executable)
        devices = parse_bluetoothctl_output(raw_output)
        analyzed = [analyze_device(device) for device in devices]
        analyzed.sort(
            key=lambda device: (
                not device["candidate"],
                device["name"].lower(),
                device["address"],
            )
        )
        return {
            "ok": True,
            "elapsed_seconds": round(time.monotonic() - started, 1),
            "devices": analyzed[:100],
            "count": len(analyzed[:100]),
            "airpods_candidates": sum(1 for device in analyzed if device["candidate"]),
        }
    finally:
        _SCAN_LOCK.release()
