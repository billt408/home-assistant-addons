"""Self-contained ESPHome YAML Compiler & USB/OTA Flasher for Yard Soil Monitor."""

from __future__ import annotations

import asyncio
import base64
from collections import deque
from dataclasses import dataclass, field
import logging
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Optional
from uuid import uuid4

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]

try:
    from serial.tools import list_ports as serial_list_ports
except ImportError:  # pragma: no cover
    serial_list_ports = None  # type: ignore[assignment]

from lib.soilmonitor import config as _cfg

REDACTED_SENTINEL = "<REDACTED>"
MAX_YAML_BYTES = 512 * 1024
MAX_JOB_LOG_LINES = 2000

_YAML_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.ya?ml$")
_SECRET_TAG_RE = re.compile(r"!secret\s+([A-Za-z0-9_.-]+)")
_YAML_KV_RE = re.compile(r"^(\s*)([A-Za-z0-9_.-]+)\s*:\s*(.*)$")
_TARGET_RE = re.compile(r"^[A-Za-z0-9_./:-]{1,128}$")
_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*(?:\x07|\x1b\\)")
_SECRET_KEY_TOKENS = ("password", "passwd", "secret", "token", "api_key", "apikey", "_key")

_USB_VENDOR_NAMES = {
    0x303A: "Espressif USB-JTAG/Serial (XIAO ESP32-S3/C3)",
    0x10C4: "Silicon Labs CP210x UART Bridge",
    0x1A86: "WCH CH340/CH341 USB-Serial",
    0x0403: "FTDI USB-Serial",
    0x2886: "Seeed Studio USB Device",
}


class EspHomeValidationError(ValueError):
    """Raised when user-provided YAML, filename, secrets, or target is invalid."""


def _esphome_dir() -> Path:
    d = _cfg.DATA_DIR / "esphome"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _secrets_path() -> Path:
    return _esphome_dir() / "secrets.yaml"


def _pio_dir() -> Path:
    d = _cfg.DATA_DIR / ".platformio"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _esphome_build_cache_dir() -> Path:
    return _esphome_dir() / ".esphome"


def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    stack: list[Path] = [path]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        else:
                            total += int(entry.stat(follow_symlinks=False).st_size)
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def format_bytes(num_bytes: int) -> str:
    val = float(max(0, int(num_bytes)))
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024.0 or unit == "GB":
            return f"{int(val)} B" if unit == "B" else f"{val:.1f} {unit}"
        val /= 1024.0
    return "0 B"


def _clear_directory_contents(directory: Path) -> None:
    if not directory.exists():
        return
    for child in list(directory.iterdir()):
        try:
            if child.is_symlink() or child.is_file():
                child.unlink(missing_ok=True)
            elif child.is_dir():
                shutil.rmtree(child, ignore_errors=False)
        except FileNotFoundError:
            continue


def get_cache_stats() -> dict[str, Any]:
    build_dir = _esphome_build_cache_dir()
    pio_dir = _pio_dir()
    build_bytes = _dir_size_bytes(build_dir)
    pio_bytes = _dir_size_bytes(pio_dir)
    nodes: list[dict[str, Any]] = []
    build_nodes_root = build_dir / "build"
    if build_nodes_root.is_dir():
        for entry in sorted(build_nodes_root.iterdir()):
            if entry.is_dir():
                sz = _dir_size_bytes(entry)
                nodes.append({
                    "name": entry.name,
                    "bytes": sz,
                    "human": format_bytes(sz),
                })
        nodes.sort(key=lambda x: x["bytes"], reverse=True)
    return {
        "build_cache_dir": str(build_dir),
        "build_cache_bytes": build_bytes,
        "build_cache_human": format_bytes(build_bytes),
        "build_nodes": nodes,
        "platformio_dir": str(pio_dir),
        "platformio_bytes": pio_bytes,
        "platformio_human": format_bytes(pio_bytes),
        "total_bytes": build_bytes + pio_bytes,
        "total_human": format_bytes(build_bytes + pio_bytes),
    }


def _is_secret_key(key_name: str) -> bool:
    kl = str(key_name or "").strip().lower()
    return any(tok in kl for tok in _SECRET_KEY_TOKENS)


def _split_yaml_value_and_comment(raw_rest: str) -> tuple[str, str]:
    in_q: Optional[str] = None
    for idx, ch in enumerate(raw_rest):
        if ch in ('"', "'"):
            if in_q is None:
                in_q = ch
            elif in_q == ch:
                in_q = None
        elif ch == "#" and in_q is None and (idx == 0 or raw_rest[idx - 1].isspace()):
            val_part = raw_rest[:idx].rstrip()
            ws = raw_rest[len(val_part):idx]
            return val_part, ws + raw_rest[idx:]
    return raw_rest.rstrip(), ""


def _unquote_yaml_scalar(val: str) -> str:
    s = val.strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        return s[1:-1]
    return s


def _default_secrets_template() -> str:
    broker = _cfg.MQTT_HOST if _cfg.MQTT_HOST and _cfg.MQTT_HOST != "core-mosquitto" else "homeassistant.local"
    port = int(_cfg.MQTT_PORT or 1883)
    user = _cfg.MQTT_USER or "mqtt_soil"
    mqtt_pw = (_cfg.MQTT_PASSWORD or "").replace('"', '\\"')
    return (
        "# Persistent ESPHome secrets.yaml stored at /data/esphome/secrets.yaml\n"
        "# Sensitive values are masked with <REDACTED> in the UI editor and preserved automatically.\n\n"
        'wifi_ssid: "YOUR_WIFI_SSID"\n'
        'wifi_password: ""\n\n'
        f'mqtt_broker: "{broker}"\n'
        f'mqtt_port: "{port}"\n'
        f'mqtt_username: "{user}"\n'
        f'mqtt_password: "{mqtt_pw}"\n\n'
        'webserver_username: "admin"\n'
        'webserver_password: ""\n'
    )


def ensure_secrets_file() -> Path:
    path = _secrets_path()
    if not path.exists():
        path.write_text(_default_secrets_template(), encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return path


def redact_secrets_yaml_text(raw_text: str) -> tuple[str, int]:
    out: list[str] = []
    redacted_count = 0
    for line in raw_text.splitlines(keepends=True):
        nl = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
        body = line[:-len(nl)] if nl else line
        stripped = body.strip()
        if not stripped or stripped.startswith("#"):
            out.append(line)
            continue
        m = _YAML_KV_RE.match(body)
        if not m or m.group(1):
            out.append(line)
            continue
        indent, key, rest = m.group(1), m.group(2), m.group(3)
        val_raw, comment = _split_yaml_value_and_comment(rest)
        core = _unquote_yaml_scalar(val_raw)
        if _is_secret_key(key) and core:
            redacted_count += 1
            out.append(f'{indent}{key}: "{REDACTED_SENTINEL}"{comment}{nl}')
        else:
            out.append(line)
    return "".join(out), redacted_count


def merge_redacted_secrets_yaml_text(edited_text: str, existing_raw_text: str) -> str:
    existing_vals: dict[str, str] = {}
    for line in existing_raw_text.splitlines():
        st = line.strip()
        if not st or st.startswith("#"):
            continue
        m = _YAML_KV_RE.match(line)
        if not m or m.group(1):
            continue
        key, rest = m.group(2), m.group(3)
        val_raw, _ = _split_yaml_value_and_comment(rest)
        if _is_secret_key(key) and _unquote_yaml_scalar(val_raw):
            existing_vals[key] = val_raw.strip()

    out: list[str] = []
    for line_no, line in enumerate(edited_text.splitlines(keepends=True), start=1):
        nl = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
        body = line[:-len(nl)] if nl else line
        st = body.strip()
        if not st or st.startswith("#"):
            out.append(line)
            continue
        m = _YAML_KV_RE.match(body)
        if not m or m.group(1):
            out.append(line)
            continue
        indent, key, rest = m.group(1), m.group(2), m.group(3)
        val_raw, comment = _split_yaml_value_and_comment(rest)
        if _is_secret_key(key) and _unquote_yaml_scalar(val_raw) == REDACTED_SENTINEL:
            orig = existing_vals.get(key)
            if not orig:
                raise EspHomeValidationError(
                    f"Line {line_no}: key '{key}' is <REDACTED> but no prior secret exists on disk."
                )
            out.append(f"{indent}{key}: {orig}{comment}{nl}")
        else:
            out.append(line)
    return "".join(out)


def validate_yaml_text(raw_text: str, *, label: str = "YAML", require_mapping: bool = True) -> Any:
    if len(raw_text.encode("utf-8")) > MAX_YAML_BYTES:
        raise EspHomeValidationError(f"{label} exceeds 512 KB limit.")
    if not raw_text.strip():
        raise EspHomeValidationError(f"{label} cannot be empty.")
    if yaml is None:
        return {}

    class _SafeSecretLoader(yaml.SafeLoader):
        pass

    def _construct_secret(loader: Any, node: Any) -> str:
        return f"!secret {loader.construct_scalar(node)}"

    _SafeSecretLoader.add_constructor("!secret", _construct_secret)
    try:
        parsed = yaml.load(raw_text, Loader=_SafeSecretLoader)
    except Exception as exc:
        raise EspHomeValidationError(f"Invalid {label} syntax: {exc}") from exc
    if require_mapping and not isinstance(parsed, dict):
        raise EspHomeValidationError(f"{label} must define top-level key/value sections.")
    return parsed


def extract_secret_refs(device_yaml_text: str) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for m in _SECRET_TAG_RE.finditer(device_yaml_text or ""):
        key = m.group(1).strip()
        if key and key not in seen:
            seen.add(key)
            ordered.append(key)
    return ordered


def _parse_secret_keys_present(secrets_text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for line in secrets_text.splitlines():
        st = line.strip()
        if not st or st.startswith("#"):
            continue
        m = _YAML_KV_RE.match(line)
        if not m or m.group(1):
            continue
        val_raw, _ = _split_yaml_value_and_comment(m.group(3))
        found[m.group(2)] = _unquote_yaml_scalar(val_raw)
    return found


def auto_seed_missing_secrets(secrets_text: str, device_yaml_text: str) -> tuple[str, list[str]]:
    """Populate missing !secret keys required by device_yaml_text safely."""
    needed = extract_secret_refs(device_yaml_text)
    present = _parse_secret_keys_present(secrets_text)
    additions: list[str] = []
    added_keys: list[str] = []

    for key in needed:
        if key in present and present[key] != "":
            continue
        if key in present and present[key] == "":
            # Only auto-fill empty MQTT/webserver/node keys when absent or empty and safe
            pass
        kl = key.lower()
        gen_val: Optional[str] = None
        if kl.endswith("_api_key") or kl == "api_encryption_key":
            gen_val = base64.b64encode(os.urandom(32)).decode("ascii")
        elif kl.endswith("_ota_password") or kl == "ota_password":
            gen_val = secrets.token_hex(12)
        elif kl == "webserver_username" and key not in present:
            gen_val = "admin"
        elif kl == "webserver_password" and not present.get(key):
            gen_val = secrets.token_urlsafe(12)
        elif kl == "mqtt_broker" and key not in present:
            gen_val = _cfg.MQTT_HOST if _cfg.MQTT_HOST and _cfg.MQTT_HOST != "core-mosquitto" else "homeassistant.local"
        elif kl == "mqtt_port" and key not in present:
            gen_val = str(int(_cfg.MQTT_PORT or 1883))
        elif kl == "mqtt_username" and key not in present:
            gen_val = _cfg.MQTT_USER or "mqtt_soil"
        elif kl == "mqtt_password" and not present.get(key) and _cfg.MQTT_PASSWORD:
            gen_val = (_cfg.MQTT_PASSWORD or "").replace('"', '\\"')

        if gen_val is not None:
            if key in present:
                # Replace blank line cleanly
                lines = secrets_text.splitlines(keepends=True)
                new_lines: list[str] = []
                replaced = False
                for line in lines:
                    m = _YAML_KV_RE.match(line.rstrip("\r\n"))
                    if not replaced and m and not m.group(1) and m.group(2) == key:
                        nl = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "\n")
                        new_lines.append(f'{key}: "{gen_val}"{nl}')
                        replaced = True
                    else:
                        new_lines.append(line)
                secrets_text = "".join(new_lines)
            else:
                additions.append(f'{key}: "{gen_val}"\n')
            added_keys.append(key)

    if additions:
        if secrets_text and not secrets_text.endswith("\n"):
            secrets_text += "\n"
        secrets_text += "\n# Auto-generated keys for device YAML\n" + "".join(additions)
    return secrets_text, added_keys


def _atomic_write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        try:
            os.chmod(tmp_name, mode)
        except OSError:
            pass
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


_SECRETS_LOCK = threading.Lock()


def read_redacted_secrets() -> dict[str, Any]:
    path = ensure_secrets_file()
    with _SECRETS_LOCK:
        raw_text = path.read_text(encoding="utf-8-sig")
    redacted, count = redact_secrets_yaml_text(raw_text)
    keys = _parse_secret_keys_present(raw_text)
    missing_wifi = [k for k in ("wifi_ssid", "wifi_password") if not keys.get(k) or keys.get(k) == "YOUR_WIFI_SSID"]
    return {
        "path": str(path),
        "content": redacted,
        "redacted_count": count,
        "missing_wifi": missing_wifi,
    }


def save_secrets_yaml(edited_text: str) -> dict[str, Any]:
    path = ensure_secrets_file()
    with _SECRETS_LOCK:
        existing = path.read_text(encoding="utf-8-sig") if path.exists() else ""
        merged = merge_redacted_secrets_yaml_text(edited_text, existing)
        validate_yaml_text(merged, label="secrets.yaml", require_mapping=True)
        _atomic_write(path, merged, mode=0o600)
    return read_redacted_secrets()


def sanitize_device_filename(raw_name: str) -> str:
    clean = Path(str(raw_name or "").strip()).name
    if clean and not clean.endswith((".yaml", ".yml")):
        clean = f"{clean}.yaml"
    if not clean or clean.lower() == "secrets.yaml" or not _YAML_FILENAME_RE.match(clean):
        raise EspHomeValidationError(
            "Filename must be 1-64 chars (letters, numbers, '.', '_', '-') ending in .yaml and cannot be secrets.yaml."
        )
    return clean


def list_saved_device_yamls() -> list[dict[str, Any]]:
    base = _esphome_dir()
    items: list[dict[str, Any]] = []
    for p in sorted(base.glob("*.y*ml"), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.name.lower() == "secrets.yaml":
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
            stat = p.stat()
            items.append(
                {
                    "filename": p.name,
                    "updated_ts": int(stat.st_mtime),
                    "size_bytes": int(stat.st_size),
                    "content": text,
                }
            )
        except OSError:
            continue
    return items


def list_usb_ports() -> list[dict[str, Any]]:
    """Detect attached ESP32 USB-Serial / USB-JTAG ports on Pi 4B / Linux."""
    ports: list[dict[str, Any]] = []
    seen_devs: set[str] = set()

    if serial_list_ports is not None:
        try:
            for info in serial_list_ports.comports():
                dev = str(getattr(info, "device", "") or "")
                if not dev or dev in seen_devs:
                    continue
                if not (
                    "/ttyACM" in dev
                    or "/ttyUSB" in dev
                    or getattr(info, "vid", None) is not None
                ):
                    continue
                seen_devs.add(dev)
                vid = getattr(info, "vid", None)
                pid = getattr(info, "pid", None)
                vid_label = _USB_VENDOR_NAMES.get(vid, "") if vid is not None else ""
                desc = vid_label or str(getattr(info, "description", "") or getattr(info, "product", "") or "USB Serial")
                vid_hex = f"{vid:04x}" if isinstance(vid, int) else None
                pid_hex = f"{pid:04x}" if isinstance(pid, int) else None
                ports.append(
                    {
                        "port": dev,
                        "label": f"{desc} ({dev})",
                        "description": desc,
                        "vid": vid_hex,
                        "pid": pid_hex,
                        "serial_number": getattr(info, "serial_number", None),
                    }
                )
        except Exception as exc:
            logging.debug("PYSERIAL_PORT_SCAN_WARN detail=%s", exc)

    for pattern in ("/dev/ttyACM*", "/dev/ttyUSB*"):
        for match in sorted(Path("/dev").glob(pattern.removeprefix("/dev/"))):
            dev_str = str(match)
            if dev_str in seen_devs:
                continue
            seen_devs.add(dev_str)
            ports.append(
                {
                    "port": dev_str,
                    "label": f"USB Serial Device ({dev_str})",
                    "description": "USB Serial Device",
                    "vid": None,
                    "pid": None,
                    "serial_number": None,
                }
            )
    return ports


def get_builtin_presets() -> list[dict[str, str]]:
    prefix = _cfg.MQTT_TOPIC_PREFIX or "tumi"
    tz_name = _cfg.DISPLAY_TZ_NAME or "America/Los_Angeles"
    s3_moisture_yaml = f"""# Bare Seeed Studio XIAO ESP32-S3 Soil Moisture Node (Deep Sleep)
substitutions:
  device_name: moisture4
  sleep_minutes: "30"
  dry_voltage: "2.45"
  wet_voltage: "1.05"
  battery_divider_installed: "false"  # Set "true" if 2x100kOhm LiPo divider wired to GPIO2 (A1)

esphome:
  name: "${{device_name}}"
  friendly_name: "${{device_name}}"
  compile_process_limit: 1
  on_boot:
    priority: -100
    then:
      - delay: 500ms

esp32:
  board: seeed_xiao_esp32s3
  framework:
    type: arduino

psram:
  mode: octal
  speed: 80MHz

logger:
  level: INFO

api:
  encryption:
    key: !secret moisture4_api_key

ota:
  - platform: esphome
    password: !secret moisture4_ota_password

wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
  ap:
    ssid: "${{device_name}} Fallback Hotspot"
    password: "CRzHPuZroO4P"

captive_portal:

web_server:
  port: 80
  auth:
    username: !secret webserver_username
    password: !secret webserver_password

mqtt:
  broker: !secret mqtt_broker
  port: !secret mqtt_port
  username: !secret mqtt_username
  password: !secret mqtt_password
  on_message:
    - topic: "{prefix}/${{device_name}}/rssi_request"
      then:
        - component.update: wifi_rssi_dbm
        - mqtt.publish_json:
            topic: "{prefix}/${{device_name}}/signal"
            payload: |-
              root["device_id"] = "${{device_name}}";
              root["chip"] = "XIAO ESP32-S3";
              root["rssi_dbm"] = (int) round(id(wifi_rssi_dbm).state);
              root["source"] = "on_demand";

sensor:
  - platform: wifi_signal
    name: "WiFi Signal"
    id: wifi_rssi_dbm
    update_interval: 15s

  - platform: adc
    pin: GPIO1
    name: "Soil Moisture Voltage"
    id: soil_voltage_v
    attenuation: 12db
    samples: 16
    update_interval: 10s
    on_value:
      then:
        - mqtt.publish_json:
            topic: "{prefix}/${{device_name}}/moisture"
            payload: |-
              root["device_id"] = "${{device_name}}";
              root["chip"] = "XIAO ESP32-S3";
              root["voltage"] = roundf(x * 1000.0f) / 1000.0f;
              root["source"] = "esphome";
              if (!isnan(id(wifi_rssi_dbm).state)) {{
                root["rssi_dbm"] = (int) round(id(wifi_rssi_dbm).state);
              }}
"""

    c3_moisture_yaml = f"""# Bare Seeed Studio XIAO ESP32-C3 Soil Moisture Node (RISC-V)
substitutions:
  device_name: c3-moisture4
  sleep_minutes: "30"

esphome:
  name: "${{device_name}}"
  friendly_name: "${{device_name}}"
  compile_process_limit: 1

esp32:
  board: seeed_xiao_esp32c3
  framework:
    type: arduino

logger:
  level: INFO

api:
  encryption:
    key: !secret c3_moisture4_api_key

ota:
  - platform: esphome
    password: !secret c3_moisture4_ota_password

wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
  ap:
    ssid: "${{device_name}} Fallback Hotspot"
    password: "CRzHPuZroO4P"

captive_portal:

web_server:
  port: 80
  auth:
    username: !secret webserver_username
    password: !secret webserver_password

mqtt:
  broker: !secret mqtt_broker
  port: !secret mqtt_port
  username: !secret mqtt_username
  password: !secret mqtt_password
  on_message:
    - topic: "{prefix}/${{device_name}}/rssi_request"
      then:
        - component.update: wifi_rssi_dbm
        - mqtt.publish_json:
            topic: "{prefix}/${{device_name}}/signal"
            payload: |-
              root["device_id"] = "${{device_name}}";
              root["chip"] = "XIAO ESP32-C3";
              root["rssi_dbm"] = (int) round(id(wifi_rssi_dbm).state);
              root["source"] = "on_demand";

sensor:
  - platform: wifi_signal
    name: "WiFi Signal"
    id: wifi_rssi_dbm
    update_interval: 15s

  - platform: adc
    pin: GPIO3
    name: "Soil Moisture Voltage"
    id: soil_voltage_v
    attenuation: 12db
    samples: 16
    update_interval: 10s
    on_value:
      then:
        - mqtt.publish_json:
            topic: "{prefix}/${{device_name}}/moisture"
            payload: |-
              root["device_id"] = "${{device_name}}";
              root["chip"] = "XIAO ESP32-C3";
              root["voltage"] = roundf(x * 1000.0f) / 1000.0f;
              root["source"] = "esphome";
              if (!isnan(id(wifi_rssi_dbm).state)) {{
                root["rssi_dbm"] = (int) round(id(wifi_rssi_dbm).state);
              }}
"""

    device1_yaml = f"""# device1 — XIAO ESP32-S3 + Grove Base + AHT20 + Capacitive Soil + PIR
substitutions:
  device_name: device1

time:
  - platform: sntp
    id: sntp_time
    timezone: {tz_name}

esphome:
  name: "${{device_name}}"
  friendly_name: "${{device_name}}"
  compile_process_limit: 1

esp32:
  board: esp32-s3-devkitc-1
  framework:
    type: arduino

psram:
  mode: octal
  speed: 80MHz

logger:
  level: INFO

i2c:
  id: bus_a
  sda: GPIO5
  scl: GPIO6
  scan: true
  frequency: 100kHz

api:
  encryption:
    key: !secret device1_api_key

ota:
  - platform: esphome
    password: !secret device1_ota_password

wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
  ap:
    ssid: "${{device_name}} Fallback Hotspot"
    password: "CRzHPuZroO4P"

captive_portal:

web_server:
  port: 80
  auth:
    username: !secret webserver_username
    password: !secret webserver_password

mqtt:
  broker: !secret mqtt_broker
  port: !secret mqtt_port
  username: !secret mqtt_username
  password: !secret mqtt_password
  on_message:
    - topic: "{prefix}/${{device_name}}/rssi_request"
      then:
        - component.update: wifi_rssi_dbm
        - mqtt.publish_json:
            topic: "{prefix}/${{device_name}}/signal"
            payload: |-
              root["device_id"] = "${{device_name}}";
              root["chip"] = "XIAO ESP32-S3";
              root["rssi_dbm"] = (int) round(id(wifi_rssi_dbm).state);
              root["source"] = "on_demand";

sensor:
  - platform: wifi_signal
    name: "WiFi Signal"
    id: wifi_rssi_dbm
    update_interval: 15s

  - platform: adc
    pin: GPIO8
    name: "Soil Moisture Voltage"
    id: soil_voltage_v
    attenuation: 12db
    samples: 16
    update_interval: 15s
    on_value:
      then:
        - mqtt.publish_json:
            topic: "{prefix}/${{device_name}}/moisture"
            payload: |-
              root["device_id"] = "${{device_name}}";
              root["chip"] = "XIAO ESP32-S3";
              root["voltage"] = roundf(x * 1000.0f) / 1000.0f;
              root["source"] = "esphome";
              if (!isnan(id(wifi_rssi_dbm).state)) {{
                root["rssi_dbm"] = (int) round(id(wifi_rssi_dbm).state);
              }}
"""

    return [
        {
            "id": "moisture_s3",
            "label": "XIAO ESP32-S3 Soil Node (Default)",
            "filename": "moisture4.yaml",
            "content": s3_moisture_yaml,
        },
        {
            "id": "moisture_c3",
            "label": "XIAO ESP32-C3 Soil Node (RISC-V)",
            "filename": "c3-moisture4.yaml",
            "content": c3_moisture_yaml,
        },
        {
            "id": "device1_s3",
            "label": "device1 (XIAO ESP32-S3 + Grove Base)",
            "filename": "device1.yaml",
            "content": device1_yaml,
        },
    ]


@dataclass
class BuildFlashJob:
    job_id: str
    mode: str
    filename: str
    target_device: str
    status: str = "running"  # running | ok | error | cancelled
    phase: str = "preparing"  # preparing | compiling | uploading | done | error | cancelled
    started_ts: float = field(default_factory=time.time)
    finished_ts: Optional[float] = None
    exit_code: Optional[int] = None
    error: Optional[str] = None
    seeded_secrets: list[str] = field(default_factory=list)
    logs: deque[str] = field(default_factory=lambda: deque(maxlen=MAX_JOB_LOG_LINES))
    process: Optional[asyncio.subprocess.Process] = field(default=None, repr=False)

    def to_dict(self) -> dict[str, Any]:
        end = self.finished_ts if self.finished_ts is not None else time.time()
        return {
            "job_id": self.job_id,
            "mode": self.mode,
            "filename": self.filename,
            "target_device": self.target_device,
            "status": self.status,
            "phase": self.phase,
            "started_ts": int(self.started_ts),
            "finished_ts": int(self.finished_ts) if self.finished_ts is not None else None,
            "elapsed_s": round(max(0.0, end - self.started_ts), 1),
            "exit_code": self.exit_code,
            "error": self.error,
            "seeded_secrets": list(self.seeded_secrets),
            "logs": list(self.logs),
        }


class EspHomeFlasherManager:
    """Manages persistent ESPHome YAML configs and async compile/flash subprocess jobs."""

    def __init__(self) -> None:
        self._jobs: dict[str, BuildFlashJob] = {}
        self._active_job_id: Optional[str] = None
        self._esphome_ver_cache: Optional[str] = None

    @staticmethod
    def find_esphome_bin() -> Optional[str]:
        for fixed in ("/opt/esphome-venv/bin/esphome", "/usr/local/bin/esphome"):
            p = Path(fixed)
            if p.is_file() and os.access(p, os.X_OK):
                return str(p)
        cand = Path(sys.executable).with_name("esphome")
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
        return shutil.which("esphome")

    def esphome_version(self) -> Optional[str]:
        if self._esphome_ver_cache is not None:
            return self._esphome_ver_cache or None
        esphome_bin = self.find_esphome_bin()
        if esphome_bin:
            try:
                out = subprocess.check_output(
                    [esphome_bin, "version"],
                    stderr=subprocess.STDOUT,
                    text=True,
                    timeout=8,
                ).strip()
                m = re.search(r"Version:\s*([^\s]+)", out, re.IGNORECASE)
                ver = m.group(1) if m else (out.splitlines()[-1].strip() if out else "")
                if ver:
                    self._esphome_ver_cache = ver
                    return ver
            except Exception:
                pass
        try:
            import esphome.const as _eh_const  # type: ignore

            ver = str(getattr(_eh_const, "__version__", "") or "")
            self._esphome_ver_cache = ver
            return ver or None
        except Exception:
            self._esphome_ver_cache = ""
            return None

    def state_snapshot(self) -> dict[str, Any]:
        esphome_bin = self.find_esphome_bin()
        active = self._jobs.get(self._active_job_id) if self._active_job_id else None
        if active is None and self._jobs:
            latest_id = max(self._jobs, key=lambda jid: self._jobs[jid].started_ts)
            active = self._jobs[latest_id]
        return {
            "esphome_available": bool(esphome_bin),
            "esphome_bin": esphome_bin,
            "esphome_version": self.esphome_version(),
            "esphome_dir": str(_esphome_dir()),
            "platformio_dir": str(_pio_dir()),
            "cache": get_cache_stats(),
            "usb_ports": list_usb_ports(),
            "secrets": read_redacted_secrets(),
            "devices": list_saved_device_yamls(),
            "presets": get_builtin_presets(),
            "active_job": active.to_dict() if active else None,
        }

    def clean_cache(self, scope: str = "build", node_name: Optional[str] = None) -> dict[str, Any]:
        if self._active_job_id:
            cur = self._jobs.get(self._active_job_id)
            if cur is not None and cur.status == "running":
                raise RuntimeError(
                    "Cannot clean ESPHome cache while a build/flash job is running. Cancel the active job first."
                )

        clean_scope = str(scope or "build").strip().lower()
        if clean_scope not in ("build", "toolchains", "all"):
            raise EspHomeValidationError("scope must be 'build', 'toolchains', or 'all'.")

        before = get_cache_stats()
        removed: list[str] = []

        if clean_scope in ("build", "all"):
            build_cache = _esphome_build_cache_dir()
            clean_node = str(node_name or "").strip()
            if clean_node and clean_scope == "build":
                if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", clean_node):
                    raise EspHomeValidationError("Invalid node cache name.")
                nodes_root = (build_cache / "build").resolve()
                target = (nodes_root / clean_node).resolve()
                if target.parent != nodes_root:
                    raise EspHomeValidationError("Invalid node cache path.")
                if target.is_dir():
                    shutil.rmtree(target)
                    removed.append(str(target))
            elif build_cache.exists():
                shutil.rmtree(build_cache)
                removed.append(str(build_cache))

        if clean_scope in ("toolchains", "all"):
            pio_dir = _pio_dir()
            _clear_directory_contents(pio_dir)
            removed.append(str(pio_dir))

        after = get_cache_stats()
        freed_bytes = max(0, int(before["total_bytes"]) - int(after["total_bytes"]))
        return {
            "scope": clean_scope,
            "freed_bytes": freed_bytes,
            "freed_human": format_bytes(freed_bytes),
            "removed": removed,
            "cache": after,
        }

    def get_job(self, job_id: str) -> Optional[dict[str, Any]]:
        job = self._jobs.get(str(job_id or "").strip())
        return job.to_dict() if job else None

    async def cancel_job(self, job_id: str) -> bool:
        job = self._jobs.get(str(job_id or "").strip())
        if job is None or job.status != "running":
            return False
        job.status = "cancelled"
        job.phase = "cancelled"
        job.error = "Cancelled by user."
        proc = job.process
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
            except ProcessLookupError:
                pass
        return True

    async def start_job(
        self,
        *,
        mode: str,
        filename: str,
        device_yaml: str,
        secrets_yaml: Optional[str] = None,
        target_device: str = "",
        auto_fill_secrets: bool = True,
    ) -> dict[str, Any]:
        if self._active_job_id:
            cur = self._jobs.get(self._active_job_id)
            if cur is not None and cur.status == "running":
                raise RuntimeError(
                    f"Another ESPHome build/flash job ({cur.job_id}) is already running."
                )

        esphome_bin = self.find_esphome_bin()
        if not esphome_bin:
            raise RuntimeError(
                "esphome CLI is not installed in this runtime (install esphome>=2024.12.0 or rebuild the container)."
            )

        clean_mode = str(mode or "compile_and_flash").strip().lower()
        if clean_mode not in ("compile_and_flash", "compile_only", "upload_only"):
            raise EspHomeValidationError("mode must be compile_and_flash, compile_only, or upload_only")

        clean_file = sanitize_device_filename(filename)
        validate_yaml_text(device_yaml, label=clean_file, require_mapping=True)

        target = str(target_device or "").strip()
        if clean_mode in ("compile_and_flash", "upload_only"):
            if not target or not _TARGET_RE.match(target):
                raise EspHomeValidationError(
                    "Select a USB serial port (e.g. /dev/ttyACM0) or enter an OTA hostname/IP (e.g. device1.local)."
                )
            if target.startswith("/dev/") and not Path(target).exists():
                raise EspHomeValidationError(
                    f"USB device {target} was not found. Replug the XIAO board (or hold BOOT -> tap RESET -> release BOOT) and Rescan USB."
                )

        # Save secrets.yaml (preserving <REDACTED> + optionally auto-seeding missing keys)
        sec_path = ensure_secrets_file()
        seeded_keys: list[str] = []
        with _SECRETS_LOCK:
            existing_sec = sec_path.read_text(encoding="utf-8-sig") if sec_path.exists() else ""
            if secrets_yaml is not None and secrets_yaml.strip():
                merged_sec = merge_redacted_secrets_yaml_text(secrets_yaml, existing_sec)
            else:
                merged_sec = existing_sec
            if auto_fill_secrets:
                merged_sec, seeded_keys = auto_seed_missing_secrets(merged_sec, device_yaml)
            validate_yaml_text(merged_sec, label="secrets.yaml", require_mapping=True)
            _atomic_write(sec_path, merged_sec, mode=0o600)

        # Save device YAML
        dev_path = _esphome_dir() / clean_file
        normalized_dev_yaml = device_yaml.replace("\r\n", "\n")
        if not normalized_dev_yaml.endswith("\n"):
            normalized_dev_yaml += "\n"
        _atomic_write(dev_path, normalized_dev_yaml, mode=0o644)

        job_id = uuid4().hex[:10]
        job = BuildFlashJob(
            job_id=job_id,
            mode=clean_mode,
            filename=clean_file,
            target_device=target or "(compile only)",
            seeded_secrets=seeded_keys,
        )
        if seeded_keys:
            job.logs.append(f"[soilmonitor] Auto-generated secrets in {sec_path}: {', '.join(seeded_keys)}")
        job.logs.append(f"[soilmonitor] Saved {dev_path} ({len(normalized_dev_yaml.splitlines())} lines)")

        if clean_mode == "compile_only":
            cmd = [esphome_bin, "compile", str(dev_path)]
        elif clean_mode == "upload_only":
            cmd = [esphome_bin, "upload", str(dev_path), "--device", target]
        else:
            cmd = [esphome_bin, "run", "--no-logs", str(dev_path), "--device", target]

        self._jobs[job_id] = job
        self._active_job_id = job_id
        # Keep history bounded
        if len(self._jobs) > 12:
            oldest = sorted(self._jobs, key=lambda k: self._jobs[k].started_ts)[0]
            if oldest != self._active_job_id:
                self._jobs.pop(oldest, None)

        asyncio.create_task(self._run_subprocess_job(job, cmd))
        return job.to_dict()

    async def _run_subprocess_job(self, job: BuildFlashJob, cmd: list[str]) -> None:
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env["NO_COLOR"] = "1"
        env["TERM"] = "dumb"
        env["PLATFORMIO_CORE_DIR"] = str(_pio_dir())
        env["ESPHOME_DATA_DIR"] = str(_esphome_dir())
        # Prevent OOM killer terminating cc1plus on low-RAM Pi 4B hosts
        env.setdefault("ESPHOME_DEFAULT_COMPILE_PROCESS_LIMIT", "1")
        env.setdefault("MAKEFLAGS", "-j1")
        env.setdefault("CMAKE_BUILD_PARALLEL_LEVEL", "1")
        if Path("/opt/esphome-venv/bin").is_dir():
            env["PATH"] = f"/opt/esphome-venv/bin:{env.get('PATH', '')}"

        job.logs.append(
            f"[soilmonitor] Compiler limit: {env['ESPHOME_DEFAULT_COMPILE_PROCESS_LIMIT']} process(es) (low-RAM Pi OOM protection)"
        )
        job.logs.append(f"[soilmonitor] $ {' '.join(cmd)}")
        job.phase = "uploading" if job.mode == "upload_only" else "compiling"
        saw_oom = False
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=str(_esphome_dir()),
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            job.process = proc
            assert proc.stdout is not None
            while True:
                raw_line = await proc.stdout.readline()
                if not raw_line:
                    break
                text = _ANSI_ESCAPE_RE.sub(
                    "", raw_line.decode("utf-8", errors="replace")
                ).rstrip("\r\n")
                if not text:
                    continue
                job.logs.append(text)
                low = text.lower()
                if (
                    "killed signal terminated program" in low
                    or "out of memory" in low
                    or "cannot allocate memory" in low
                ):
                    saw_oom = True
                if "uploading" in low or "connecting..." in low or "writing at 0x" in low:
                    job.phase = "uploading"
                elif "compiling" in low or "linking" in low:
                    if job.phase == "preparing":
                        job.phase = "compiling"

            rc = await proc.wait()
            job.exit_code = int(rc)
            job.finished_ts = time.time()
            if job.status == "cancelled":
                job.phase = "cancelled"
            elif rc == 0:
                job.status = "ok"
                job.phase = "done"
                job.logs.append(f"[soilmonitor] Finished successfully in {job.to_dict()['elapsed_s']}s.")
            else:
                job.status = "error"
                job.phase = "error"
                if saw_oom:
                    job.error = (
                        "Linux OOM killer terminated compiler (cc1plus ran out of RAM). "
                        "Single-process limit (compile_process_limit: 1) is enabled for retries; close heavy add-ons or add host swap if it persists."
                    )
                else:
                    job.error = f"esphome exited with status {rc}"
                job.logs.append(f"[soilmonitor] FAILED (exit code {rc})")
        except Exception as exc:
            job.status = "error"
            job.phase = "error"
            job.finished_ts = time.time()
            job.error = str(exc)
            job.logs.append(f"[soilmonitor] ERROR: {exc}")
        finally:
            if self._active_job_id == job.job_id:
                self._active_job_id = None
