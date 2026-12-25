"""Self-contained ESPHome YAML Compiler & USB/OTA Flasher for Sensor Monitor."""

from __future__ import annotations

import asyncio
import base64
from collections import deque
from dataclasses import dataclass, field
import difflib
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Optional
import urllib.error
import urllib.request
from uuid import uuid4

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]

try:
    import serial as pyserial  # type: ignore
    from serial.tools import list_ports as serial_list_ports
except ImportError:  # pragma: no cover
    pyserial = None  # type: ignore[assignment]
    serial_list_ports = None  # type: ignore[assignment]

try:
    import paramiko
except ImportError:  # pragma: no cover
    paramiko = None  # type: ignore[assignment]

from lib.soilmonitor import config as _cfg
from lib.soilmonitor import parms_watcher as _pw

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


def _esphome_addon_build_dir() -> Path:
    return _cfg.DATA_DIR / "build"


def _local_bins_dir() -> Path:
    d = _esphome_dir() / "bins"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _known_hosts_path() -> Path:
    return _esphome_dir() / "known_hosts"


def _known_macs_path() -> Path:
    return _esphome_dir() / "device_macs.json"


_MAC_REGISTRY_LOCK = threading.Lock()


def _normalize_mac(mac: str) -> str:
    hex_chars = re.sub(r"[^0-9a-fA-F]", "", str(mac or "")).lower()
    if len(hex_chars) != 12:
        return ""
    return ":".join(hex_chars[i : i + 2] for i in range(0, 12, 2))


def _load_known_macs() -> dict[str, dict[str, Any]]:
    path = _known_macs_path()
    with _MAC_REGISTRY_LOCK:
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}


def _record_known_mac(
    mac: str,
    node_name: str,
    *,
    chip: str = "",
    firmware_version: str = "",
    via: str = "flash",
) -> None:
    norm = _normalize_mac(mac)
    clean_name = str(node_name or "").strip()
    if not norm or not clean_name:
        return
    path = _known_macs_path()
    with _MAC_REGISTRY_LOCK:
        cur: dict[str, Any] = {}
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8", errors="replace"))
                if isinstance(loaded, dict):
                    cur = loaded
            except Exception:
                cur = {}
        cur[norm] = {
            "node_name": clean_name,
            "chip": str(chip or "").strip(),
            "firmware_version": str(firmware_version or "").strip(),
            "via": str(via or "flash"),
            "updated_ts": int(time.time()),
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(cur, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            logging.debug("SAVE_KNOWN_MAC_WARN detail=%s", exc)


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
    dot_esphome = _esphome_build_cache_dir()
    addon_build = _esphome_addon_build_dir()
    bins_dir = _local_bins_dir()
    pio_dir = _pio_dir()

    dot_bytes = _dir_size_bytes(dot_esphome)
    addon_bytes = _dir_size_bytes(addon_build)
    bins_bytes = _dir_size_bytes(bins_dir)
    build_bytes = dot_bytes + addon_bytes + bins_bytes
    pio_bytes = _dir_size_bytes(pio_dir)

    node_sizes: dict[str, int] = {}
    for root in (addon_build, dot_esphome / "build", bins_dir):
        if root.is_dir():
            for entry in sorted(root.iterdir()):
                if entry.is_dir():
                    sz = _dir_size_bytes(entry)
                    node_sizes[entry.name] = node_sizes.get(entry.name, 0) + sz

    nodes = [
        {"name": name, "bytes": sz, "human": format_bytes(sz)}
        for name, sz in sorted(node_sizes.items(), key=lambda kv: kv[1], reverse=True)
    ]
    return {
        "build_cache_dir": f"{addon_build} + {dot_esphome}",
        "build_cache_bytes": build_bytes,
        "build_cache_human": format_bytes(build_bytes),
        "build_nodes": nodes,
        "platformio_dir": str(pio_dir),
        "platformio_bytes": pio_bytes,
        "platformio_human": format_bytes(pio_bytes),
        "total_bytes": build_bytes + pio_bytes,
        "total_human": format_bytes(build_bytes + pio_bytes),
    }


def extract_yaml_node_name(device_yaml: str, fallback_filename: str = "node.yaml") -> str:
    text = str(device_yaml or "")
    m = re.search(r"^[ \t]*device_name[ \t]*:[ \t]*[\"']?([A-Za-z0-9._-]+)[\"']?", text, re.MULTILINE)
    if m and m.group(1):
        return m.group(1).strip()
    em = re.search(
        r"^esphome:\s*(?:\r?\n[ \t]+[^\r\n]*)*?\r?\n[ \t]+name:[ \t]*[\"']?([A-Za-z0-9._-]+)[\"']?",
        text,
        re.MULTILINE,
    )
    if em and em.group(1) and "${" not in em.group(1):
        return em.group(1).strip()
    stem = Path(str(fallback_filename or "node.yaml")).stem.strip()
    return re.sub(r"[^A-Za-z0-9._-]", "_", stem) or "node"


def extract_yaml_firmware_version(device_yaml: str) -> str:
    text = str(device_yaml or "")
    m = re.search(
        r"^[ \t]*firmware_version[ \t]*:[ \t]*[\"']?([^\"'\r\n#]+)[\"']?",
        text,
        re.MULTILINE,
    )
    return m.group(1).strip() if m and m.group(1) else ""


def _increment_firmware_revision(cur_ver: str) -> str:
    clean = str(cur_ver or "").strip()
    if not clean:
        return f"{_cfg.APP_VERSION}-r1"
    m = re.match(r"^(.*?)-r(\d+)$", clean)
    if m:
        return f"{m.group(1)}-r{int(m.group(2)) + 1}"
    return f"{clean}-r2"


def _upsert_yaml_firmware_substitution(device_yaml: str, fw_ver: str) -> str:
    norm = str(device_yaml or "").replace("\r\n", "\n")
    pat = re.compile(
        r"^([ \t]*firmware_version[ \t]*:[ \t]*)([\"']?[^\"'\r\n#]*[\"']?)([ \t]*(?:#.*)?)$",
        re.MULTILINE,
    )
    if pat.search(norm):
        return pat.sub(lambda m: f'{m.group(1)}"{fw_ver}"{m.group(3)}', norm, count=1)

    lines = norm.splitlines(keepends=True)
    for idx, line in enumerate(lines):
        if re.match(r"^\s*substitutions\s*:\s*(?:#.*)?$", line.rstrip("\r\n")):
            indent = "  "
            for follow in lines[idx + 1 :]:
                if not follow.strip() or follow.lstrip().startswith("#"):
                    continue
                m_ind = re.match(r"^([ \t]+)\S", follow)
                if m_ind:
                    indent = m_ind.group(1)
                break
            lines.insert(idx + 1, f'{indent}firmware_version: "{fw_ver}"\n')
            return "".join(lines)

    insert_at = 0
    while insert_at < len(lines) and (not lines[insert_at].strip() or lines[insert_at].lstrip().startswith("#")):
        insert_at += 1
    lines.insert(insert_at, f'substitutions:\n  firmware_version: "{fw_ver}"\n\n')
    return "".join(lines)


def bump_yaml_firmware_version(new_yaml: str, previous_yaml: Optional[str] = None) -> tuple[str, str, bool]:
    """Ensure YAML carries firmware_version and auto-bump revision whenever YAML content changes."""
    norm_new = str(new_yaml or "").replace("\r\n", "\n")
    if norm_new and not norm_new.endswith("\n"):
        norm_new += "\n"
    cur_ver = extract_yaml_firmware_version(norm_new)

    if previous_yaml is not None:
        norm_prev = str(previous_yaml or "").replace("\r\n", "\n")
        if norm_prev and not norm_prev.endswith("\n"):
            norm_prev += "\n"
        prev_ver = extract_yaml_firmware_version(norm_prev)
        if norm_new.strip() == norm_prev.strip() and cur_ver:
            return norm_new, cur_ver, False
        if cur_ver and prev_ver and cur_ver != prev_ver:
            return norm_new, cur_ver, False
        next_ver = _increment_firmware_revision(cur_ver or prev_ver) if (cur_ver or prev_ver) else f"{_cfg.APP_VERSION}-r1"
        updated = _upsert_yaml_firmware_substitution(norm_new, next_ver)
        if not updated.endswith("\n"):
            updated += "\n"
        return updated, next_ver, True

    if cur_ver:
        return norm_new, cur_ver, False
    init_ver = f"{_cfg.APP_VERSION}-r1"
    updated = _upsert_yaml_firmware_substitution(norm_new, init_ver)
    if not updated.endswith("\n"):
        updated += "\n"
    return updated, init_ver, True


def _prepare_yaml_for_fast_remote(device_yaml: str) -> str:
    """Remove low-RAM Pi compile_process_limit: 1 cap on remote copy so fast build hosts use all cores."""
    out_lines: list[str] = []
    for line in device_yaml.splitlines(keepends=True):
        if re.match(r"^[ \t]+compile_process_limit\s*:\s*1\s*(?:#.*)?$", line.rstrip("\r\n")):
            continue
        out_lines.append(line)
    return "".join(out_lines)


def _find_local_precompiled_bin(node_name: str, *, is_usb: bool) -> Optional[Path]:
    clean_node = re.sub(r"[^A-Za-z0-9._-]", "", str(node_name or "").strip())
    if not clean_node:
        return None
    preferred_names = (
        ("firmware.factory.bin", "firmware.bin")
        if is_usb
        else ("firmware.ota.bin", "firmware.bin")
    )
    search_dirs = [
        _local_bins_dir() / clean_node,
        _esphome_addon_build_dir() / clean_node / ".pioenvs" / clean_node,
        _esphome_build_cache_dir() / "build" / clean_node / ".pioenvs" / clean_node,
    ]
    for sdir in search_dirs:
        if not sdir.is_dir():
            continue
        for fname in preferred_names:
            cand = sdir / fname
            if cand.is_file() and cand.stat().st_size > 0:
                return cand
    return None


def list_cached_bins() -> list[dict[str, Any]]:
    bins_root = _local_bins_dir()
    out: list[dict[str, Any]] = []
    if not bins_root.is_dir():
        return out
    for node_dir in sorted(bins_root.iterdir()):
        if not node_dir.is_dir():
            continue
        fac = node_dir / "firmware.factory.bin"
        ota = node_dir / "firmware.ota.bin"
        fac_ok = fac.is_file() and fac.stat().st_size > 0
        ota_ok = ota.is_file() and ota.stat().st_size > 0
        if not (fac_ok or ota_ok):
            continue
        newest = max(
            fac.stat().st_mtime if fac_ok else 0.0,
            ota.stat().st_mtime if ota_ok else 0.0,
        )
        out.append({
            "node": node_dir.name,
            "factory_bin": str(fac) if fac_ok else None,
            "ota_bin": str(ota) if ota_ok else None,
            "factory_human": format_bytes(fac.stat().st_size) if fac_ok else None,
            "ota_human": format_bytes(ota.stat().st_size) if ota_ok else None,
            "updated_ts": int(newest),
        })
    out.sort(key=lambda x: x["updated_ts"], reverse=True)
    return out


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
        "# Sensitive values are masked with <REDACTED> in the UI editor and preserved automatically.\n"
        "# Each node uses <device>_wifi_ssid, <device>_wifi_password, <device>_api_key, and <device>_ota_password.\n\n"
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

    def _construct_any_tag(loader: Any, tag_suffix: str, node: Any) -> Any:
        if isinstance(node, yaml.ScalarNode):
            return f"!{tag_suffix} {loader.construct_scalar(node)}"
        if isinstance(node, yaml.SequenceNode):
            return loader.construct_sequence(node)
        if isinstance(node, yaml.MappingNode):
            return loader.construct_mapping(node)
        return None

    _SafeSecretLoader.add_constructor("!secret", _construct_secret)
    _SafeSecretLoader.add_multi_constructor("!", _construct_any_tag)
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
        elif kl.endswith("_wifi_ssid"):
            fallback_ssid = (present.get("wifi_ssid") or "").strip()
            gen_val = fallback_ssid if (fallback_ssid and fallback_ssid != "YOUR_WIFI_SSID") else "YOUR_WIFI_SSID"
        elif kl.endswith("_wifi_password"):
            fallback_wpw = present.get("wifi_password") or ""
            gen_val = fallback_wpw.replace('"', '\\"')
        elif kl.endswith("_ap_password") or kl == "ap_password":
            gen_val = secrets.token_urlsafe(12)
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
    per_dev_wifi = sorted(k for k in keys if k.endswith("_wifi_ssid") or k.endswith("_wifi_password"))
    if per_dev_wifi:
        missing_wifi = [k for k in per_dev_wifi if not keys.get(k) or keys.get(k) == "YOUR_WIFI_SSID"]
    else:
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


def extract_yaml_ota_secret_info(device_yaml: str, filename: str = "") -> dict[str, str]:
    """Return {mode: 'secret'|'inline'|'none', secret_key: str, inline_password: str}."""
    node_name = extract_yaml_node_name(device_yaml, filename or "node.yaml") or "node"
    sec_key = re.sub(r"[^a-zA-Z0-9_]", "_", node_name).strip("_") or "node"
    default_key = f"{sec_key}_ota_password"
    m = re.search(
        r"^ota:\s*(?:\n[ \t]+[^\n]*)*?\n[ \t]+password:\s*([^\n#]+)",
        str(device_yaml or "").replace("\r\n", "\n"),
        re.MULTILINE,
    )
    if not m:
        return {"mode": "none", "secret_key": default_key, "inline_password": ""}
    raw_ref = m.group(1).strip()
    sec_m = re.match(r"^!secret\s+([A-Za-z0-9_.-]+)", raw_ref)
    if sec_m:
        return {"mode": "secret", "secret_key": sec_m.group(1).strip(), "inline_password": ""}
    return {"mode": "inline", "secret_key": default_key, "inline_password": _unquote_yaml_scalar(raw_ref)}


def read_raw_secret_value(secret_key: str) -> str:
    """Server-side only: return unmasked value for secret_key from secrets.yaml."""
    clean_key = str(secret_key or "").strip()
    if not clean_key:
        return ""
    path = ensure_secrets_file()
    with _SECRETS_LOCK:
        raw_text = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    keys = _parse_secret_keys_present(raw_text)
    return str(keys.get(clean_key, "") or "")


def update_single_secret_in_file(secret_key: str, new_value: str) -> dict[str, Any]:
    """Server-side only: atomically update or append one key in /data/esphome/secrets.yaml."""
    clean_key = str(secret_key or "").strip()
    if not clean_key or not re.fullmatch(r"[A-Za-z0-9_.-]+", clean_key):
        raise EspHomeValidationError("Invalid secrets.yaml key name.")
    escaped_val = str(new_value or "").replace("\\", "\\\\").replace('"', '\\"')
    path = ensure_secrets_file()
    with _SECRETS_LOCK:
        existing = path.read_text(encoding="utf-8-sig") if path.exists() else ""
        lines = existing.splitlines(keepends=True)
        out_lines: list[str] = []
        replaced = False
        for line in lines:
            m = _YAML_KV_RE.match(line.rstrip("\r\n"))
            if not replaced and m and not m.group(1) and m.group(2) == clean_key:
                nl = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "\n")
                out_lines.append(f'{clean_key}: "{escaped_val}"{nl}')
                replaced = True
            else:
                out_lines.append(line)
        if not replaced:
            if out_lines and not out_lines[-1].endswith("\n"):
                out_lines[-1] += "\n"
            out_lines.append(f'{clean_key}: "{escaped_val}"\n')
        merged = "".join(out_lines)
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


def _parse_semver_tuple(ver_str: str) -> Optional[tuple[int, int, int, int]]:
    clean = str(ver_str or "").strip()
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)(?:-r(\d+))?", clean)
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4) or 0))


def _is_fw_behind_package(saved_fw: str) -> bool:
    pkg_t = _parse_semver_tuple(f"{_cfg.APP_VERSION}-r1")
    sav_t = _parse_semver_tuple(saved_fw)
    if not sav_t or not pkg_t:
        return True
    return sav_t[:3] < pkg_t[:3]


def _extract_top_level_blocks(yaml_text: str) -> list[tuple[str, str]]:
    """Return [(top_key, block_text_with_trailing_nl), ...] preserving exact comments/formatting."""
    blocks: list[tuple[str, str]] = []
    cur_key = ""
    cur_lines: list[str] = []
    for line in str(yaml_text or "").replace("\r\n", "\n").splitlines(keepends=True):
        m = re.match(r"^([A-Za-z0-9_.-]+)\s*:(?:\s|$)", line)
        if m:
            if cur_key:
                blocks.append((cur_key, "".join(cur_lines)))
            cur_key = m.group(1)
            cur_lines = [line]
        elif cur_key:
            cur_lines.append(line)
    if cur_key:
        blocks.append((cur_key, "".join(cur_lines)))
    return blocks


def _extract_block_kv_map(block_text: str) -> tuple[dict[str, tuple[str, str]], list[str]]:
    """Extract direct 1-level child key -> (raw_value, inline_comment) and key order from a top-level YAML block."""
    kv: dict[str, tuple[str, str]] = {}
    order: list[str] = []
    lines = block_text.splitlines()
    for line in lines[1:]:
        st = line.strip()
        if not st or st.startswith("#"):
            continue
        m = re.match(r"^(  |\t)([A-Za-z0-9_.-]+)\s*:\s*(.*)$", line)
        if not m:
            continue
        key = m.group(2).strip()
        val_raw, comment = _split_yaml_value_and_comment(m.group(3))
        if key not in kv:
            order.append(key)
        kv[key] = (val_raw.strip(), comment)
    return kv, order


def _extract_subblock_text(block_text: str, subkey: str) -> str:
    """Extract a 2-space indented child block (e.g. wifi -> manual_ip:) verbatim if present."""
    lines = block_text.splitlines(keepends=True)
    captured: list[str] = []
    in_sub = False
    for line in lines[1:]:
        stripped = line.strip()
        if not in_sub:
            if re.match(rf"^  {re.escape(subkey)}\s*:(?:\s|$)", line):
                in_sub = True
                captured.append(line)
            continue
        if not stripped or stripped.startswith("#"):
            captured.append(line)
            continue
        if re.match(r"^    ", line):
            captured.append(line)
        else:
            break
    while captured and not captured[-1].strip():
        captured.pop()
    return "".join(captured)


def _normalize_gpio_pin(pin: Any) -> str:
    if isinstance(pin, dict) and "number" in pin:
        raw = str(pin.get("number") or "").strip()
    else:
        raw = str(pin or "").strip()
    if not raw:
        return ""
    m = re.match(r"^(?:gpio)?(\d+)$", raw, re.IGNORECASE)
    if m:
        return f"GPIO{int(m.group(1))}"
    return raw.upper()


def _is_pure_camera_yaml(yaml_text: str) -> bool:
    yl = str(yaml_text or "").lower()
    if "esp32_camera:" not in yl:
        return False
    soil_markers = (
        "soil_voltage",
        "soil_moisture",
        "soil_monitor",
        "dry_voltage",
        "wet_voltage",
        "aht10:",
        "sleep_checker",
        "/moisture",
    )
    if any(m in yl for m in soil_markers):
        return False
    if re.search(r"^\s*(?:device_name|name)\s*:\s*[\"']?device1[\"']?\s*(?:#.*)?$", yl, re.MULTILINE):
        return False
    return True


def _has_esphome_i2c_pins_conflict(yaml_text: str) -> bool:
    text = str(yaml_text or "").replace("\r\n", "\n")
    if not text.strip():
        return False
    if yaml is not None:
        try:
            parsed = validate_yaml_text(text, label="yaml", require_mapping=True)
            if isinstance(parsed, dict) and "i2c" in parsed and "esp32_camera" in parsed:
                cam = parsed.get("esp32_camera")
                if isinstance(cam, dict) and "i2c_pins" in cam:
                    return True
                if isinstance(cam, list) and any(isinstance(c, dict) and "i2c_pins" in c for c in cam):
                    return True
            return False
        except Exception:
            pass
    return bool(
        re.search(r"^i2c\s*:", text, re.MULTILINE)
        and re.search(r"^esp32_camera\s*:", text, re.MULTILINE)
        and re.search(r"^[ \t]+i2c_pins\s*:", text, re.MULTILINE)
    )


def _pick_unique_i2c_id(used_ids: set[str], preferred: str = "camera_i2c") -> str:
    if preferred not in used_ids:
        return preferred
    idx = 2
    while f"{preferred}_{idx}" in used_ids:
        idx += 1
    return f"{preferred}_{idx}"


def _parse_i2c_buses_from_block(i2c_blk: str) -> tuple[str, list[dict[str, str]]]:
    """Return (kind: 'none'|'dict'|'list', buses: [{'id':..., 'sda':..., 'scl':...}])."""
    lines = str(i2c_blk or "").splitlines()
    body_lines = [ln for ln in lines[1:] if ln.strip() and not ln.strip().startswith("#")]
    if not body_lines:
        return "none", []

    is_list = any(re.match(r"^[ \t]*-\s", ln) for ln in body_lines)
    if not is_list:
        kv, _ = _extract_block_kv_map(i2c_blk)
        bus = {
            "id": _unquote_yaml_scalar(kv["id"][0]) if "id" in kv else "",
            "sda": _unquote_yaml_scalar(kv["sda"][0]) if "sda" in kv else "",
            "scl": _unquote_yaml_scalar(kv["scl"][0]) if "scl" in kv else "",
        }
        return "dict", [bus]

    buses: list[dict[str, str]] = []
    cur: Optional[dict[str, str]] = None
    for ln in body_lines:
        m_item = re.match(r"^[ \t]*-\s*(.*)$", ln)
        if m_item:
            if cur is not None:
                buses.append(cur)
            cur = {"id": "", "sda": "", "scl": ""}
            rest = m_item.group(1).strip()
            if rest:
                m_kv = re.match(r"^([A-Za-z0-9_.-]+)\s*:\s*(.*)$", rest)
                if m_kv and m_kv.group(1) in ("id", "sda", "scl"):
                    val_raw, _ = _split_yaml_value_and_comment(m_kv.group(2))
                    cur[m_kv.group(1)] = _unquote_yaml_scalar(val_raw)
        elif cur is not None:
            m_kv = re.match(r"^[ \t]+([A-Za-z0-9_.-]+)\s*:\s*(.*)$", ln)
            if m_kv and m_kv.group(1) in ("id", "sda", "scl"):
                val_raw, _ = _split_yaml_value_and_comment(m_kv.group(2))
                cur[m_kv.group(1)] = _unquote_yaml_scalar(val_raw)
    if cur is not None:
        buses.append(cur)
    return "list", buses


def _extract_camera_i2c_pins_from_block(cam_blk: str) -> tuple[str, str]:
    """Return raw (sda, scl) scalar values from esp32_camera.i2c_pins subblock or inline map."""
    lines = str(cam_blk or "").splitlines()
    for idx, ln in enumerate(lines):
        m_pins = re.match(r"^([ \t]+)i2c_pins\s*:\s*(.*)$", ln)
        if not m_pins:
            continue
        pin_ind_len = len(m_pins.group(1))
        rest = m_pins.group(2).strip()
        sda_txt = ""
        scl_txt = ""
        if rest.startswith("{"):
            ms = re.search(r"\bsda\s*:\s*([^,}]+)", rest)
            mc = re.search(r"\bscl\s*:\s*([^,}]+)", rest)
            sda_txt = ms.group(1).strip().strip("\"'") if ms else ""
            scl_txt = mc.group(1).strip().strip("\"'") if mc else ""
            return sda_txt, scl_txt
        for sub in lines[idx + 1 :]:
            st = sub.strip()
            if not st or st.startswith("#"):
                continue
            m_ind = re.match(r"^([ \t]+)\S", sub)
            if not m_ind or len(m_ind.group(1)) <= pin_ind_len:
                break
            m_kv = re.match(r"^[ \t]+(sda|scl)\s*:\s*(.*)$", sub)
            if m_kv:
                val_raw, _ = _split_yaml_value_and_comment(m_kv.group(2))
                if m_kv.group(1) == "sda":
                    sda_txt = val_raw.strip()
                elif m_kv.group(1) == "scl":
                    scl_txt = val_raw.strip()
        return sda_txt, scl_txt
    return "", ""


def migrate_esphome_i2c_pins(yaml_text: str) -> tuple[str, list[str]]:
    """Safely migrate deprecated `esp32_camera.i2c_pins:` into top-level `i2c:` + `i2c_id:` without breaking pins."""
    norm = str(yaml_text or "").replace("\r\n", "\n")
    if norm and not norm.endswith("\n"):
        norm += "\n"
    if not _has_esphome_i2c_pins_conflict(norm):
        return norm, []

    validate_yaml_text(norm, label="yaml", require_mapping=True)

    first_blk_m = re.search(r"^[A-Za-z0-9_.-]+\s*:(?:\s|$)", norm, re.MULTILINE)
    preamble = norm[: first_blk_m.start()] if first_blk_m else ""
    blocks = _extract_top_level_blocks(norm)
    blk_map = dict(blocks)
    if "i2c" not in blk_map or "esp32_camera" not in blk_map:
        return norm, []

    raw_sda_txt, raw_scl_txt = _extract_camera_i2c_pins_from_block(blk_map["esp32_camera"])
    sda_norm = _normalize_gpio_pin(raw_sda_txt)
    scl_norm = _normalize_gpio_pin(raw_scl_txt)
    if not sda_norm or not scl_norm:
        return norm, []

    i2c_kind, buses = _parse_i2c_buses_from_block(blk_map["i2c"])
    used_ids = {str(b.get("id") or "").strip() for b in buses if b.get("id")}
    matched_idx: Optional[int] = None
    matched_bus: Optional[dict[str, str]] = None
    for idx, b in enumerate(buses):
        if _normalize_gpio_pin(b.get("sda")) == sda_norm and _normalize_gpio_pin(b.get("scl")) == scl_norm:
            matched_idx = idx
            matched_bus = b
            break

    if matched_bus is not None and matched_bus.get("id"):
        target_bus_id = str(matched_bus.get("id") or "").strip()
        i2c_action = "reused_existing"
    elif matched_bus is not None:
        target_bus_id = _pick_unique_i2c_id(used_ids, "camera_i2c")
        i2c_action = "added_id_to_matching"
    else:
        target_bus_id = _pick_unique_i2c_id(used_ids, "camera_i2c")
        i2c_action = "appended_bus"

    need_display_i2c_id = (
        "display" in blk_map
        and i2c_action == "appended_bus"
        and i2c_kind == "dict"
        and bool(re.search(r"platform:\s*(?:ssd1306_i2c|sh1106_i2c)\b", blk_map["display"]))
        and "i2c_id:" not in blk_map["display"]
    )
    first_bus_id = str(buses[0].get("id") or "").strip() if buses else ""
    added_first_bus_id = False
    if need_display_i2c_id and not first_bus_id:
        first_bus_id = _pick_unique_i2c_id(used_ids | {target_bus_id}, "oled_i2c")
        used_ids.add(first_bus_id)
        added_first_bus_id = True

    out_blocks: list[str] = []

    for k, blk in blocks:
        if k == "i2c" and i2c_action != "reused_existing":
            lines = blk.splitlines(keepends=True)
            trailing_blanks: list[str] = []
            while len(lines) > 1 and not lines[-1].strip():
                trailing_blanks.insert(0, lines.pop())

            if i2c_action == "added_id_to_matching":
                if i2c_kind == "dict":
                    lines.insert(1, f"  id: {target_bus_id}\n")
                elif i2c_kind == "list" and matched_idx is not None:
                    item_seen = -1
                    new_lines: list[str] = []
                    inserted = False
                    for ln in lines:
                        m_item = re.match(r"^([ \t]*)(-)([ \t]+)(.+)$", ln.rstrip("\r\n"))
                        if m_item:
                            item_seen += 1
                            if item_seen == matched_idx and not inserted:
                                lead, dash, gap, rest = m_item.groups()
                                nl = "\r\n" if ln.endswith("\r\n") else ("\n" if ln.endswith("\n") else "\n")
                                new_lines.append(f"{lead}{dash} id: {target_bus_id}{nl}")
                                new_lines.append(f"{lead} {' ' * len(gap)}{rest}{nl}")
                                inserted = True
                                continue
                        new_lines.append(ln)
                    lines = new_lines
            else:
                if i2c_kind == "none" or len(lines) == 1:
                    lines = [
                        lines[0] if lines[0].endswith("\n") else lines[0] + "\n",
                        f"  - id: {target_bus_id}\n",
                        f"    sda: {raw_sda_txt}\n",
                        f"    scl: {raw_scl_txt}\n",
                        "    scan: false\n",
                    ]
                elif i2c_kind == "dict":
                    converted: list[str] = [lines[0] if lines[0].endswith("\n") else lines[0] + "\n"]
                    saw_first_kv = False
                    for ln in lines[1:]:
                        stripped = ln.strip()
                        if not saw_first_kv and stripped and not stripped.startswith("#"):
                            m_first = re.match(r"^([ \t]+)(\S.*)$", ln.rstrip("\r\n"))
                            if m_first:
                                if added_first_bus_id:
                                    converted.append(f"{m_first.group(1)}- id: {first_bus_id}\n")
                                    converted.append(f"{m_first.group(1)}  {m_first.group(2)}\n")
                                else:
                                    converted.append(f"{m_first.group(1)}- {m_first.group(2)}\n")
                                saw_first_kv = True
                                continue
                        if not saw_first_kv:
                            converted.append(ln)
                        elif not stripped:
                            converted.append(ln)
                        else:
                            converted.append("  " + ln)
                    converted.extend([
                        f"  - id: {target_bus_id}\n",
                        f"    sda: {raw_sda_txt}\n",
                        f"    scl: {raw_scl_txt}\n",
                        "    scan: false\n",
                    ])
                    lines = converted
                elif i2c_kind == "list":
                    list_ind = "  "
                    for ln in lines[1:]:
                        m_li = re.match(r"^([ \t]*)-\s", ln)
                        if m_li:
                            list_ind = m_li.group(1)
                            break
                    prop_ind = f"{list_ind}  "
                    lines.extend([
                        f"{list_ind}- id: {target_bus_id}\n",
                        f"{prop_ind}sda: {raw_sda_txt}\n",
                        f"{prop_ind}scl: {raw_scl_txt}\n",
                        f"{prop_ind}scan: false\n",
                    ])
            out_blocks.append("".join(lines + trailing_blanks))
        elif k == "display" and need_display_i2c_id and first_bus_id:
            disp_lines = blk.splitlines(keepends=True)
            new_disp_lines: list[str] = []
            for ln in disp_lines:
                new_disp_lines.append(ln)
                if re.match(r"^[ \t]*-\s*platform:\s*(?:ssd1306_i2c|sh1106_i2c)\b", ln):
                    m_lead = re.match(r"^([ \t]*)-\s*", ln)
                    prop_ind = (m_lead.group(1) if m_lead else "  ") + "  "
                    new_disp_lines.append(f"{prop_ind}i2c_id: {first_bus_id}\n")
            out_blocks.append("".join(new_disp_lines))
        elif k == "esp32_camera":
            lines = blk.splitlines(keepends=True)
            new_cam_lines: list[str] = []
            idx = 0
            replaced_pins = False
            while idx < len(lines):
                ln = lines[idx]
                m_pins = re.match(r"^([ \t]+)i2c_pins\s*:(.*)$", ln.rstrip("\r\n"))
                if m_pins and not replaced_pins:
                    pin_ind = m_pins.group(1)
                    pin_ind_len = len(pin_ind)
                    nl = "\r\n" if ln.endswith("\r\n") else ("\n" if ln.endswith("\n") else "\n")
                    new_cam_lines.append(f"{pin_ind}i2c_id: {target_bus_id}{nl}")
                    replaced_pins = True
                    idx += 1
                    pending_blanks: list[str] = []
                    while idx < len(lines):
                        nxt = lines[idx]
                        nxt_strip = nxt.strip()
                        if not nxt_strip or nxt_strip.startswith("#"):
                            pending_blanks.append(nxt)
                            idx += 1
                            continue
                        m_ind = re.match(r"^([ \t]+)\S", nxt)
                        if m_ind and len(m_ind.group(1)) > pin_ind_len:
                            pending_blanks.clear()
                            idx += 1
                            continue
                        break
                    new_cam_lines.extend(pending_blanks)
                    continue
                new_cam_lines.append(ln)
                idx += 1
            out_blocks.append("".join(new_cam_lines))
        else:
            out_blocks.append(blk)

    migrated = preamble + "".join(out_blocks)
    migrated = re.sub(r"\n{3,}", "\n\n", migrated).rstrip() + "\n"
    validate_yaml_text(migrated, label="migrated yaml", require_mapping=True)

    if i2c_action == "reused_existing":
        notes = [f"Switched esp32_camera.i2c_pins ({raw_sda_txt}/{raw_scl_txt}) -> i2c_id: {target_bus_id} (reused matching i2c bus)"]
    elif i2c_action == "added_id_to_matching":
        notes = [f"Added id: {target_bus_id} to matching i2c bus and switched esp32_camera.i2c_pins -> i2c_id: {target_bus_id}"]
    else:
        notes = [f"Added dedicated {target_bus_id} ({raw_sda_txt}/{raw_scl_txt}, scan: false) under i2c: list and switched esp32_camera -> i2c_id: {target_bus_id}"]
    if need_display_i2c_id and first_bus_id:
        notes.append(f"Bound OLED display to i2c_id: {first_bus_id} so multi-bus I2C remains unambiguous")
    return migrated, notes


def _has_orphan_esp32_platform_version(yaml_text: str) -> bool:
    text = str(yaml_text or "").replace("\r\n", "\n")
    if not text.strip():
        return False
    if yaml is not None:
        try:
            parsed = validate_yaml_text(text, label="yaml", require_mapping=True)
            if isinstance(parsed, dict):
                esp32 = parsed.get("esp32")
                if isinstance(esp32, dict):
                    fw = esp32.get("framework")
                    if isinstance(fw, dict) and "platform_version" in fw and not fw.get("version"):
                        return True
            return False
        except Exception:
            pass
    blk_map = dict(_extract_top_level_blocks(text))
    esp_blk = blk_map.get("esp32", "")
    if not esp_blk:
        return False
    fw_sub = _extract_subblock_text(esp_blk, "framework")
    if not fw_sub:
        return False
    has_pv = bool(re.search(r"^[ \t]+platform_version\s*:", fw_sub, re.MULTILINE))
    has_ver = bool(re.search(r"^[ \t]+version\s*:", fw_sub, re.MULTILINE))
    return has_pv and not has_ver


def migrate_orphan_esp32_platform_version(yaml_text: str) -> tuple[str, list[str]]:
    """Remove esp32.framework.platform_version when explicit version is omitted (rejected by ESPHome 2025/2026)."""
    norm = str(yaml_text or "").replace("\r\n", "\n")
    if norm and not norm.endswith("\n"):
        norm += "\n"
    if not _has_orphan_esp32_platform_version(norm):
        return norm, []

    validate_yaml_text(norm, label="yaml", require_mapping=True)
    first_blk_m = re.search(r"^[A-Za-z0-9_.-]+\s*:(?:\s|$)", norm, re.MULTILINE)
    preamble = norm[: first_blk_m.start()] if first_blk_m else ""
    blocks = _extract_top_level_blocks(norm)
    out_blocks: list[str] = []
    removed_val = ""

    for k, blk in blocks:
        if k == "esp32":
            lines = blk.splitlines(keepends=True)
            new_lines: list[str] = []
            in_fw = False
            fw_ind_len = 0
            for ln in lines:
                stripped = ln.strip()
                if not in_fw:
                    m_fw = re.match(r"^([ \t]+)framework\s*:(?:\s*(?:#.*)?)?$", ln.rstrip("\r\n"))
                    if m_fw:
                        in_fw = True
                        fw_ind_len = len(m_fw.group(1))
                    new_lines.append(ln)
                    continue
                if stripped and not stripped.startswith("#"):
                    m_ind = re.match(r"^([ \t]+)\S", ln)
                    if not m_ind or len(m_ind.group(1)) <= fw_ind_len:
                        in_fw = False
                        new_lines.append(ln)
                        continue
                    m_pv = re.match(r"^[ \t]+platform_version\s*:\s*(.*)$", ln.rstrip("\r\n"))
                    if m_pv:
                        val_raw, _ = _split_yaml_value_and_comment(m_pv.group(1))
                        removed_val = _unquote_yaml_scalar(val_raw)
                        continue
                new_lines.append(ln)
            out_blocks.append("".join(new_lines))
        else:
            out_blocks.append(blk)

    migrated = preamble + "".join(out_blocks)
    migrated = re.sub(r"\n{3,}", "\n\n", migrated).rstrip() + "\n"
    validate_yaml_text(migrated, label="migrated yaml", require_mapping=True)
    if migrated.strip() == norm.strip():
        return norm, []
    note = (
        f"Removed orphan esp32.framework.platform_version ({removed_val}) without explicit version so ESPHome uses managed framework defaults"
        if removed_val
        else "Removed orphan esp32.framework.platform_version without explicit version so ESPHome uses managed framework defaults"
    )
    return migrated, [note]


def match_builtin_preset(
    *,
    preset_id: str = "",
    filename: str = "",
    device_yaml: str = "",
    chip: str = "",
    device_id: str = "",
) -> dict[str, str]:
    presets = get_builtin_presets()
    by_id = {p["id"]: p for p in presets}
    if preset_id and preset_id in by_id:
        return by_id[preset_id]

    stem = Path(str(filename or "").strip()).stem.lower()
    node = extract_yaml_node_name(device_yaml, filename or "node.yaml").lower()
    dev_l = str(device_id or "").strip().lower()
    chip_l = str(chip or "").strip().lower()
    yaml_l = str(device_yaml or "").lower()

    if dev_l in ("device1", "device-1") or node in ("device1", "device-1") or stem in ("device1", "device-1"):
        return by_id["device1_s3"]
    if dev_l in ("esphome-camera", "esphome_camera") or node in ("esphome-camera", "esphome_camera") or stem in ("esphome-camera", "esphome_camera"):
        return by_id["esphome_camera"]
    if "aht10:" in yaml_l or ("pir" in yaml_l and "esp32_camera:" not in yaml_l):
        return by_id["device1_s3"]
    if "esp32_camera:" in yaml_l and "soil_voltage" not in yaml_l:
        return by_id["esphome_camera"]
    if "c3" in chip_l or "esp32c3" in yaml_l or "seeed_xiao_esp32c3" in yaml_l or stem.startswith("c3"):
        return by_id["moisture_c3"]
    return by_id["moisture_s3"]


def analyze_yaml_template_status(
    device_yaml: str,
    *,
    filename: str = "",
    preset_id: str = "",
    chip: str = "",
    device_id: str = "",
) -> dict[str, Any]:
    stem = Path(str(filename or "").strip()).stem.lower()
    node = extract_yaml_node_name(device_yaml, filename or "node.yaml").lower()
    dev_l = str(device_id or "").strip().lower()
    is_builtin_cam = (
        preset_id == "esphome_camera"
        or dev_l in ("esphome-camera", "esphome_camera")
        or node in ("esphome-camera", "esphome_camera")
        or stem in ("esphome-camera", "esphome_camera")
    )
    if not is_builtin_cam and _is_pure_camera_yaml(device_yaml):
        cam_reasons: list[str] = []
        if _has_esphome_i2c_pins_conflict(device_yaml):
            cam_reasons.append("esp32_camera i2c_pins incompatible with i2c block (switch to i2c_id)")
        if _has_orphan_esp32_platform_version(device_yaml):
            cam_reasons.append("esp32.framework.platform_version without explicit version is rejected by ESPHome 2025/2026")
        saved_fw = extract_yaml_firmware_version(device_yaml)
        return {
            "matched_preset_id": "camera_node",
            "matched_preset_label": "Camera Node (Preserved)",
            "matched_preset_filename": filename or "camera-node.yaml",
            "saved_fw_version": saved_fw,
            "template_fw_version": saved_fw or "camera",
            "update_available": bool(cam_reasons),
            "reasons": cam_reasons,
        }

    preset = match_builtin_preset(
        preset_id=preset_id,
        filename=filename,
        device_yaml=device_yaml,
        chip=chip,
        device_id=device_id,
    )
    saved_fw = extract_yaml_firmware_version(device_yaml)
    tpl_fw = extract_yaml_firmware_version(preset["content"]) or f"{_cfg.APP_VERSION}-r1"
    reasons: list[str] = []
    if "firmware_version" in preset["content"]:
        if not saved_fw:
            reasons.append("missing firmware_version substitution")
        elif _is_fw_behind_package(saved_fw):
            reasons.append(f"firmware_version {saved_fw} < packaged {tpl_fw}")

    yaml_l = str(device_yaml or "")
    for feat, marker in (
        ("MQTT read_now handler", "/read_now"),
        ("MQTT restart handler", "/restart"),
        ("restart button entity", "platform: restart"),
        ("MQTT log_topic stream", "log_topic:"),
        ("per-device Wi-Fi secrets", "_wifi_ssid"),
        ("live camera controls (Brightness/Contrast/Saturation/Flip/Mirror)", "update_camera_parameters"),
        ("Wi-Fi signal & telemetry heartbeat", "wifi_rssi_dbm"),
        ("on-demand RSSI Check handler", "/rssi_request"),
    ):
        if marker in preset["content"] and marker not in yaml_l:
            reasons.append(f"missing {feat}")
    if "sleep_checker" in preset["content"] and "sleep_checker" not in yaml_l:
        reasons.append("missing sleep_checker keep-awake script")
    if _has_esphome_i2c_pins_conflict(device_yaml):
        reasons.append("esp32_camera i2c_pins incompatible with i2c block (switch to i2c_id)")
    if _has_orphan_esp32_platform_version(device_yaml):
        reasons.append("esp32.framework.platform_version without explicit version is rejected by ESPHome 2025/2026")

    return {
        "matched_preset_id": preset["id"],
        "matched_preset_label": preset["label"],
        "matched_preset_filename": preset["filename"],
        "saved_fw_version": saved_fw,
        "template_fw_version": tpl_fw,
        "update_available": bool(reasons),
        "reasons": reasons,
    }


def merge_yaml_with_latest_template(
    saved_yaml: str,
    *,
    filename: str = "",
    preset_id: str = "",
    chip: str = "",
    device_id: str = "",
) -> dict[str, Any]:
    """Merge node-specific settings/secrets/overrides from saved_yaml into the latest packaged preset."""
    raw_saved = str(saved_yaml or "").replace("\r\n", "\n")
    if not raw_saved.strip():
        raise EspHomeValidationError("Saved Device YAML cannot be empty.")
    validate_yaml_text(raw_saved, label=filename or "device.yaml", require_mapping=True)

    # Pure custom ESP32 camera configs (excluding built-in esphome-camera preset) are preserved verbatim while applying non-breaking ESPHome migrations
    inferred_cam = extract_yaml_node_name(raw_saved, filename or "camera-node.yaml")
    stem_l = Path(str(filename or "").strip()).stem.lower()
    dev_l = str(device_id or "").strip().lower()
    is_builtin_cam = (
        preset_id == "esphome_camera"
        or dev_l in ("esphome-camera", "esphome_camera")
        or inferred_cam.lower() in ("esphome-camera", "esphome_camera")
        or stem_l in ("esphome-camera", "esphome_camera")
    )
    if not is_builtin_cam and _is_pure_camera_yaml(raw_saved):
        saved_cam_fw = extract_yaml_firmware_version(raw_saved)
        migrated_cam, i2c_notes = migrate_esphome_i2c_pins(raw_saved)
        migrated_cam, fw_notes = migrate_orphan_esp32_platform_version(migrated_cam)
        cam_notes = i2c_notes + fw_notes
        changed_cam = raw_saved.strip() != migrated_cam.strip()
        diff_cam = list(
            difflib.unified_diff(
                raw_saved.splitlines(),
                migrated_cam.splitlines(),
                fromfile=f"saved/{filename or 'camera-node.yaml'}",
                tofile=f"merged/{filename or 'camera-node.yaml'}",
                lineterm="",
                n=2,
            )
        )
        return {
            "filename": filename or f"{inferred_cam}.yaml",
            "preset_id": "camera_node",
            "preset_label": "Camera Node (Preserved)",
            "saved_fw_version": saved_cam_fw,
            "template_fw_version": saved_cam_fw or "camera",
            "merged_yaml": migrated_cam,
            "changed": changed_cam,
            "preserved_items": ["All esp32_camera, pinout, web_server, and Wi-Fi settings"],
            "upgraded_items": cam_notes or ["Camera YAML already uses valid ESPHome framework & i2c_id schema"],
            "diff_lines": diff_cam[:350],
        }

    preset = match_builtin_preset(
        preset_id=preset_id,
        filename=filename,
        device_yaml=raw_saved,
        chip=chip,
        device_id=device_id,
    )
    tpl_text = str(preset["content"] or "").replace("\r\n", "\n")
    saved_fw = extract_yaml_firmware_version(raw_saved)
    tpl_fw = extract_yaml_firmware_version(tpl_text) or f"{_cfg.APP_VERSION}-r1"

    saved_blocks = _extract_top_level_blocks(raw_saved)
    tpl_blocks = _extract_top_level_blocks(tpl_text)
    saved_map: dict[str, str] = {}
    for k, blk in saved_blocks:
        saved_map[k] = blk

    preserved_items: list[str] = []
    upgraded_items: list[str] = []

    # 1) Determine preserved substitutions
    saved_subs, saved_sub_order = _extract_block_kv_map(saved_map.get("substitutions", ""))
    tpl_subs, tpl_sub_order = _extract_block_kv_map(dict(tpl_blocks).get("substitutions", ""))

    # Fallbacks for older templates that lacked substitutions or used sleep_duration
    inferred_node = extract_yaml_node_name(raw_saved, filename or preset["filename"])
    if "device_name" not in saved_subs and inferred_node:
        saved_subs["device_name"] = (inferred_node, "")
        saved_sub_order.insert(0, "device_name")

    if "sleep_minutes" in tpl_subs and "sleep_minutes" not in saved_subs and "sleep_duration" in saved_subs:
        sd_val = _unquote_yaml_scalar(saved_subs["sleep_duration"][0])
        m_min = re.match(r"^(\d+)\s*m", sd_val.lower())
        if m_min:
            saved_subs["sleep_minutes"] = (f'"{m_min.group(1)}"', "")
            saved_sub_order.append("sleep_minutes")

    if "dry_voltage" in tpl_subs and "dry_voltage" not in saved_subs and "dry_voltage_threshold" in saved_subs:
        saved_subs["dry_voltage"] = saved_subs["dry_voltage_threshold"]
        saved_sub_order.append("dry_voltage")

    # Target firmware_version: upgrade to current packaged version (or keep if already on current/newer minor & bump revision)
    sav_t = _parse_semver_tuple(saved_fw)
    pkg_t = _parse_semver_tuple(tpl_fw)
    if sav_t and pkg_t and sav_t[:3] >= pkg_t[:3]:
        target_fw = _increment_firmware_revision(saved_fw)
    else:
        target_fw = tpl_fw

    merged_subs_lines: list[str] = ["substitutions:\n"]
    used_sub_keys: set[str] = set()
    kept_sub_summary: list[str] = []
    for k in tpl_sub_order:
        used_sub_keys.add(k)
        if k == "firmware_version":
            _, cmt = tpl_subs[k]
            merged_subs_lines.append(f'  firmware_version: "{target_fw}"{cmt}\n')
            continue
        if k in saved_subs:
            val_s, cmt_s = saved_subs[k]
            _, cmt_t = tpl_subs[k]
            final_cmt = cmt_s or cmt_t
            merged_subs_lines.append(f"  {k}: {val_s}{final_cmt}\n")
            kept_sub_summary.append(f"{k}={_unquote_yaml_scalar(val_s)}")
        else:
            val_t, cmt_t = tpl_subs[k]
            merged_subs_lines.append(f"  {k}: {val_t}{cmt_t}\n")

    for k in saved_sub_order:
        if k in used_sub_keys or k == "firmware_version":
            continue
        val_s, cmt_s = saved_subs[k]
        merged_subs_lines.append(f"  {k}: {val_s}{cmt_s}\n")
        kept_sub_summary.append(f"{k}={_unquote_yaml_scalar(val_s)}")

    if kept_sub_summary:
        preserved_items.append("substitutions (" + ", ".join(kept_sub_summary) + ")")

    # 2) Extract saved !secret references for api, ota & per-device wifi overrides
    node_sec_key = re.sub(r"[^a-zA-Z0-9_]", "_", (inferred_node or "moisture4")).strip("_") or "moisture4"
    api_secret_m = re.search(
        r"^api:\s*(?:\n[ \t]+[^\n]*)*?\n[ \t]+key:\s*(!secret\s+[A-Za-z0-9_.-]+)",
        raw_saved,
        re.MULTILINE,
    )
    ota_secret_m = re.search(
        r"^ota:\s*(?:\n[ \t]+[^\n]*)*?\n[ \t]+password:\s*(!secret\s+[A-Za-z0-9_.-]+)",
        raw_saved,
        re.MULTILINE,
    )
    saved_wifi_blk = saved_map.get("wifi", "")
    saved_wifi_ssid_m = re.search(r"^  ssid:\s*(!secret\s+[A-Za-z0-9_.-]+)", saved_wifi_blk, re.MULTILINE)
    saved_wifi_pw_m = re.search(r"^  password:\s*(!secret\s+[A-Za-z0-9_.-]+)", saved_wifi_blk, re.MULTILINE)
    saved_ap_pw_m = re.search(
        r"^  ap:\s*\n(?:    [^\n]*\n)*?    password:\s*(\"[^\"]+\"|'[^']+'|[^#\n]+)",
        saved_wifi_blk,
        re.MULTILINE,
    )
    saved_manual_ip = _extract_subblock_text(saved_wifi_blk, "manual_ip")
    saved_use_addr_m = re.search(r"^  use_address:\s*([^\n#]+)", saved_wifi_blk, re.MULTILINE)
    saved_domain_m = re.search(r"^  domain:\s*([^\n#]+)", saved_wifi_blk, re.MULTILINE)

    # Preserve leading header comment from template (first comment line)
    header_comments: list[str] = []
    for ln in tpl_text.splitlines(keepends=True):
        if ln.lstrip().startswith("#") or not ln.strip():
            header_comments.append(ln)
            if ln.strip() == "":
                break
        else:
            break

    tpl_keys = {k for k, _ in tpl_blocks}
    out_blocks: list[str] = []
    for k, blk in tpl_blocks:
        if k == "substitutions":
            out_blocks.append("".join(merged_subs_lines) + "\n")
        elif k == "api":
            saved_api_ref = api_secret_m.group(1).strip() if api_secret_m else f"!secret {node_sec_key}_api_key"
            new_blk = re.sub(r"!secret\s+[A-Za-z0-9_.-]+", saved_api_ref, blk, count=1)
            out_blocks.append(new_blk)
            if api_secret_m:
                preserved_items.append(f"api key ({saved_api_ref})")
        elif k == "ota":
            saved_ota_ref = ota_secret_m.group(1).strip() if ota_secret_m else f"!secret {node_sec_key}_ota_password"
            new_blk = re.sub(r"!secret\s+[A-Za-z0-9_.-]+", saved_ota_ref, blk, count=1)
            out_blocks.append(new_blk)
            if ota_secret_m:
                preserved_items.append(f"ota password ({saved_ota_ref})")
        elif k == "wifi":
            new_blk = blk
            target_ssid_ref = f"!secret {node_sec_key}_wifi_ssid"
            if saved_wifi_ssid_m:
                s_ref = saved_wifi_ssid_m.group(1).strip()
                s_key = s_ref.split(None, 1)[-1]
                if s_key != "wifi_ssid":
                    target_ssid_ref = s_ref
                    preserved_items.append(f"wifi ssid ({s_ref})")
            new_blk = re.sub(
                r"(^  ssid:\s*)([^\n]+)",
                lambda m: m.group(1) + target_ssid_ref,
                new_blk,
                count=1,
                flags=re.MULTILINE,
            )
            target_wpw_ref = f"!secret {node_sec_key}_wifi_password"
            if saved_wifi_pw_m:
                p_ref = saved_wifi_pw_m.group(1).strip()
                p_key = p_ref.split(None, 1)[-1]
                if p_key != "wifi_password":
                    target_wpw_ref = p_ref
            new_blk = re.sub(
                r"(^  password:\s*)([^\n]+)",
                lambda m: m.group(1) + target_wpw_ref,
                new_blk,
                count=1,
                flags=re.MULTILINE,
            )
            if saved_ap_pw_m:
                ap_pw_raw = saved_ap_pw_m.group(1).strip()
                if ap_pw_raw and "<FALLBACK" not in ap_pw_raw:
                    new_blk = re.sub(
                        r"(^  ap:\s*\n(?:    [^\n]*\n)*?    password:\s*)([^\n]+)",
                        lambda m: m.group(1) + ap_pw_raw,
                        new_blk,
                        count=1,
                        flags=re.MULTILINE,
                    )
            extra_wifi: list[str] = []
            if saved_use_addr_m and "use_address:" not in new_blk:
                extra_wifi.append(f"  use_address: {saved_use_addr_m.group(1).strip()}\n")
                preserved_items.append(f"wifi use_address ({saved_use_addr_m.group(1).strip()})")
            if saved_domain_m and "domain:" not in new_blk:
                extra_wifi.append(f"  domain: {saved_domain_m.group(1).strip()}\n")
            if saved_manual_ip and "manual_ip:" not in new_blk:
                extra_wifi.append(saved_manual_ip + ("\n" if not saved_manual_ip.endswith("\n") else ""))
                preserved_items.append("wifi manual_ip")
            if extra_wifi:
                if not new_blk.endswith("\n"):
                    new_blk += "\n"
                new_blk = new_blk.rstrip("\n") + "\n" + "".join(extra_wifi) + "\n"
            out_blocks.append(new_blk)
        else:
            out_blocks.append(blk)

    # Append any custom top-level YAML sections from saved_yaml that are not in the template
    extra_custom_blocks: list[tuple[str, str]] = [
        (k, blk) for k, blk in saved_blocks if k not in tpl_keys
    ]
    if extra_custom_blocks:
        custom_chunk = "# Preserved custom section(s) from saved YAML\n" + "".join(
            blk if blk.endswith("\n") else blk + "\n" for _, blk in extra_custom_blocks
        )
        out_blocks.append(custom_chunk)
        preserved_items.append(
            "custom sections (" + ", ".join(k for k, _ in extra_custom_blocks) + ")"
        )

    merged_yaml = "".join(header_comments) + "".join(out_blocks)
    merged_yaml = re.sub(r"\n{3,}", "\n\n", merged_yaml).rstrip() + "\n"
    merged_yaml, i2c_notes = migrate_esphome_i2c_pins(merged_yaml)
    merged_yaml, fw_notes = migrate_orphan_esp32_platform_version(merged_yaml)

    if "firmware_version" in tpl_text:
        upgraded_items.append(f"firmware_version: {saved_fw or 'none'} -> {target_fw}")
    upgraded_items.append(f"Template synced from {preset['label']}")
    upgraded_items.extend(i2c_notes)
    upgraded_items.extend(fw_notes)
    if raw_saved.strip() == merged_yaml.strip():
        upgraded_items = [f"Already up to date with {preset['label']} ({target_fw})"]

    diff_lines = list(
        difflib.unified_diff(
            raw_saved.splitlines(),
            merged_yaml.splitlines(),
            fromfile=f"saved/{filename or preset['filename']}",
            tofile=f"merged/{filename or preset['filename']}",
            lineterm="",
            n=2,
        )
    )

    return {
        "filename": filename or f"{inferred_node}.yaml",
        "preset_id": preset["id"],
        "preset_label": preset["label"],
        "saved_fw_version": saved_fw,
        "template_fw_version": target_fw,
        "merged_yaml": merged_yaml,
        "changed": raw_saved.strip() != merged_yaml.strip(),
        "preserved_items": preserved_items,
        "upgraded_items": upgraded_items,
        "diff_lines": diff_lines[:350],
    }


def list_saved_device_yamls() -> list[dict[str, Any]]:
    base = _esphome_dir()
    items: list[dict[str, Any]] = []
    for p in sorted(base.glob("*.y*ml"), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.name.lower() == "secrets.yaml":
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
            stat = p.stat()
            status = analyze_yaml_template_status(text, filename=p.name)
            items.append(
                {
                    "filename": p.name,
                    "updated_ts": int(stat.st_mtime),
                    "size_bytes": int(stat.st_size),
                    "content": text,
                    "firmware_version": status["saved_fw_version"],
                    "template_fw_version": status["template_fw_version"],
                    "matched_preset_id": status["matched_preset_id"],
                    "matched_preset_label": status["matched_preset_label"],
                    "update_available": status["update_available"],
                    "update_reasons": status["reasons"],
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


def get_webserver_credentials() -> tuple[str, str]:
    """Read raw ESPHome web_server credentials on server only (never return to browser)."""
    path = ensure_secrets_file()
    with _SECRETS_LOCK:
        raw_text = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    keys = _parse_secret_keys_present(raw_text)
    username = str(keys.get("webserver_username") or "admin").strip() or "admin"
    password = str(keys.get("webserver_password") or "")
    return username, password


def _find_esptool_cmd() -> Optional[list[str]]:
    for py_cand in ("/opt/esphome-venv/bin/python", "/opt/esphome-venv/bin/python3", sys.executable):
        p = Path(py_cand)
        if p.is_file() and os.access(p, os.X_OK):
            try:
                rc = subprocess.run(
                    [str(p), "-c", "import esptool"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                ).returncode
                if rc == 0:
                    return [str(p), "-m", "esptool"]
            except Exception:
                pass
    for bin_cand in ("/opt/esphome-venv/bin/esptool.py", "/opt/esphome-venv/bin/esptool"):
        p = Path(bin_cand)
        if p.is_file() and os.access(p, os.X_OK):
            return [str(p)]
    which_py = shutil.which("esptool.py") or shutil.which("esptool")
    return [which_py] if which_py else None


def _parse_esptool_chip_mac(output: str) -> tuple[str, str]:
    chip = ""
    mac = ""
    m_chip = re.search(r"Chip is\s+([^\r\n(]+)", output or "", re.IGNORECASE)
    if m_chip:
        chip = m_chip.group(1).strip()
    m_mac = re.search(r"MAC:\s*([0-9a-fA-F:]{11,17})", output or "", re.IGNORECASE)
    if m_mac:
        mac = _normalize_mac(m_mac.group(1))
    return chip, mac


def _parse_esp_partition_table(raw: bytes) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = []
    for idx in range(0, len(raw) - 31, 32):
        entry = raw[idx : idx + 32]
        if entry[0:2] != b"\xaa\x50":
            continue
        p_type = entry[2]
        p_sub = entry[3]
        offset, size = struct.unpack("<II", entry[4:12])
        name = entry[12:28].split(b"\x00", 1)[0].decode("utf-8", errors="ignore").strip()
        parts.append({"type": p_type, "subtype": p_sub, "offset": offset, "size": size, "name": name})
    return parts


def _parse_esp_app_desc(raw: bytes) -> tuple[str, str]:
    """Return (project_name, fw_version) if esp_app_desc_t magic 0xABCD5432 is present."""
    magic_pos = raw.find(b"\x32\x54\xcd\xab")
    if magic_pos == -1 or magic_pos + 80 > len(raw):
        return "", ""
    block = raw[magic_pos:]
    ver = block[16:48].split(b"\x00", 1)[0].decode("utf-8", errors="ignore").strip()
    proj = block[48:80].split(b"\x00", 1)[0].decode("utf-8", errors="ignore").strip()
    return proj, ver


def _extract_name_from_serial_text(text: str) -> str:
    clean = _ANSI_ESCAPE_RE.sub("", text or "")
    for pat in (
        r"Hostname:\s*['\"]?([A-Za-z0-9._-]{2,64})['\"]?",
        r"Running through setup\.\.\.\s*[\r\n]+.*?node\s*[:=]\s*['\"]?([A-Za-z0-9._-]{2,64})",
        r"\btumi/([A-Za-z0-9._-]{2,64})/(?:moisture|battery|rssi|temperature|status|config)",
        r"\[C\]\[app:\d+\]:\s*Project\s+([A-Za-z0-9._-]{2,64})",
    ):
        m = re.search(pat, clean, re.IGNORECASE)
        if m and m.group(1):
            cand = m.group(1).strip()
            if cand and cand not in ("+", "#"):
                return cand
    return ""


def _read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    val = 0
    shift = 0
    while pos < len(buf):
        b = buf[pos]
        pos += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, pos
        shift += 7
    return val, pos


def _probe_esphome_native_api(host: str, port: int = 6053, timeout_s: float = 1.8) -> tuple[str, str, str]:
    """Query ESPHome Native API TCP/6053 for exact node name without requiring encryption key."""
    # 1. Try Noise Hello (0x01 + len=0) -> Server responds cleanly with plaintext node_name\0mac\0!
    try:
        with socket.create_connection((host, port), timeout=timeout_s) as sock:
            sock.settimeout(timeout_s)
            sock.sendall(b"\x01\x00\x00")
            hdr = b""
            while len(hdr) < 3:
                chunk = sock.recv(3 - len(hdr))
                if not chunk:
                    break
                hdr += chunk
            if len(hdr) == 3 and hdr[0] == 0x01:
                plen = int.from_bytes(hdr[1:3], "big")
                if 1 <= plen <= 512:
                    payload = b""
                    while len(payload) < plen:
                        chunk = sock.recv(plen - len(payload))
                        if not chunk:
                            break
                        payload += chunk
                    if len(payload) >= 2 and payload[0] == 0x01:
                        segs = [s.decode("utf-8", errors="ignore").strip() for s in payload[1:].split(b"\x00") if s]
                        name = segs[0] if segs else ""
                        mac = _normalize_mac(segs[1]) if len(segs) > 1 else ""
                        if name:
                            return name, mac, "ESPHome Native API (TCP/6053)"
    except Exception:
        pass

    # 2. Fallback: Plaintext API HelloRequest (0x00 + varint len + msg_type=1 + client_info="soilmonitor")
    try:
        with socket.create_connection((host, port), timeout=timeout_s) as sock:
            sock.settimeout(timeout_s)
            pb_req = b"\x0a\x0bsoilmonitor"
            sock.sendall(b"\x00" + bytes([len(pb_req), 1]) + pb_req)
            buf = sock.recv(512)
            if len(buf) >= 4 and buf[0] == 0x00:
                msg_len, pos = _read_varint(buf, 1)
                msg_type, pos = _read_varint(buf, pos)
                if msg_type == 2 and pos + msg_len <= len(buf):
                    msg_bytes = buf[pos : pos + msg_len]
                    p = 0
                    fields: dict[int, str] = {}
                    while p < len(msg_bytes):
                        tag, p = _read_varint(msg_bytes, p)
                        fnum = tag >> 3
                        wtype = tag & 0x07
                        if wtype == 0:
                            _, p = _read_varint(msg_bytes, p)
                        elif wtype == 2:
                            slen, p = _read_varint(msg_bytes, p)
                            val = msg_bytes[p : p + slen].decode("utf-8", errors="ignore").strip()
                            p += slen
                            fields[fnum] = val
                        else:
                            break
                    name = fields.get(4) or ""
                    if name:
                        return name, "", "ESPHome Plaintext API (TCP/6053)"
    except Exception:
        pass
    return "", "", ""


def _probe_esphome_http_title(host: str, timeout_s: float = 1.8) -> tuple[str, str]:
    """Fallback probe via HTTP /events ping or HTML <title> on ESPHome web_server port 80."""
    user, pw = get_webserver_credentials()
    headers: dict[str, str] = {"Accept": "text/event-stream,text/html"}
    if user or pw:
        tok = base64.b64encode(f"{user}:{pw}".encode("utf-8")).decode("ascii")
        headers["Authorization"] = f"Basic {tok}"
    for path in ("/events", "/"):
        req = urllib.request.Request(f"http://{host}{path}", headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                raw = resp.read(1600).decode("utf-8", errors="ignore")
                if path == "/events":
                    m_ping = re.search(r'"title"\s*:\s*"([^"]+)"', raw)
                    if m_ping and m_ping.group(1).strip():
                        return m_ping.group(1).strip(), "Live Device HTTP (/events)"
                else:
                    m_title = re.search(r"<title>\s*([^<]+?)\s*</title>", raw, re.IGNORECASE)
                    if m_title and m_title.group(1).strip():
                        t = re.sub(r"\s+ESPHome$", "", m_title.group(1).strip(), flags=re.IGNORECASE)
                        if t:
                            return t, "Live Device HTTP (/)"
        except Exception:
            continue
    return "", ""


_OTA_PROBE_HELPER_SCRIPT = r"""
import io, json, socket, sys
import esphome.espota2 as e2

cfg = json.loads(sys.stdin.read())
host = str(cfg["host"])
port = int(cfg.get("port") or 3232)
pw = str(cfg.get("password") or "")
to = float(cfg.get("timeout_s") or 3.5)

REQ_MD5 = getattr(e2, "RESPONSE_REQUEST_AUTH", 0x01)
REQ_SHA = getattr(e2, "RESPONSE_REQUEST_SHA256_AUTH", 0x02)
AUTH_OK = getattr(e2, "RESPONSE_AUTH_OK", 0x41)
HDR_OK = getattr(e2, "RESPONSE_HEADER_OK", 0x40)


class _AuthDone(Exception):
    pass


class _ProbeSock:
    def __init__(self, raw):
        self._s = raw
        self.rx_count = 0
        self.saw_challenge = False
        self.nonce_remaining = 0
        self.auth_ok = False

    def __getattr__(self, name):
        return getattr(self._s, name)

    def sendall(self, data):
        if self.auth_ok:
            raise _AuthDone()
        return self._s.sendall(data)

    def send(self, data, *args):
        if self.auth_ok:
            raise _AuthDone()
        return self._s.send(data, *args)

    def recv(self, n, *args):
        chunk = self._s.recv(n, *args)
        if not chunk:
            return chunk
        for b in chunk:
            self.rx_count += 1
            if self.rx_count <= 2:
                continue
            if self.nonce_remaining > 0:
                self.nonce_remaining -= 1
                continue
            if not self.saw_challenge and b == HDR_OK:
                continue
            if not self.saw_challenge and b == REQ_MD5:
                self.saw_challenge = True
                self.nonce_remaining = 32
                continue
            if not self.saw_challenge and b == REQ_SHA:
                self.saw_challenge = True
                self.nonce_remaining = 64
                continue
            if b == AUTH_OK:
                self.auth_ok = True
        return chunk


try:
    raw = socket.create_connection((host, port), timeout=to)
except Exception as exc:
    print(json.dumps({"reachable": False, "ok": False, "auth_required": True, "reason": str(exc)}))
    sys.exit(0)

raw.settimeout(to)
ps = _ProbeSock(raw)
try:
    e2.perform_ota(ps, pw, io.BytesIO(b"\x00" * 16), "probe.bin")
    print(json.dumps({"reachable": True, "ok": bool(ps.auth_ok), "auth_required": bool(ps.saw_challenge)}))
except _AuthDone:
    print(json.dumps({"reachable": True, "ok": True, "auth_required": bool(ps.saw_challenge)}))
except Exception as exc:
    msg = str(exc)
    low = msg.lower()
    is_auth_err = ("auth" in low or "password" in low or "invalid" in low)
    print(json.dumps({
        "reachable": True,
        "ok": False,
        "auth_required": True,
        "reason": "Authentication invalid" if is_auth_err else msg,
    }))
finally:
    try:
        raw.close()
    except Exception:
        pass
"""


def _probe_esphome_ota_auth(
    host: str,
    password: str,
    *,
    port: int = 3232,
    esphome_bin: Optional[str] = None,
    timeout_s: float = 3.5,
) -> dict[str, Any]:
    """Perform safe TCP/3232 ESPHome OTA auth handshake without transmitting firmware."""
    venv_py: Optional[Path] = None
    if esphome_bin:
        cand = Path(esphome_bin).parent / "python"
        if cand.is_file() and os.access(cand, os.X_OK):
            venv_py = cand
    if venv_py is None:
        fixed_py = Path("/opt/esphome-venv/bin/python")
        if fixed_py.is_file() and os.access(fixed_py, os.X_OK):
            venv_py = fixed_py

    if venv_py is not None:
        try:
            proc = subprocess.run(
                [str(venv_py), "-c", _OTA_PROBE_HELPER_SCRIPT],
                input=json.dumps({"host": host, "port": port, "password": password, "timeout_s": timeout_s}),
                capture_output=True,
                text=True,
                timeout=max(5.0, timeout_s + 3.0),
            )
            out_lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
            if out_lines:
                parsed = json.loads(out_lines[-1])
                if isinstance(parsed, dict) and "reachable" in parsed:
                    return parsed
        except Exception as exc:
            logging.debug("OTA_VENV_PROBE_FALLBACK detail=%s", exc)

    # Pure-Python ESPHome OTA v2 auth handshake fallback
    try:
        with socket.create_connection((host, port), timeout=timeout_s) as sock:
            sock.settimeout(timeout_s)
            sock.sendall(b"\x6c\x26\xf7\x5c\x45\x03")

            def _recv_exact(n: int) -> bytes:
                buf = b""
                while len(buf) < n:
                    chunk = sock.recv(n - len(buf))
                    if not chunk:
                        raise EOFError("Connection closed during OTA handshake")
                    buf += chunk
                return buf

            hdr = _recv_exact(2)
            if hdr[0] != 0x00:
                return {"reachable": True, "ok": False, "auth_required": True, "reason": f"Unexpected OTA header byte 0x{hdr[0]:02x}"}
            nxt = _recv_exact(1)[0]
            if nxt == 0x40:  # RESPONSE_HEADER_OK
                nxt = _recv_exact(1)[0]
            if nxt == 0x41:  # RESPONSE_AUTH_OK (no password on device)
                return {"reachable": True, "ok": True, "auth_required": False}
            if nxt in (0x01, 0x02):
                is_sha = nxt == 0x02
                nonce_len = 64 if is_sha else 32
                nonce = _recv_exact(nonce_len).decode("ascii", errors="ignore")
                cnonce = secrets.token_hex(32 if is_sha else 16)
                sock.sendall(cnonce.encode("ascii"))
                h = hashlib.sha256() if is_sha else hashlib.md5()
                h.update(password.encode("utf-8"))
                h.update(nonce.encode("utf-8"))
                h.update(cnonce.encode("utf-8"))
                sock.sendall(h.hexdigest().encode("ascii"))
                resp = _recv_exact(1)[0]
                if resp == 0x41:
                    return {"reachable": True, "ok": True, "auth_required": True}
                return {"reachable": True, "ok": False, "auth_required": True, "reason": "Authentication invalid"}
            return {"reachable": True, "ok": False, "auth_required": True, "reason": f"Unexpected OTA auth byte 0x{nxt:02x}"}
    except Exception as exc:
        return {"reachable": False, "ok": False, "auth_required": True, "reason": str(exc)}


def probe_ota_target_identity(
    target_host: str,
    known_sensors: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    host = str(target_host or "").strip()
    if not host:
        return {
            "target_device": "",
            "target_type": "ota",
            "readable": False,
            "detected_name": "",
            "mac": "",
            "chip": "",
            "firmware_version": "",
            "via": "",
            "reason": "Enter an OTA hostname or IP address first.",
        }

    detected_name, mac, via = _probe_esphome_native_api(host)
    chip = ""
    fw_ver = ""

    if not detected_name:
        http_name, http_via = _probe_esphome_http_title(host)
        if http_name:
            detected_name = http_name
            via = http_via

    norm_host = host.lower()
    norm_stem = norm_host[:-6] if norm_host.endswith(".local") else norm_host
    matched_sensor = None
    for s in known_sensors or []:
        ip_s = str(s.get("ip_address") or "").strip().lower()
        id_s = str(s.get("device_id") or "").strip().lower()
        nn_s = str(s.get("node_name") or "").strip().lower()
        if (ip_s and ip_s == norm_host) or (nn_s and nn_s == norm_stem) or (id_s and id_s == norm_stem):
            matched_sensor = s
            break

    if matched_sensor:
        chip = str(matched_sensor.get("chip") or "")
        fw_ver = str(matched_sensor.get("firmware_version") or "")
        if not detected_name:
            cand = str(matched_sensor.get("node_name") or matched_sensor.get("device_id") or "").strip()
            if cand:
                detected_name = cand
                via = "Sensor Fleet Registry (node IP/hostname match)"

    if mac and detected_name:
        _record_known_mac(mac, detected_name, chip=chip, firmware_version=fw_ver, via=via or "ota_probe")

    return {
        "target_device": host,
        "target_type": "ota",
        "readable": bool(detected_name),
        "detected_name": detected_name,
        "mac": mac,
        "chip": chip,
        "firmware_version": fw_ver,
        "via": via,
        "reason": "" if detected_name else f"No response from {host} on port 6053/80 (device may be offline or in deep sleep).",
    }


def probe_usb_target_identity(
    usb_port: str,
    known_sensors: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    port = str(usb_port or "").strip()
    if not port or not port.startswith("/dev/") or not Path(port).exists():
        return {
            "target_device": port,
            "target_type": "usb",
            "readable": False,
            "detected_name": "",
            "mac": "",
            "chip": "",
            "firmware_version": "",
            "via": "",
            "reason": f"USB serial port {port or '(none)'} was not found.",
        }

    detected_name = ""
    via = ""
    chip = ""
    mac = ""
    fw_ver = ""

    # 1. Non-intrusive brief serial log read (catches active ESPHome Hostname/MQTT logs)
    if pyserial is not None:
        try:
            ser = pyserial.Serial()
            ser.port = port
            ser.baudrate = 115200
            ser.timeout = 0.08
            ser.dtr = False
            ser.rts = False
            ser.open()
            try:
                buf = b""
                deadline = time.monotonic() + 0.45
                while time.monotonic() < deadline:
                    chunk = ser.read(512)
                    if chunk:
                        buf += chunk
                        if len(buf) >= 4096:
                            break
                if buf:
                    text = buf.decode("utf-8", errors="ignore")
                    serial_name = _extract_name_from_serial_text(text)
                    if serial_name:
                        detected_name = serial_name
                        via = "USB Serial Log"
            finally:
                ser.close()
        except Exception:
            pass

    # 2. Fast esptool probe: MAC + Chip + Partition Table + active esp_app_desc_t (~4KB total)
    esptool_cmd = _find_esptool_cmd()
    generic_proj_names = {"", "arduino", "arduino-lib-builder", "esp32", "esp-idf", "app-template"}
    if esptool_cmd is not None:
        with tempfile.TemporaryDirectory(prefix="soilprobe_") as tmpdir:
            pt_file = Path(tmpdir) / "pt.bin"
            ota_file = Path(tmpdir) / "otadata.bin"
            app_file = Path(tmpdir) / "appdesc.bin"
            try:
                proc_pt = subprocess.run(
                    [
                        *esptool_cmd,
                        "--chip",
                        "auto",
                        "--port",
                        port,
                        "--baud",
                        "460800",
                        "--before",
                        "default_reset",
                        "--after",
                        "no_reset",
                        "read_flash",
                        "0x8000",
                        "0x400",
                        str(pt_file),
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    timeout=10,
                )
                c1, m1 = _parse_esptool_chip_mac(proc_pt.stdout or "")
                chip = chip or c1
                mac = mac or m1

                app_offsets: list[int] = []
                otadata_offset: Optional[int] = None
                if proc_pt.returncode == 0 and pt_file.is_file():
                    parts = _parse_esp_partition_table(pt_file.read_bytes())
                    for p in parts:
                        if p["type"] == 0x01 and p["subtype"] == 0x00:
                            otadata_offset = int(p["offset"])
                        elif p["type"] == 0x00 and p["subtype"] in (0x00, 0x10, 0x11):
                            app_offsets.append(int(p["offset"]))
                if not app_offsets:
                    app_offsets = [0x10000]

                # Determine active OTA slot if otadata + multiple app partitions are present
                target_app_offset = app_offsets[0]
                if otadata_offset is not None and len(app_offsets) >= 2:
                    try:
                        proc_ota = subprocess.run(
                            [
                                *esptool_cmd,
                                "--chip",
                                "auto",
                                "--port",
                                port,
                                "--baud",
                                "460800",
                                "--before",
                                "no_reset",
                                "--after",
                                "no_reset",
                                "read_flash",
                                hex(otadata_offset),
                                "0x1020",
                                str(ota_file),
                            ],
                            stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,
                            text=True,
                            timeout=8,
                        )
                        if proc_ota.returncode == 0 and ota_file.is_file():
                            od = ota_file.read_bytes()
                            seqs: list[int] = []
                            for slot_off in (0, 0x1000):
                                if slot_off + 4 <= len(od):
                                    s_val = struct.unpack("<I", od[slot_off : slot_off + 4])[0]
                                    if 0 < s_val < 0xFFFFFFFF:
                                        seqs.append(s_val)
                            if seqs:
                                idx = (max(seqs) - 1) % len(app_offsets)
                                target_app_offset = app_offsets[idx]
                    except Exception:
                        pass

                proc_app = subprocess.run(
                    [
                        *esptool_cmd,
                        "--chip",
                        "auto",
                        "--port",
                        port,
                        "--baud",
                        "460800",
                        "--before",
                        "no_reset",
                        "--after",
                        "hard_reset",
                        "read_flash",
                        hex(target_app_offset + 0x20),
                        "0x100",
                        str(app_file),
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    timeout=8,
                )
                c2, m2 = _parse_esptool_chip_mac(proc_app.stdout or "")
                chip = chip or c2
                mac = mac or m2
                if proc_app.returncode == 0 and app_file.is_file():
                    proj, ver = _parse_esp_app_desc(app_file.read_bytes())
                    if ver:
                        fw_ver = ver
                    if not detected_name and proj and proj.lower() not in generic_proj_names:
                        detected_name = proj
                        via = "USB Flash App Descriptor"
            except Exception as exc:
                logging.debug("ESPTOOL_USB_PROBE_WARN port=%s detail=%s", port, exc)

    # 3. Consult known MAC registry (populated on prior probes & flashes)
    if mac:
        if detected_name:
            _record_known_mac(mac, detected_name, chip=chip, firmware_version=fw_ver, via=via or "usb_probe")
        else:
            known = _load_known_macs().get(mac)
            if known and known.get("node_name"):
                detected_name = str(known["node_name"])
                chip = chip or str(known.get("chip") or "")
                fw_ver = fw_ver or str(known.get("firmware_version") or "")
                via = "USB Chip MAC Registry"

    if not detected_name and mac and known_sensors:
        for s in known_sensors:
            s_mac = _normalize_mac(str(s.get("mac_address") or s.get("mac") or ""))
            if s_mac and s_mac == mac:
                detected_name = str(s.get("node_name") or s.get("device_id") or "")
                via = "Sensor Fleet MAC Match"
                break

    reason = ""
    if not detected_name:
        if mac:
            reason = f"Read hardware MAC {mac}" + (f" ({chip})" if chip else "") + ", but current Arduino/blank firmware does not embed an ESPHome node name."
        else:
            reason = f"Could not read an ESPHome node name from {port} (device may be blank or held in reset)."

    return {
        "target_device": port,
        "target_type": "usb",
        "readable": bool(detected_name),
        "detected_name": detected_name,
        "mac": mac,
        "chip": chip,
        "firmware_version": fw_ver,
        "via": via,
        "reason": reason,
    }


def probe_target_device_identity(
    target_device: str,
    *,
    expected_name: str = "",
    known_sensors: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    target = str(target_device or "").strip()
    expected = str(expected_name or "").strip()
    if target.startswith("/dev/"):
        res = probe_usb_target_identity(target, known_sensors=known_sensors)
    else:
        res = probe_ota_target_identity(target, known_sensors=known_sensors)
    detected = str(res.get("detected_name") or "").strip()
    mismatch = bool(detected and expected and detected.lower() != expected.lower())
    return {
        "status": "ok",
        **res,
        "expected_name": expected,
        "name_mismatch": mismatch,
    }


def get_device_yaml_for_node(device_id: str, chip: str = "") -> dict[str, Any]:
    """Locate saved YAML for device_id in /data/esphome or synthesize from built-in preset (!secret intact)."""
    clean_id = str(device_id or "").strip() or "moisture1"
    saved = list_saved_device_yamls()
    norm_target = clean_id.lower()
    norm_alt = norm_target.replace("_", "-")

    for item in saved:
        fname = str(item.get("filename") or "")
        stem = Path(fname).stem.lower()
        content = str(item.get("content") or "")
        node = extract_yaml_node_name(content, fname).lower()
        if node in (norm_target, norm_alt) or stem in (norm_target, norm_alt):
            return {
                "filename": fname,
                "matched_saved": True,
                "source_label": f"Saved ({fname})",
                "content": content,
            }

    presets = {p["id"]: p for p in get_builtin_presets()}
    chip_low = str(chip or "").lower()
    if norm_target in ("device1", "device-1"):
        preset = presets["device1_s3"]
        content = preset["content"]
    elif norm_target in ("esphome-camera", "esphome_camera"):
        preset = presets["esphome_camera"]
        content = preset["content"]
    elif "c3" in chip_low or "c3" in norm_target:
        preset = presets["moisture_c3"]
        sec_key = re.sub(r"[^a-zA-Z0-9_]", "_", clean_id)
        content = (
            preset["content"]
            .replace("device_name: c3-moisture4", f"device_name: {clean_id.replace('_', '-')}")
            .replace("!secret c3_moisture4_api_key", f"!secret {sec_key}_api_key")
            .replace("!secret c3_moisture4_ota_password", f"!secret {sec_key}_ota_password")
            .replace("!secret c3_moisture4_wifi_ssid", f"!secret {sec_key}_wifi_ssid")
            .replace("!secret c3_moisture4_wifi_password", f"!secret {sec_key}_wifi_password")
        )
    else:
        preset = presets["moisture_s3"]
        sec_key = re.sub(r"[^a-zA-Z0-9_]", "_", clean_id)
        content = (
            preset["content"]
            .replace("device_name: moisture4", f"device_name: {clean_id.replace('_', '-')}")
            .replace("!secret moisture4_api_key", f"!secret {sec_key}_api_key")
            .replace("!secret moisture4_ota_password", f"!secret {sec_key}_ota_password")
            .replace("!secret moisture4_wifi_ssid", f"!secret {sec_key}_wifi_ssid")
            .replace("!secret moisture4_wifi_password", f"!secret {sec_key}_wifi_password")
        )

    safe_fname = f"{clean_id.replace(' ', '_')}.yaml"
    return {
        "filename": safe_fname,
        "matched_saved": False,
        "source_label": f"Template ({preset['filename']})",
        "content": content,
    }


def get_builtin_presets() -> list[dict[str, str]]:
    prefix = _cfg.MQTT_TOPIC_PREFIX or "tumi"
    tz_name = _cfg.DISPLAY_TZ_NAME or "America/Los_Angeles"
    default_fw = f"{_cfg.APP_VERSION}-r1"
    s3_moisture_yaml = f"""# Bare Seeed Studio XIAO ESP32-S3 Soil Moisture Node (Deep Sleep)
substitutions:
  device_name: moisture4
  firmware_version: "{default_fw}"
  sleep_minutes: "30"
  run_duration: 5min
  dry_voltage: "2.45"
  wet_voltage: "1.05"
  battery_divider_installed: "false"  # Set "true" if 2x100kOhm LiPo divider wired to GPIO2 (A1)

globals:
  - id: moisture_published
    type: bool
    restore_value: no
    initial_value: "false"
  - id: sleep_allowed
    type: bool
    restore_value: no
    initial_value: "true"
  - id: diag_sensor_present
    type: bool
    restore_value: no
    initial_value: 'false'
  - id: diag_stable_cnt
    type: int
    restore_value: no
    initial_value: '0'
  - id: diag_prev_v
    type: float
    restore_value: no
    initial_value: '-1.0'
  - id: diag_reason
    type: std::string
    restore_value: no
    initial_value: '"settling_check"'

script:
  - id: sleep_checker
    mode: restart
    then:
      - if:
          condition:
            and:
              - mqtt.connected:
              - lambda: 'return id(moisture_published);'
          then:
            - if:
                condition:
                  lambda: 'return id(sleep_allowed);'
                then:
                  - lambda: |-
                      ESP_LOGI("${{device_name}}", "Sleep allowed, entering deep sleep for ${{sleep_minutes}}min");
                  - deep_sleep.enter:
                      id: deep_sleep_control
                else:
                  - lambda: |-
                      ESP_LOGI("${{device_name}}", "Sleep prevented (Keep Awake active), staying awake for maintenance/OTA");
          else:
            - delay: 1s
            - script.execute: sleep_checker

time:
  - platform: sntp
    id: sntp_time
    timezone: {tz_name}

esphome:
  name: "${{device_name}}"
  friendly_name: "${{device_name}}"
  compile_process_limit: 1
  on_boot:
    priority: -100
    then:
      - delay: 500ms
      - script.execute: sleep_checker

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
  ssid: !secret moisture4_wifi_ssid
  password: !secret moisture4_wifi_password
  ap:
    ssid: "${{device_name}} Fallback Hotspot"
    password: "CRzHPuZroO4P"

captive_portal:

web_server:
  port: 80
  auth:
    username: !secret webserver_username
    password: !secret webserver_password

deep_sleep:
  id: deep_sleep_control
  run_duration: ${{run_duration}}
  sleep_duration: ${{sleep_minutes}}min

button:
  - platform: restart
    name: "${{device_name}} Restart"
    id: node_restart_btn
    icon: mdi:restart

  - platform: template
    name: "${{device_name}} Refresh WiFi Signal"
    id: refresh_wifi_signal_btn
    icon: mdi:wifi-sync
    on_press:
      - component.update: wifi_rssi_dbm
      - delay: 50ms
      - if:
          condition:
            mqtt.connected:
          then:
            - mqtt.publish_json:
                topic: "{prefix}/${{device_name}}/signal"
                payload: |-
                  root["device_id"] = "${{device_name}}";
                  root["node_name"] = App.get_name().c_str();
                  root["firmware_version"] = "${{firmware_version}}";
                  root["chip"] = "XIAO ESP32-S3";
                  root["rssi_dbm"] = (int) round(id(wifi_rssi_dbm).state);
                  if (id(wifi_ip_addr).has_state()) {{
                    root["ip_address"] = id(wifi_ip_addr).state;
                  }}
                  root["source"] = "button";

mqtt:
  broker: !secret mqtt_broker
  port: !secret mqtt_port
  username: !secret mqtt_username
  password: !secret mqtt_password
  log_topic: "{prefix}/${{device_name}}/debug"
  on_message:
    - topic: "{prefix}/${{device_name}}/deep_sleep"
      payload: "OFF"
      then:
        - deep_sleep.prevent: deep_sleep_control
        - lambda: |-
            id(sleep_allowed) = false;
            ESP_LOGI("${{device_name}}", "MQTT: deep sleep prevented (Keep Awake active)");
    - topic: "{prefix}/${{device_name}}/deep_sleep"
      payload: "ON"
      then:
        - deep_sleep.allow: deep_sleep_control
        - lambda: |-
            id(sleep_allowed) = true;
            ESP_LOGI("${{device_name}}", "MQTT: deep sleep allowed");
    - topic: "{prefix}/${{device_name}}/sleep_now"
      payload: "ON"
      then:
        - lambda: |-
            ESP_LOGI("${{device_name}}", "MQTT: sleep_now received, entering deep sleep");
        - delay: 1500ms
        - deep_sleep.enter: deep_sleep_control
    - topic: "{prefix}/${{device_name}}/read_now"
      then:
        - component.update: wifi_rssi_dbm
        - component.update: board_temp_c
        - component.update: soil_voltage_v
    - topic: "{prefix}/${{device_name}}/restart"
      then:
        - lambda: |-
            ESP_LOGI("${{device_name}}", "MQTT: restart command received");
        - delay: 250ms
        - button.press: node_restart_btn
    - topic: "{prefix}/${{device_name}}/rssi_request"
      then:
        - component.update: wifi_rssi_dbm
        - delay: 50ms
        - mqtt.publish_json:
            topic: "{prefix}/${{device_name}}/signal"
            payload: |-
              root["device_id"] = "${{device_name}}";
              root["node_name"] = App.get_name().c_str();
              root["firmware_version"] = "${{firmware_version}}";
              root["chip"] = "XIAO ESP32-S3";
              root["rssi_dbm"] = (int) round(id(wifi_rssi_dbm).state);
              if (id(wifi_ip_addr).has_state()) {{
                root["ip_address"] = id(wifi_ip_addr).state;
              }}
              root["source"] = "on_demand";

sensor:
  - platform: wifi_signal
    name: "WiFi Signal"
    id: wifi_rssi_dbm
    update_interval: 15s

  - platform: internal_temperature
    name: "Board Temperature"
    id: board_temp_c
    internal: true
    update_interval: 15s

  - platform: template
    name: "Temperature"
    id: temp_f
    unit_of_measurement: "°F"
    device_class: temperature
    state_class: measurement
    accuracy_decimals: 1
    update_interval: 15s
    lambda: |-
      if (isnan(id(board_temp_c).state)) {{
        return NAN;
      }}
      return (id(board_temp_c).state * 9.0f / 5.0f) + 32.0f;

  - platform: adc
    pin: GPIO1
    name: "Soil Moisture Voltage"
    id: soil_voltage_v
    attenuation: 12db
    samples: 8
    update_interval: 10s
    on_value:
      then:
        - lambda: |-
            float dv = (id(diag_prev_v) >= 0.0f) ? fabsf(x - id(diag_prev_v)) : 0.0f;
            id(diag_prev_v) = x;
            if (std::isnan(x) || x < 0.40f) {{
              id(diag_sensor_present) = false;
              id(diag_stable_cnt) = 0;
              id(diag_reason) = "adc_below_floor";
              id(moisture_state_text).publish_state("No moisture sensor");
              ESP_LOGW("${{device_name}}", "[DIAG] No moisture sensor detected on GPIO1 (ADC=%.3f V < 0.40 V)", x);
            }} else if (dv > 0.25f) {{
              id(diag_sensor_present) = false;
              id(diag_stable_cnt) = 0;
              id(diag_reason) = "floating_noise";
              id(moisture_state_text).publish_state("No moisture sensor");
              ESP_LOGW("${{device_name}}", "[DIAG] Floating open-pin ADC noise on GPIO1 (dv=%.3f V) -> No moisture sensor", dv);
            }} else {{
              if (id(diag_stable_cnt) < 10) id(diag_stable_cnt) += 1;
              if (id(diag_stable_cnt) >= 4) {{
                id(diag_sensor_present) = true;
                id(diag_reason) = "ok";
                id(moisture_state_text).publish_state((x > 2.20f) ? "dry" : ((x > 1.54f) ? "moist" : "wet"));
              }} else {{
                id(diag_sensor_present) = false;
                id(diag_reason) = "settling_check";
                id(moisture_state_text).publish_state("No moisture sensor");
              }}
            }}
        - wait_until:
            mqtt.connected:
        - mqtt.publish_json:
            topic: "{prefix}/${{device_name}}/moisture"
            payload: |-
              root["device_id"] = "${{device_name}}";
              root["node_name"] = App.get_name().c_str();
              root["firmware_version"] = "${{firmware_version}}";
              root["chip"] = "XIAO ESP32-S3";
              root["voltage"] = roundf(x * 1000.0f) / 1000.0f;
              root["sensor_present"] = id(diag_sensor_present);
              root["diag_reason"] = id(diag_reason);
              root["level"] = id(diag_sensor_present) ? ((x > 2.20f) ? "dry" : ((x > 1.54f) ? "moist" : "wet")) : "no_sensor";
              root["source"] = "esphome";
              if (!isnan(id(wifi_rssi_dbm).state)) {{
                root["rssi_dbm"] = (int) round(id(wifi_rssi_dbm).state);
              }}
              if (!isnan(id(board_temp_c).state)) {{
                float tc = id(board_temp_c).state;
                root["temp_c"] = roundf(tc * 10.0f) / 10.0f;
                root["temp_f"] = roundf(((tc * 9.0f / 5.0f) + 32.0f) * 10.0f) / 10.0f;
              }}
              if (id(wifi_ip_addr).has_state()) {{
                root["ip_address"] = id(wifi_ip_addr).state;
              }}
        - lambda: |-
            id(moisture_published) = true;
        - script.execute: sleep_checker

text_sensor:
  - platform: wifi_info
    ip_address:
      name: "${{device_name}} IP Address"
      id: wifi_ip_addr
  - platform: template
    name: "Moisture State"
    id: moisture_state_text
    icon: "mdi:water-check"
"""

    c3_moisture_yaml = f"""# Bare Seeed Studio XIAO ESP32-C3 Soil Moisture Node (RISC-V)
substitutions:
  device_name: c3-moisture4
  firmware_version: "{default_fw}"
  sleep_minutes: "30"
  run_duration: 5min

globals:
  - id: moisture_published
    type: bool
    restore_value: no
    initial_value: "false"
  - id: sleep_allowed
    type: bool
    restore_value: no
    initial_value: "true"
  - id: diag_sensor_present
    type: bool
    restore_value: no
    initial_value: 'false'
  - id: diag_stable_cnt
    type: int
    restore_value: no
    initial_value: '0'
  - id: diag_prev_v
    type: float
    restore_value: no
    initial_value: '-1.0'
  - id: diag_reason
    type: std::string
    restore_value: no
    initial_value: '"settling_check"'

script:
  - id: sleep_checker
    mode: restart
    then:
      - if:
          condition:
            and:
              - mqtt.connected:
              - lambda: 'return id(moisture_published);'
          then:
            - if:
                condition:
                  lambda: 'return id(sleep_allowed);'
                then:
                  - lambda: |-
                      ESP_LOGI("${{device_name}}", "Sleep allowed, entering deep sleep for ${{sleep_minutes}}min");
                  - deep_sleep.enter:
                      id: deep_sleep_control
                else:
                  - lambda: |-
                      ESP_LOGI("${{device_name}}", "Sleep prevented (Keep Awake active), staying awake for maintenance/OTA");
          else:
            - delay: 1s
            - script.execute: sleep_checker

time:
  - platform: sntp
    id: sntp_time
    timezone: {tz_name}

esphome:
  name: "${{device_name}}"
  friendly_name: "${{device_name}}"
  compile_process_limit: 1
  on_boot:
    priority: -100
    then:
      - delay: 500ms
      - script.execute: sleep_checker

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
  ssid: !secret c3_moisture4_wifi_ssid
  password: !secret c3_moisture4_wifi_password
  ap:
    ssid: "${{device_name}} Fallback Hotspot"
    password: "CRzHPuZroO4P"

captive_portal:

web_server:
  port: 80
  auth:
    username: !secret webserver_username
    password: !secret webserver_password

deep_sleep:
  id: deep_sleep_control
  run_duration: ${{run_duration}}
  sleep_duration: ${{sleep_minutes}}min

button:
  - platform: restart
    name: "${{device_name}} Restart"
    id: node_restart_btn
    icon: mdi:restart

  - platform: template
    name: "${{device_name}} Refresh WiFi Signal"
    id: refresh_wifi_signal_btn
    icon: mdi:wifi-sync
    on_press:
      - component.update: wifi_rssi_dbm
      - delay: 50ms
      - if:
          condition:
            mqtt.connected:
          then:
            - mqtt.publish_json:
                topic: "{prefix}/${{device_name}}/signal"
                payload: |-
                  root["device_id"] = "${{device_name}}";
                  root["node_name"] = App.get_name().c_str();
                  root["firmware_version"] = "${{firmware_version}}";
                  root["chip"] = "XIAO ESP32-C3";
                  root["rssi_dbm"] = (int) round(id(wifi_rssi_dbm).state);
                  if (id(wifi_ip_addr).has_state()) {{
                    root["ip_address"] = id(wifi_ip_addr).state;
                  }}
                  root["source"] = "button";

mqtt:
  broker: !secret mqtt_broker
  port: !secret mqtt_port
  username: !secret mqtt_username
  password: !secret mqtt_password
  log_topic: "{prefix}/${{device_name}}/debug"
  on_message:
    - topic: "{prefix}/${{device_name}}/deep_sleep"
      payload: "OFF"
      then:
        - deep_sleep.prevent: deep_sleep_control
        - lambda: |-
            id(sleep_allowed) = false;
            ESP_LOGI("${{device_name}}", "MQTT: deep sleep prevented (Keep Awake active)");
    - topic: "{prefix}/${{device_name}}/deep_sleep"
      payload: "ON"
      then:
        - deep_sleep.allow: deep_sleep_control
        - lambda: |-
            id(sleep_allowed) = true;
            ESP_LOGI("${{device_name}}", "MQTT: deep sleep allowed");
    - topic: "{prefix}/${{device_name}}/sleep_now"
      payload: "ON"
      then:
        - lambda: |-
            ESP_LOGI("${{device_name}}", "MQTT: sleep_now received, entering deep sleep");
        - delay: 1500ms
        - deep_sleep.enter: deep_sleep_control
    - topic: "{prefix}/${{device_name}}/read_now"
      then:
        - component.update: wifi_rssi_dbm
        - component.update: board_temp_c
        - component.update: soil_voltage_v
    - topic: "{prefix}/${{device_name}}/restart"
      then:
        - lambda: |-
            ESP_LOGI("${{device_name}}", "MQTT: restart command received");
        - delay: 250ms
        - button.press: node_restart_btn
    - topic: "{prefix}/${{device_name}}/rssi_request"
      then:
        - component.update: wifi_rssi_dbm
        - delay: 50ms
        - mqtt.publish_json:
            topic: "{prefix}/${{device_name}}/signal"
            payload: |-
              root["device_id"] = "${{device_name}}";
              root["node_name"] = App.get_name().c_str();
              root["firmware_version"] = "${{firmware_version}}";
              root["chip"] = "XIAO ESP32-C3";
              root["rssi_dbm"] = (int) round(id(wifi_rssi_dbm).state);
              if (id(wifi_ip_addr).has_state()) {{
                root["ip_address"] = id(wifi_ip_addr).state;
              }}
              root["source"] = "on_demand";

text_sensor:
  - platform: wifi_info
    ip_address:
      name: "${{device_name}} IP Address"
      id: wifi_ip_addr
  - platform: template
    name: "Moisture State"
    id: moisture_state_text
    icon: "mdi:water-check"

sensor:
  - platform: wifi_signal
    name: "WiFi Signal"
    id: wifi_rssi_dbm
    update_interval: 15s

  - platform: internal_temperature
    name: "Board Temperature"
    id: board_temp_c
    internal: true
    update_interval: 15s

  - platform: template
    name: "Temperature"
    id: temp_f
    unit_of_measurement: "°F"
    device_class: temperature
    state_class: measurement
    accuracy_decimals: 1
    update_interval: 15s
    lambda: |-
      if (isnan(id(board_temp_c).state)) {{
        return NAN;
      }}
      return (id(board_temp_c).state * 9.0f / 5.0f) + 32.0f;

  - platform: adc
    pin: GPIO3
    name: "Soil Moisture Voltage"
    id: soil_voltage_v
    attenuation: 12db
    samples: 8
    update_interval: 10s
    on_value:
      then:
        - lambda: |-
            float dv = (id(diag_prev_v) >= 0.0f) ? fabsf(x - id(diag_prev_v)) : 0.0f;
            id(diag_prev_v) = x;
            if (std::isnan(x) || x < 0.40f) {{
              id(diag_sensor_present) = false;
              id(diag_stable_cnt) = 0;
              id(diag_reason) = "adc_below_floor";
              id(moisture_state_text).publish_state("No moisture sensor");
            }} else if (dv > 0.25f) {{
              id(diag_sensor_present) = false;
              id(diag_stable_cnt) = 0;
              id(diag_reason) = "floating_noise";
              id(moisture_state_text).publish_state("No moisture sensor");
            }} else {{
              if (id(diag_stable_cnt) < 10) id(diag_stable_cnt) += 1;
              if (id(diag_stable_cnt) >= 4) {{
                id(diag_sensor_present) = true;
                id(diag_reason) = "ok";
                id(moisture_state_text).publish_state((x > 2.20f) ? "dry" : ((x > 1.54f) ? "moist" : "wet"));
              }} else {{
                id(diag_sensor_present) = false;
                id(diag_reason) = "settling_check";
                id(moisture_state_text).publish_state("No moisture sensor");
              }}
            }}
        - wait_until:
            mqtt.connected:
        - mqtt.publish_json:
            topic: "{prefix}/${{device_name}}/moisture"
            payload: |-
              root["device_id"] = "${{device_name}}";
              root["node_name"] = App.get_name().c_str();
              root["firmware_version"] = "${{firmware_version}}";
              root["chip"] = "XIAO ESP32-C3";
              root["voltage"] = roundf(x * 1000.0f) / 1000.0f;
              root["sensor_present"] = id(diag_sensor_present);
              root["diag_reason"] = id(diag_reason);
              root["level"] = id(diag_sensor_present) ? ((x > 2.20f) ? "dry" : ((x > 1.54f) ? "moist" : "wet")) : "no_sensor";
              root["source"] = "esphome";
              if (!isnan(id(wifi_rssi_dbm).state)) {{
                root["rssi_dbm"] = (int) round(id(wifi_rssi_dbm).state);
              }}
              if (!isnan(id(board_temp_c).state)) {{
                float tc = id(board_temp_c).state;
                root["temp_c"] = roundf(tc * 10.0f) / 10.0f;
                root["temp_f"] = roundf(((tc * 9.0f / 5.0f) + 32.0f) * 10.0f) / 10.0f;
              }}
              if (id(wifi_ip_addr).has_state()) {{
                root["ip_address"] = id(wifi_ip_addr).state;
              }}
        - lambda: |-
            id(moisture_published) = true;
        - script.execute: sleep_checker
"""

    device1_yaml = f"""# device1 — XIAO ESP32-S3 + Grove Base + AHT20 + Capacitive Soil + PIR
substitutions:
  device_name: device1
  firmware_version: "{default_fw}"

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
  ssid: !secret device1_wifi_ssid
  password: !secret device1_wifi_password
  ap:
    ssid: "${{device_name}} Fallback Hotspot"
    password: "CRzHPuZroO4P"

captive_portal:

web_server:
  port: 80
  auth:
    username: !secret webserver_username
    password: !secret webserver_password

button:
  - platform: restart
    name: "${{device_name}} Restart"
    id: node_restart_btn
    icon: mdi:restart

  - platform: template
    name: "${{device_name}} Refresh WiFi Signal"
    id: refresh_wifi_signal_btn
    icon: mdi:wifi-sync
    on_press:
      - component.update: wifi_rssi_dbm
      - delay: 50ms
      - if:
          condition:
            mqtt.connected:
          then:
            - mqtt.publish_json:
                topic: "{prefix}/${{device_name}}/signal"
                payload: |-
                  root["device_id"] = "${{device_name}}";
                  root["node_name"] = App.get_name().c_str();
                  root["firmware_version"] = "${{firmware_version}}";
                  root["chip"] = "XIAO ESP32-S3";
                  root["rssi_dbm"] = (int) round(id(wifi_rssi_dbm).state);
                  if (id(wifi_ip_addr).has_state()) {{
                    root["ip_address"] = id(wifi_ip_addr).state;
                  }}
                  root["source"] = "button";

mqtt:
  broker: !secret mqtt_broker
  port: !secret mqtt_port
  username: !secret mqtt_username
  password: !secret mqtt_password
  log_topic: "{prefix}/${{device_name}}/debug"
  on_message:
    - topic: "{prefix}/${{device_name}}/read_now"
      then:
        - component.update: wifi_rssi_dbm
        - component.update: aht20_bus_hub
        - component.update: board_temp_c
        - component.update: soil_voltage_v
    - topic: "{prefix}/${{device_name}}/restart"
      then:
        - lambda: |-
            ESP_LOGI("${{device_name}}", "MQTT: restart command received");
        - delay: 250ms
        - button.press: node_restart_btn
    - topic: "{prefix}/${{device_name}}/rssi_request"
      then:
        - component.update: wifi_rssi_dbm
        - delay: 50ms
        - mqtt.publish_json:
            topic: "{prefix}/${{device_name}}/signal"
            payload: |-
              root["device_id"] = "${{device_name}}";
              root["node_name"] = App.get_name().c_str();
              root["firmware_version"] = "${{firmware_version}}";
              root["chip"] = "XIAO ESP32-S3";
              root["rssi_dbm"] = (int) round(id(wifi_rssi_dbm).state);
              if (id(wifi_ip_addr).has_state()) {{
                root["ip_address"] = id(wifi_ip_addr).state;
              }}
              root["source"] = "on_demand";

globals:
  - id: diag_sensor_present
    type: bool
    restore_value: no
    initial_value: 'false'
  - id: diag_stable_cnt
    type: int
    restore_value: no
    initial_value: '0'
  - id: diag_prev_v
    type: float
    restore_value: no
    initial_value: '-1.0'
  - id: diag_reason
    type: std::string
    restore_value: no
    initial_value: '"settling_check"'

text_sensor:
  - platform: wifi_info
    ip_address:
      name: "${{device_name}} IP Address"
      id: wifi_ip_addr
  - platform: template
    name: "Moisture State"
    id: moisture_state_text
    icon: "mdi:water-check"

sensor:
  - platform: wifi_signal
    name: "WiFi Signal"
    id: wifi_rssi_dbm
    update_interval: 15s

  - platform: internal_temperature
    name: "Board Temperature"
    id: board_temp_c
    internal: true
    update_interval: 15s

  - platform: aht10
    id: aht20_bus_hub
    i2c_id: bus_a
    variant: AHT20
    address: 0x38
    update_interval: 15s
    temperature:
      name: "AHT20 Temperature"
      id: aht20_temp_c
      internal: true
      on_value:
        - if:
            condition:
              and:
                - mqtt.connected:
                - lambda: 'return !isnan(x);'
            then:
              - mqtt.publish_json:
                  topic: "{prefix}/${{device_name}}/temperature"
                  payload: |-
                    root["device_id"] = "${{device_name}}";
                    root["node_name"] = App.get_name().c_str();
                    root["firmware_version"] = "${{firmware_version}}";
                    root["temp_c"] = roundf(x * 10.0f) / 10.0f;
                    root["temp_f"] = roundf(((x * 9.0f / 5.0f) + 32.0f) * 10.0f) / 10.0f;
                    root["unit"] = "F";
                    root["source"] = "aht20";
    humidity:
      name: "AHT20 Humidity"
      id: aht20_humidity
      internal: true

  - platform: template
    name: "Temperature"
    id: temp_f
    unit_of_measurement: "°F"
    device_class: temperature
    state_class: measurement
    accuracy_decimals: 1
    update_interval: 15s
    lambda: |-
      float tc = !isnan(id(aht20_temp_c).state) ? id(aht20_temp_c).state : id(board_temp_c).state;
      if (isnan(tc)) {{
        return NAN;
      }}
      return (tc * 9.0f / 5.0f) + 32.0f;

  - platform: adc
    pin: GPIO8
    name: "Soil Moisture Voltage"
    id: soil_voltage_v
    attenuation: 12db
    samples: 8
    update_interval: 15s
    on_value:
      then:
        - lambda: |-
            float dv = (id(diag_prev_v) >= 0.0f) ? fabsf(x - id(diag_prev_v)) : 0.0f;
            id(diag_prev_v) = x;
            if (std::isnan(x) || x < 0.40f) {{
              id(diag_sensor_present) = false;
              id(diag_stable_cnt) = 0;
              id(diag_reason) = "adc_below_floor";
              id(moisture_state_text).publish_state("No moisture sensor");
            }} else if (dv > 0.25f) {{
              id(diag_sensor_present) = false;
              id(diag_stable_cnt) = 0;
              id(diag_reason) = "floating_noise";
              id(moisture_state_text).publish_state("No moisture sensor");
            }} else {{
              if (id(diag_stable_cnt) < 10) id(diag_stable_cnt) += 1;
              if (id(diag_stable_cnt) >= 4) {{
                id(diag_sensor_present) = true;
                id(diag_reason) = "ok";
                id(moisture_state_text).publish_state((x > 2.20f) ? "dry" : ((x > 1.54f) ? "moist" : "wet"));
              }} else {{
                id(diag_sensor_present) = false;
                id(diag_reason) = "settling_check";
                id(moisture_state_text).publish_state("No moisture sensor");
              }}
            }}
        - mqtt.publish_json:
            topic: "{prefix}/${{device_name}}/moisture"
            payload: |-
              root["device_id"] = "${{device_name}}";
              root["node_name"] = App.get_name().c_str();
              root["firmware_version"] = "${{firmware_version}}";
              root["chip"] = "XIAO ESP32-S3";
              root["voltage"] = roundf(x * 1000.0f) / 1000.0f;
              root["sensor_present"] = id(diag_sensor_present);
              root["diag_reason"] = id(diag_reason);
              root["level"] = id(diag_sensor_present) ? ((x > 2.20f) ? "dry" : ((x > 1.54f) ? "moist" : "wet")) : "no_sensor";
              root["source"] = "esphome";
              if (!isnan(id(wifi_rssi_dbm).state)) {{
                root["rssi_dbm"] = (int) round(id(wifi_rssi_dbm).state);
              }}
              if (!isnan(id(aht20_temp_c).state) || !isnan(id(board_temp_c).state)) {{
                float tc = !isnan(id(aht20_temp_c).state) ? id(aht20_temp_c).state : id(board_temp_c).state;
                root["temp_c"] = roundf(tc * 10.0f) / 10.0f;
                root["temp_f"] = roundf(((tc * 9.0f / 5.0f) + 32.0f) * 10.0f) / 10.0f;
              }}
              if (id(wifi_ip_addr).has_state()) {{
                root["ip_address"] = id(wifi_ip_addr).state;
              }}
"""

    esphome_camera_yaml = """# esphome-camera — Seeed Studio XIAO ESP32-S3 Sense Camera + SSD1306 OLED + PIR + Button
substitutions:
  device_name: esphome-camera
  firmware_version: "__DEFAULT_FW__"

esphome:
  name: "${device_name}"
  friendly_name: "${device_name}"
  min_version: 2025.5.0
  name_add_mac_suffix: false
  platformio_options:
    build_flags: -DBOARD_HAS_PSRAM
    board_build.arduino.memory_type: qio_opi
    board_build.flash_size: 8MB
  on_boot:
    priority: -100
    then:
      - lambda: |-
          if (!std::isnan(id(cam_brightness).state)) {
            id(xiao_cam).set_brightness((int) id(cam_brightness).state);
          }
          if (!std::isnan(id(cam_contrast).state)) {
            id(xiao_cam).set_contrast((int) id(cam_contrast).state);
          }
          if (!std::isnan(id(cam_saturation).state)) {
            id(xiao_cam).set_saturation((int) id(cam_saturation).state);
          }
          id(xiao_cam).set_vertical_flip(id(cam_vflip).state);
          id(xiao_cam).set_horizontal_mirror(id(cam_hmirror).state);
          id(xiao_cam).update_camera_parameters();

esp32:
  board: esp32-s3-devkitc-1
  variant: ESP32S3
  framework:
    type: arduino

psram:
  mode: octal
  speed: 80MHz

# Deep sleep configuration: wake briefly, subscribe/display, then sleep 15 min
#deep_sleep:
#  id: deep_sleep_cam
#  run_duration: 60s      # time awake after each boot
#  sleep_duration: 15min  # deep sleep duration between boots

# Enable logging (INFO keeps mqtt log_topic responsive without camera debug flooding)
logger:
  level: INFO

# Enable Home Assistant API
api:
  encryption:
    key: !secret esph-camera_api_key

ota:
  - platform: esphome
    password: !secret esph-camera_ota_password

wifi:
  ssid: !secret esph-camera_wifi_ssid
  password: !secret esph-camera_wifi_password

  # Enable fallback hotspot (captive portal) in case wifi connection fails
  ap:
    ssid: "Esphome-Camera Fallback Hotspot"
    password: !secret esph-camera_ap_password

captive_portal:

web_server:
  port: 80
  auth:
    username: !secret webserver_username
    password: !secret webserver_password

# Two dedicated ESP32-S3 hardware I2C buses (OLED display + OV2640 camera)
i2c:
  - id: oled_i2c
    sda: GPIO5
    scl: GPIO6
    scan: true
  - id: camera_i2c
    sda: GPIO40
    scl: GPIO39
    scan: false

# ESP32 Camera Web Server (for MJPEG stream and snapshots)
esp32_camera_web_server:
  - port: 8080
    mode: stream
  - port: 8081
    mode: snapshot

# ESP32 Camera configuration (adjust pins for your camera module)
esp32_camera:
  id: xiao_cam
  name: "XIAO ESP32S3 Camera"
  external_clock:
    pin: GPIO10
    frequency: 20MHz
  i2c_id: camera_i2c
  data_pins: [GPIO15, GPIO17, GPIO18, GPIO16, GPIO14, GPIO12, GPIO11, GPIO48]
  vsync_pin: GPIO38
  href_pin: GPIO47
  pixel_clock_pin: GPIO13
  resolution: 800x600
  jpeg_quality: 12
  brightness: 0             # -2 to 2 (adjustable live via Web UI :80 & HA)
  contrast: 0               # -2 to 2 (adjustable live via Web UI :80 & HA)
  saturation: 0             # -2 to 2 (adjustable live via Web UI :80 & HA)
  vertical_flip: false      # Flips the image upside-down (toggle live via Web UI :80 & HA)
  horizontal_mirror: false  # Mirrors the image left-right (toggle live via Web UI :80 & HA)

#spi:
#  clk_pin: 36
#  mosi_pin: 35
#  miso_pin: 37  # Optional for displays, can omit if not used

#display:
#  - platform: ili9xxx
#    model: "TFT_135X240"
#    cs_pin: 5
#    dc_pin: 27
#    reset_pin: 33
#    backlight_pin: 25
#    brightness: 0.5
#    id: my_display
#    lambda: |-
#      it.print(0, 0, id(my_text));

globals:
  - id: show_message
    type: bool
    restore_value: no
    initial_value: 'false'
  - id: display_message
    type: std::string
    restore_value: no
    initial_value: '"starting..."'

font:
  - file: "gfonts://Roboto"
    id: my_font
    size: 16

display:
  - platform: ssd1306_i2c
    i2c_id: oled_i2c
    model: "SSD1306 128x64"
    id: oled_display
    address: 0x3C
    rotation: 180  # Equivalent to setFlipMode(1)
    lambda: |-
      const int max_chars_per_line = 16;   // adjust to taste
      const int line_height = 16;          // matches font size
      auto msg = id(display_message);

      if (msg.length() == 0) {
        return;
      }

      int line = 0;
      for (size_t i = 0; i < msg.length(); i += max_chars_per_line) {
        if (line >= 4) break;  // 4 lines max on 128x64 with size 16
        auto segment = msg.substr(i, max_chars_per_line);
        it.printf(0, line * line_height, id(my_font), "%s", segment.c_str());
        line++;
      }

# Define the button as a binary sensor
binary_sensor:
  - platform: gpio
    pin:
      number: 2
      mode: INPUT_PULLUP
      inverted: false
    name: "Push Button"
    id: push_button
    on_press:
      #- switch.turn_on: user_led
      - logger.log: "USER button pressed on ESP32S3 Sense"
      - lambda: |-
          id(display_message) = "Button Pressed!";
      - delay: 2s
      - lambda: |-
          id(display_message).clear();
    on_release:
      - switch.turn_off: user_led

  - platform: gpio
    pin:
      number: GPIO9
      mode:
        input: true
        pulldown: true
      inverted: false
    name: "Parallax PIR Motion"
    device_class: motion
    on_press:
      - switch.turn_on: user_led
      - logger.log: "MOTION sensed on ESP32S3 Sense"
      - lambda: |-
          id(display_message) = "MOTION !!!";
      - delay: 2s
      - lambda: |-
          id(display_message).clear();
    on_release:
      - switch.turn_off: user_led

  - platform: template
    name: "Simulated Parallax PIR Motion"
    id: simulated_pir
    device_class: motion
    on_press:
      - logger.log: "Simulated MOTION sensed on ESP32S3 Sense"
    on_release:
      - logger.log: "Simulated motion cleared on ESP32S3 Sense"

# Live camera image sliders exposed on Web UI (:80) and Home Assistant
number:
  - platform: template
    name: "Camera Brightness"
    id: cam_brightness
    icon: "mdi:brightness-6"
    min_value: -2
    max_value: 2
    step: 1
    initial_value: 0
    optimistic: true
    restore_value: true
    set_action:
      - lambda: |-
          id(xiao_cam).set_brightness((int) x);
          id(xiao_cam).update_camera_parameters();

  - platform: template
    name: "Camera Contrast"
    id: cam_contrast
    icon: "mdi:contrast-box"
    min_value: -2
    max_value: 2
    step: 1
    initial_value: 0
    optimistic: true
    restore_value: true
    set_action:
      - lambda: |-
          id(xiao_cam).set_contrast((int) x);
          id(xiao_cam).update_camera_parameters();

  - platform: template
    name: "Camera Saturation"
    id: cam_saturation
    icon: "mdi:palette"
    min_value: -2
    max_value: 2
    step: 1
    initial_value: 0
    optimistic: true
    restore_value: true
    set_action:
      - lambda: |-
          id(xiao_cam).set_saturation((int) x);
          id(xiao_cam).update_camera_parameters();

# Define the built-in LED and live camera orientation toggles as switches
switch:
  - platform: gpio
    pin: 21  # Change to your board's actual LED_BUILTIN GPIO if different
    id: user_led
    name: "LED Builtin"
    restore_mode: ALWAYS_OFF
    inverted: true

  - platform: template
    name: "Camera Vertical Flip"
    id: cam_vflip
    icon: "mdi:flip-vertical"
    optimistic: true
    restore_mode: RESTORE_DEFAULT_OFF
    turn_on_action:
      - lambda: |-
          id(xiao_cam).set_vertical_flip(true);
          id(xiao_cam).update_camera_parameters();
    turn_off_action:
      - lambda: |-
          id(xiao_cam).set_vertical_flip(false);
          id(xiao_cam).update_camera_parameters();

  - platform: template
    name: "Camera Horizontal Mirror"
    id: cam_hmirror
    icon: "mdi:flip-horizontal"
    optimistic: true
    restore_mode: RESTORE_DEFAULT_OFF
    turn_on_action:
      - lambda: |-
          id(xiao_cam).set_horizontal_mirror(true);
          id(xiao_cam).update_camera_parameters();
    turn_off_action:
      - lambda: |-
          id(xiao_cam).set_horizontal_mirror(false);
          id(xiao_cam).update_camera_parameters();

  - platform: template
    name: "Trigger Simulated PIR"
    turn_on_action:
      - binary_sensor.template.publish:
          id: simulated_pir
          state: ON
      - delay: 5s
      - binary_sensor.template.publish:
          id: simulated_pir
          state: OFF

text:
  - platform: template
    name: "Display Message"
    id: text_input
    max_length: 64
    mode: TEXT
    set_action:
      then:
        - lambda: |-
            id(display_message) = x;
        - delay: 4s
        - lambda: |-
            id(display_message).clear();
        - logger.log:
            format: "New message: %s"
            args: ["x.c_str()"]

button:
  - platform: restart
    name: "${device_name} Restart"
    id: node_restart_btn
    icon: "mdi:restart"

  - platform: template
    name: "${device_name} Refresh WiFi Signal"
    id: refresh_wifi_signal_btn
    icon: "mdi:wifi-sync"
    on_press:
      - component.update: wifi_rssi_dbm
      - delay: 100ms
      - if:
          condition:
            and:
              - mqtt.connected:
              - lambda: 'return !isnan(id(wifi_rssi_dbm).state);'
          then:
            - mqtt.publish_json:
                topic: "__MQTT_PREFIX__/${device_name}/signal"
                payload: |-
                  root["device_id"] = "${device_name}";
                  root["node_name"] = App.get_name().c_str();
                  root["firmware_version"] = "${firmware_version}";
                  root["chip"] = "XIAO ESP32-S3";
                  root["rssi_dbm"] = (int) round(id(wifi_rssi_dbm).state);
                  if (id(wifi_ip_addr).has_state()) {
                    root["ip_address"] = id(wifi_ip_addr).state;
                  }
                  root["source"] = "button";

# MQTT client to talk to your broker and report heartbeat/RSSI telemetry
mqtt:
  broker: !secret mqtt_broker
  port: !secret mqtt_port
  username: !secret mqtt_username
  password: !secret mqtt_password
  log_topic: "__MQTT_PREFIX__/${device_name}/debug"
  discovery: false   # optional, keep HA API as your main integration
  on_connect:
    - delay: 200ms
    - component.update: wifi_rssi_dbm
  on_message:
    - topic: "__MQTT_PREFIX__/${device_name}/read_now"
      then:
        - component.update: wifi_rssi_dbm
    - topic: "__MQTT_PREFIX__/${device_name}/restart"
      then:
        - logger.log: "MQTT: restart command received on ${device_name}"
        - delay: 250ms
        - button.press: node_restart_btn
    - topic: "__MQTT_PREFIX__/${device_name}/rssi_request"
      then:
        - component.update: wifi_rssi_dbm
        - delay: 100ms
        - if:
            condition:
              lambda: 'return !isnan(id(wifi_rssi_dbm).state);'
            then:
              - mqtt.publish_json:
                  topic: "__MQTT_PREFIX__/${device_name}/signal"
                  payload: |-
                    root["device_id"] = "${device_name}";
                    root["node_name"] = App.get_name().c_str();
                    root["firmware_version"] = "${firmware_version}";
                    root["chip"] = "XIAO ESP32-S3";
                    root["rssi_dbm"] = (int) round(id(wifi_rssi_dbm).state);
                    if (id(wifi_ip_addr).has_state()) {
                      root["ip_address"] = id(wifi_ip_addr).state;
                    }
                    root["source"] = "on_demand";

text_sensor:
  - platform: wifi_info
    ip_address:
      name: "${device_name} IP Address"
      id: wifi_ip_addr

  - platform: mqtt_subscribe
    name: "Device1 Motion Message"
    id: device1_motion_msg
    topic: "__MQTT_PREFIX__/device1/motion"
    internal: true
    on_value:
      then:
        - logger.log:
            format: "MQTT device1/motion: %s"
            args: ["x.c_str()"]
        - lambda: |-
            // Show the incoming MQTT message on the OLED
            id(display_message) = x;
        - delay: 10s
        - lambda: |-
            id(display_message).clear();

sensor:
  - platform: wifi_signal
    name: "WiFi Signal"
    id: wifi_rssi_dbm
    update_interval: 15s
    on_value:
      - if:
          condition:
            and:
              - mqtt.connected:
              - lambda: 'return !isnan(x);'
          then:
            - mqtt.publish_json:
                topic: "__MQTT_PREFIX__/${device_name}/moisture"
                payload: |-
                  root["device_id"] = "${device_name}";
                  root["node_name"] = App.get_name().c_str();
                  root["firmware_version"] = "${firmware_version}";
                  root["chip"] = "XIAO ESP32-S3";
                  root["sensor_present"] = false;
                  root["diag_reason"] = "camera_node";
                  root["level"] = "no_sensor";
                  root["source"] = "esphome";
                  root["rssi_dbm"] = (int) round(x);
                  if (id(wifi_ip_addr).has_state()) {
                    root["ip_address"] = id(wifi_ip_addr).state;
                  }
""".replace("__MQTT_PREFIX__", prefix).replace("__DEFAULT_FW__", default_fw)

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
        {
            "id": "esphome_camera",
            "label": "esphome-camera (XIAO ESP32-S3 Sense + OLED + PIR)",
            "filename": "esphome-camera.yaml",
            "content": esphome_camera_yaml,
        },
    ]


@dataclass
class BuildFlashJob:
    job_id: str
    mode: str
    filename: str
    target_device: str
    build_host: str = "local"
    status: str = "running"  # running | ok | error | cancelled
    phase: str = "preparing"  # preparing | compiling | uploading | done | error | cancelled
    started_ts: float = field(default_factory=time.time)
    finished_ts: Optional[float] = None
    exit_code: Optional[int] = None
    error: Optional[str] = None
    firmware_version: Optional[str] = None
    device_yaml: Optional[str] = None
    seeded_secrets: list[str] = field(default_factory=list)
    logs: deque[str] = field(default_factory=lambda: deque(maxlen=MAX_JOB_LOG_LINES))
    process: Optional[asyncio.subprocess.Process] = field(default=None, repr=False)
    remote_channel: Any = field(default=None, repr=False)

    def to_dict(self) -> dict[str, Any]:
        end = self.finished_ts if self.finished_ts is not None else time.time()
        return {
            "job_id": self.job_id,
            "mode": self.mode,
            "filename": self.filename,
            "target_device": self.target_device,
            "build_host": self.build_host,
            "status": self.status,
            "phase": self.phase,
            "started_ts": int(self.started_ts),
            "finished_ts": int(self.finished_ts) if self.finished_ts is not None else None,
            "elapsed_s": round(max(0.0, end - self.started_ts), 1),
            "exit_code": self.exit_code,
            "error": self.error,
            "firmware_version": self.firmware_version,
            "device_yaml": self.device_yaml,
            "seeded_secrets": list(self.seeded_secrets),
            "logs": list(self.logs),
        }


def _resolve_remote_settings(override: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    _cfg.ensure_parms_file()
    _cfg.reload_remote_build_settings()
    ov = override if isinstance(override, dict) else {}

    host = str(ov.get("host") if ov.get("host") is not None else _cfg.REMOTE_BUILD_HOST).strip()
    if not host or not _pw._REMOTE_HOST_RE.match(host):
        raise EspHomeValidationError("Enter a valid remote build host IP or hostname (e.g. 192.168.0.10).")

    username = str(ov.get("username") if ov.get("username") is not None else _cfg.REMOTE_BUILD_USER).strip()
    if not username or not _pw._REMOTE_USER_RE.match(username):
        raise EspHomeValidationError("Enter a valid SSH username on the remote build host.")

    try:
        port = int(ov.get("port") if ov.get("port") is not None else _cfg.REMOTE_BUILD_PORT)
    except (TypeError, ValueError) as exc:
        raise EspHomeValidationError("Remote SSH port must be between 1 and 65535.") from exc
    if not (1 <= port <= 65535):
        raise EspHomeValidationError("Remote SSH port must be between 1 and 65535.")

    auth_mode = str(ov.get("auth_mode") if ov.get("auth_mode") is not None else _cfg.REMOTE_BUILD_AUTH_MODE).strip().lower()
    if auth_mode not in ("password", "ssh_key"):
        auth_mode = "password"

    raw_pw = str(ov.get("password") or "") if "password" in ov else ""
    password = _cfg.REMOTE_BUILD_PASSWORD if (not raw_pw or raw_pw.strip() == REDACTED_SENTINEL) else raw_pw

    raw_key = str(ov.get("ssh_private_key") or "") if "ssh_private_key" in ov else ""
    if not raw_key or raw_key.strip() == REDACTED_SENTINEL:
        ssh_key = _cfg.REMOTE_BUILD_SSH_KEY
    else:
        ssh_key = raw_key.replace("\r\n", "\n").replace("\r", "\n").replace("\\n", "\n")

    if auth_mode == "password" and not password:
        raise EspHomeValidationError("Enter the SSH password for the remote build host (or switch Auth Mode to SSH Key).")
    if auth_mode == "ssh_key" and not ssh_key.strip():
        raise EspHomeValidationError("Paste an SSH private key (PEM/OpenSSH format) for the remote build host.")

    cache_dir = str(ov.get("cache_dir") if ov.get("cache_dir") is not None else _cfg.REMOTE_BUILD_CACHE_DIR).strip() or "~/.cache/soilmonitor-esphome"
    if not _pw._REMOTE_CACHE_RE.match(cache_dir) or ".." in cache_dir:
        raise EspHomeValidationError("Remote cache directory must be a safe path without spaces or '..'.")

    clean_sec = bool(ov.get("clean_remote_secrets")) if "clean_remote_secrets" in ov else bool(_cfg.REMOTE_BUILD_CLEAN_SECRETS)
    return {
        "host": host,
        "port": port,
        "username": username,
        "auth_mode": auth_mode,
        "password": password,
        "ssh_private_key": ssh_key,
        "cache_dir": cache_dir,
        "clean_remote_secrets": clean_sec,
    }


def _remote_base_sh_expr(cache_dir: str) -> str:
    clean = str(cache_dir or "~/.cache/soilmonitor-esphome").strip() or "~/.cache/soilmonitor-esphome"
    if clean == "~":
        return '"$HOME"'
    if clean.startswith("~/"):
        return '"$HOME/' + clean[2:].replace('"', "") + '"'
    return shlex.quote(clean)


def _open_ssh_client(rcfg: dict[str, Any]) -> Any:
    if paramiko is None:
        raise RuntimeError(
            "paramiko is not installed in /opt/venv (add paramiko>=3.5.0 to requirements.txt and rebuild the add-on)."
        )

    class _TofuKnownHostsPolicy(paramiko.MissingHostKeyPolicy):
        def __init__(self, kh_path: Path):
            self._kh_path = kh_path

        def missing_host_key(self, client: Any, hostname: str, key: Any) -> None:
            client.get_host_keys().add(hostname, key.get_name(), key)
            try:
                self._kh_path.parent.mkdir(parents=True, exist_ok=True)
                client.save_host_keys(str(self._kh_path))
                os.chmod(self._kh_path, 0o600)
            except OSError:
                pass

    kh_path = _known_hosts_path()
    client = paramiko.SSHClient()
    if kh_path.is_file():
        try:
            client.load_host_keys(str(kh_path))
        except Exception:
            pass
    client.set_missing_host_key_policy(_TofuKnownHostsPolicy(kh_path))

    connect_kwargs: dict[str, Any] = {
        "hostname": rcfg["host"],
        "port": int(rcfg["port"]),
        "username": rcfg["username"],
        "timeout": 15,
        "banner_timeout": 15,
        "auth_timeout": 15,
        "allow_agent": False,
        "look_for_keys": False,
    }
    if rcfg["auth_mode"] == "ssh_key":
        key_buf = io.StringIO(rcfg["ssh_private_key"])
        pkey = None
        passphrase = rcfg.get("password") or None
        for cls in (paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.RSAKey):
            try:
                key_buf.seek(0)
                pkey = cls.from_private_key(key_buf, password=passphrase)
                break
            except Exception:
                continue
        if pkey is None:
            raise EspHomeValidationError(
                "Could not parse SSH private key (supports Ed25519, ECDSA, or RSA PEM/OpenSSH keys)."
            )
        connect_kwargs["pkey"] = pkey
    else:
        connect_kwargs["password"] = rcfg["password"]

    client.connect(**connect_kwargs)
    transport = client.get_transport()
    if transport is not None:
        transport.set_keepalive(20)
    return client


def _ssh_exec_capture(client: Any, command: str, timeout: int = 30) -> tuple[int, str, str]:
    _stdin, stdout, stderr = client.exec_command(command, timeout=timeout)
    out = stdout.read().decode("utf-8", errors="replace")
    err = stderr.read().decode("utf-8", errors="replace")
    rc = int(stdout.channel.recv_exit_status())
    return rc, out, err


def _probe_remote_host_sync(rcfg: dict[str, Any]) -> dict[str, Any]:
    base_expr = _remote_base_sh_expr(rcfg["cache_dir"])
    probe_cmd = (
        "sh -c '"
        f"BASE={base_expr}; "
        'OS_STR=$(uname -s -m 2>/dev/null || echo unknown); '
        'CORES=$(nproc 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 1); '
        'RAM_MB=$(free -m 2>/dev/null | awk "/^Mem:/{print \\$2}" || echo 0); '
        'PY_BIN=""; for p in python3.12 python3.11 python3.10 python3; do '
        'command -v "$p" >/dev/null 2>&1 && { PY_BIN="$p"; break; }; done; '
        'VENV_VER=""; [ -f "$BASE/.venv_ver" ] && VENV_VER=$(cat "$BASE/.venv_ver" 2>/dev/null || true); '
        'VENV_OK=0; [ -x "$BASE/venv/bin/esphome" ] && VENV_OK=1; '
        'VENV_KB=0; [ -d "$BASE/venv" ] && VENV_KB=$(du -sk "$BASE/venv" 2>/dev/null | cut -f1 || echo 0); '
        'PIO_KB=0; [ -d "$BASE/platformio" ] && PIO_KB=$(du -sk "$BASE/platformio" 2>/dev/null | cut -f1 || echo 0); '
        'BLD_KB=0; [ -d "$BASE/config/.esphome" ] && BLD_KB=$(du -sk "$BASE/config/.esphome" 2>/dev/null | cut -f1 || echo 0); '
        'echo "SOIL_OS=$OS_STR"; '
        'echo "SOIL_CORES=$CORES"; '
        'echo "SOIL_RAM_MB=$RAM_MB"; '
        'echo "SOIL_PY=$PY_BIN"; '
        'echo "SOIL_BASE=$BASE"; '
        'echo "SOIL_VENV_OK=$VENV_OK"; '
        'echo "SOIL_VENV_VER=$VENV_VER"; '
        'echo "SOIL_VENV_KB=$VENV_KB"; '
        'echo "SOIL_PIO_KB=$PIO_KB"; '
        'echo "SOIL_BLD_KB=$BLD_KB"'
        "'"
    )
    client = _open_ssh_client(rcfg)
    try:
        rc, out, err = _ssh_exec_capture(client, probe_cmd, timeout=20)
        if rc != 0:
            raise RuntimeError(err.strip() or out.strip() or f"Remote probe exited with code {rc}")
        kv: dict[str, str] = {}
        for ln in out.splitlines():
            if "=" in ln and ln.startswith("SOIL_"):
                k, v = ln.split("=", 1)
                kv[k.strip()] = v.strip()
        venv_b = int(kv.get("SOIL_VENV_KB") or 0) * 1024
        pio_b = int(kv.get("SOIL_PIO_KB") or 0) * 1024
        bld_b = int(kv.get("SOIL_BLD_KB") or 0) * 1024
        tot_b = venv_b + pio_b + bld_b
        return {
            "host": rcfg["host"],
            "port": rcfg["port"],
            "username": rcfg["username"],
            "os": kv.get("SOIL_OS") or "Linux",
            "cpu_cores": int(kv.get("SOIL_CORES") or 1),
            "ram_mb": int(kv.get("SOIL_RAM_MB") or 0),
            "python_bin": kv.get("SOIL_PY") or "",
            "remote_base": kv.get("SOIL_BASE") or rcfg["cache_dir"],
            "esphome_venv_ready": kv.get("SOIL_VENV_OK") == "1",
            "esphome_venv_version": kv.get("SOIL_VENV_VER") or "",
            "venv_bytes": venv_b,
            "venv_human": format_bytes(venv_b),
            "platformio_bytes": pio_b,
            "platformio_human": format_bytes(pio_b),
            "builds_bytes": bld_b,
            "builds_human": format_bytes(bld_b),
            "total_bytes": tot_b,
            "total_human": format_bytes(tot_b),
        }
    finally:
        client.close()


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
            "cached_bins": list_cached_bins(),
            "remote_build": _pw.read_remote_build_config(),
            "usb_ports": list_usb_ports(),
            "secrets": read_redacted_secrets(),
            "devices": list_saved_device_yamls(),
            "presets": get_builtin_presets(),
            "active_job": active.to_dict() if active else None,
        }

    def test_remote_host(self, override: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        rcfg = _resolve_remote_settings(override)
        info = _probe_remote_host_sync(rcfg)
        info["target_esphome_version"] = self.esphome_version() or "latest"
        return info

    def clean_remote_cache(
        self,
        scope: str = "builds",
        override: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        if self._active_job_id:
            cur = self._jobs.get(self._active_job_id)
            if cur is not None and cur.status == "running":
                raise RuntimeError(
                    "Cannot clean remote cache while a build/flash job is running."
                )
        clean_scope = str(scope or "builds").strip().lower()
        if clean_scope not in ("builds", "build", "toolchains", "platformio", "all"):
            raise EspHomeValidationError("Remote clean scope must be 'builds', 'toolchains', or 'all'.")
        rcfg = _resolve_remote_settings(override)
        before = _probe_remote_host_sync(rcfg)
        base_expr = _remote_base_sh_expr(rcfg["cache_dir"])

        parts: list[str] = [f"BASE={base_expr}"]
        if clean_scope in ("builds", "build", "all"):
            parts.append('rm -rf "$BASE/config/.esphome"')
        if clean_scope in ("toolchains", "platformio", "all"):
            parts.append('rm -rf "$BASE/platformio"')
        if clean_scope == "all":
            parts.append('rm -rf "$BASE/venv" "$BASE/.venv_ver"')
        cmd = "sh -c " + shlex.quote("; ".join(parts))

        client = _open_ssh_client(rcfg)
        try:
            rc, out, err = _ssh_exec_capture(client, cmd, timeout=45)
            if rc != 0:
                raise RuntimeError(err.strip() or out.strip() or f"Remote cleanup exited with code {rc}")
        finally:
            client.close()

        after = _probe_remote_host_sync(rcfg)
        freed_bytes = max(0, int(before["total_bytes"]) - int(after["total_bytes"]))
        return {
            "scope": clean_scope,
            "freed_bytes": freed_bytes,
            "freed_human": format_bytes(freed_bytes),
            "remote": after,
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
            dot_esphome = _esphome_build_cache_dir()
            addon_build = _esphome_addon_build_dir()
            bins_dir = _local_bins_dir()
            clean_node = str(node_name or "").strip()
            if clean_node and clean_scope == "build":
                if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", clean_node):
                    raise EspHomeValidationError("Invalid node cache name.")
                for root in (addon_build, dot_esphome / "build", bins_dir):
                    r_resolved = root.resolve()
                    target = (r_resolved / clean_node).resolve()
                    if target.parent != r_resolved:
                        raise EspHomeValidationError("Invalid node cache path.")
                    if target.is_dir():
                        shutil.rmtree(target)
                        removed.append(str(target))
            else:
                for root in (addon_build, dot_esphome):
                    if root.exists():
                        shutil.rmtree(root)
                        removed.append(str(root))
                if bins_dir.exists():
                    _clear_directory_contents(bins_dir)
                    removed.append(str(bins_dir))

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
        chan = job.remote_channel
        if chan is not None:
            try:
                chan.close()
            except Exception:
                pass
        return True

    def verify_ota_credentials(
        self,
        *,
        target_device: str,
        device_yaml: str,
        filename: str = "",
        candidate_password: Optional[str] = None,
    ) -> dict[str, Any]:
        """Verify OTA password on target TCP/3232 without modifying flash or saving secrets until contact succeeds."""
        host = str(target_device or "").strip()
        if not host or host.startswith("/dev/") or not _TARGET_RE.match(host) or any(c in host for c in ("/", ":", " ")):
            raise EspHomeValidationError("Enter a valid OTA hostname or IP address (e.g. device1.local or 192.168.0.231).")

        ota_info = extract_yaml_ota_secret_info(device_yaml, filename)
        secret_key = ota_info["secret_key"]
        mode = ota_info["mode"]
        using_candidate = candidate_password is not None

        if using_candidate:
            test_pw = str(candidate_password or "")
            if not test_pw:
                raise EspHomeValidationError("Enter an OTA password to test before updating secrets.yaml.")
        else:
            if mode == "inline":
                test_pw = ota_info["inline_password"]
            else:
                test_pw = read_raw_secret_value(secret_key)
                if not test_pw:
                    # Probe whether the device demands auth at all; never guess/save anything.
                    probe_open = _probe_esphome_ota_auth(
                        host, "", esphome_bin=self.find_esphome_bin(), timeout_s=3.2
                    )
                    if probe_open.get("reachable") and not probe_open.get("auth_required"):
                        return {
                            "target_device": host,
                            "secret_key": secret_key,
                            "mode": mode,
                            "ok": True,
                            "auth_required": False,
                            "status": "verified",
                            "show_input": False,
                            "saved_to_secrets": False,
                            "message": f"Connected to {host}:3232 (open OTA — no password required on device; {secret_key} not set yet).",
                        }
                    if not probe_open.get("reachable"):
                        return {
                            "target_device": host,
                            "secret_key": secret_key,
                            "mode": mode,
                            "ok": False,
                            "auth_required": True,
                            "status": "unreachable",
                            "show_input": False,
                            "saved_to_secrets": False,
                            "message": f"Could not reach {host}:3232 ({probe_open.get('reason') or 'device may be asleep or offline'}). {secret_key} is not set in secrets.yaml yet.",
                        }
                    return {
                        "target_device": host,
                        "secret_key": secret_key,
                        "mode": mode,
                        "ok": False,
                        "auth_required": True,
                        "status": "missing",
                        "show_input": True,
                        "saved_to_secrets": False,
                        "message": f"{secret_key} is not set in secrets.yaml yet. Enter the device's current OTA password to verify contact before saving.",
                    }

        result = _probe_esphome_ota_auth(
            host, test_pw, esphome_bin=self.find_esphome_bin(), timeout_s=3.5
        )
        if not result.get("reachable"):
            return {
                "target_device": host,
                "secret_key": secret_key,
                "mode": mode,
                "ok": False,
                "auth_required": bool(result.get("auth_required", True)),
                "status": "unreachable",
                "show_input": using_candidate,
                "saved_to_secrets": False,
                "message": f"Could not connect to {host}:3232 ({result.get('reason') or 'offline or sleeping'}). secrets.yaml was not modified.",
            }

        if result.get("ok"):
            auth_req = bool(result.get("auth_required", True))
            if using_candidate:
                if not auth_req:
                    return {
                        "target_device": host,
                        "secret_key": secret_key,
                        "mode": mode,
                        "ok": True,
                        "auth_required": False,
                        "status": "verified",
                        "show_input": False,
                        "saved_to_secrets": False,
                        "message": f"Device {host}:3232 responded with open OTA (no password enforced on device), so secrets.yaml was left unchanged.",
                    }
                updated_secrets = update_single_secret_in_file(secret_key, test_pw)
                return {
                    "target_device": host,
                    "secret_key": secret_key,
                    "mode": mode,
                    "ok": True,
                    "auth_required": True,
                    "status": "verified",
                    "show_input": False,
                    "saved_to_secrets": True,
                    "secrets": updated_secrets,
                    "message": f"Validated OTA password against {host} and updated {secret_key} in secrets.yaml.",
                }
            src_label = "inline YAML password" if mode == "inline" else f"existing {secret_key} in secrets.yaml"
            msg = (
                f"Verified: {src_label} matched {host}."
                if auth_req
                else f"Connected to {host}:3232 (device currently accepts OTA without password; {src_label} configured)."
            )
            return {
                "target_device": host,
                "secret_key": secret_key,
                "mode": mode,
                "ok": True,
                "auth_required": auth_req,
                "status": "verified",
                "show_input": False,
                "saved_to_secrets": False,
                "message": msg,
            }

        return {
            "target_device": host,
            "secret_key": secret_key,
            "mode": mode,
            "ok": False,
            "auth_required": True,
            "status": "invalid",
            "show_input": True,
            "saved_to_secrets": False,
            "message": (
                f"Provided OTA password was rejected by {host} — secrets.yaml was NOT changed."
                if using_candidate
                else f"Existing OTA password ({secret_key}) in secrets.yaml was rejected by {host}. Enter the device's current OTA password below to validate before updating secrets.yaml."
            ),
        }

    def save_device_yaml(
        self,
        *,
        filename: str,
        device_yaml: str,
        secrets_yaml: Optional[str] = None,
        auto_fill_secrets: bool = True,
        bump_fw: bool = True,
    ) -> dict[str, Any]:
        clean_file = sanitize_device_filename(filename)
        validate_yaml_text(device_yaml, label=clean_file, require_mapping=True)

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

        dev_path = _esphome_dir() / clean_file
        prev_yaml = dev_path.read_text(encoding="utf-8", errors="replace") if dev_path.is_file() else None
        normalized_dev_yaml = str(device_yaml or "").replace("\r\n", "\n")
        if normalized_dev_yaml and not normalized_dev_yaml.endswith("\n"):
            normalized_dev_yaml += "\n"
        fw_bumped = False
        if bump_fw or not dev_path.is_file():
            normalized_dev_yaml, fw_version, fw_bumped = bump_yaml_firmware_version(
                normalized_dev_yaml, prev_yaml
            )
        else:
            fw_version = extract_yaml_firmware_version(normalized_dev_yaml)
        _atomic_write(dev_path, normalized_dev_yaml, mode=0o644)

        return {
            "filename": clean_file,
            "path": str(dev_path),
            "device_yaml": normalized_dev_yaml,
            "firmware_version": fw_version or None,
            "fw_bumped": fw_bumped,
            "seeded_secrets": seeded_keys,
            "secrets": read_redacted_secrets(),
            "devices": list_saved_device_yamls(),
        }

    async def start_job(
        self,
        *,
        mode: str,
        filename: str,
        device_yaml: str,
        secrets_yaml: Optional[str] = None,
        target_device: str = "",
        auto_fill_secrets: bool = True,
        build_host: str = "local",
        remote_config: Optional[dict[str, Any]] = None,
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

        clean_host = str(build_host or "local").strip().lower()
        if clean_host not in ("local", "remote"):
            raise EspHomeValidationError("build_host must be 'local' or 'remote'")

        clean_file = sanitize_device_filename(filename)
        validate_yaml_text(device_yaml, label=clean_file, require_mapping=True)
        node_name = extract_yaml_node_name(device_yaml, clean_file)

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

        remote_settings: Optional[dict[str, Any]] = None
        if clean_host == "remote" and clean_mode in ("compile_only", "compile_and_flash"):
            remote_settings = _resolve_remote_settings(remote_config)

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

        # Save device YAML & auto-bump firmware_version whenever YAML content changes
        dev_path = _esphome_dir() / clean_file
        prev_yaml = dev_path.read_text(encoding="utf-8", errors="replace") if dev_path.is_file() else None
        normalized_dev_yaml = device_yaml.replace("\r\n", "\n")
        if not normalized_dev_yaml.endswith("\n"):
            normalized_dev_yaml += "\n"
        auto_migrated_notes: list[str] = []
        if clean_mode in ("compile_and_flash", "compile_only"):
            normalized_dev_yaml, fw_mig_notes = migrate_orphan_esp32_platform_version(normalized_dev_yaml)
            auto_migrated_notes.extend(fw_mig_notes)
        fw_bumped = False
        if clean_mode in ("compile_and_flash", "compile_only") or not dev_path.is_file():
            normalized_dev_yaml, fw_version, fw_bumped = bump_yaml_firmware_version(
                normalized_dev_yaml, prev_yaml
            )
        else:
            fw_version = extract_yaml_firmware_version(normalized_dev_yaml)
        _atomic_write(dev_path, normalized_dev_yaml, mode=0o644)

        job_id = uuid4().hex[:10]
        job = BuildFlashJob(
            job_id=job_id,
            mode=clean_mode,
            filename=clean_file,
            target_device=target or "(compile only)",
            build_host=clean_host if clean_mode != "upload_only" else "local",
            firmware_version=fw_version or None,
            device_yaml=normalized_dev_yaml,
            seeded_secrets=seeded_keys,
        )
        if seeded_keys:
            job.logs.append(f"[soilmonitor] Auto-generated secrets in {sec_path}: {', '.join(seeded_keys)}")
        for note in auto_migrated_notes:
            job.logs.append(f"[soilmonitor] Auto-migrated YAML before compile: {note}")
        if fw_bumped and fw_version:
            job.logs.append(f"[soilmonitor] Auto-updated YAML firmware_version -> {fw_version}")
        elif fw_version:
            job.logs.append(f"[soilmonitor] Firmware version stamped: {fw_version}")
        job.logs.append(f"[soilmonitor] Saved {dev_path} ({len(normalized_dev_yaml.splitlines())} lines)")

        self._jobs[job_id] = job
        self._active_job_id = job_id
        if len(self._jobs) > 12:
            oldest = sorted(self._jobs, key=lambda k: self._jobs[k].started_ts)[0]
            if oldest != self._active_job_id:
                self._jobs.pop(oldest, None)

        if clean_host == "remote" and clean_mode in ("compile_only", "compile_and_flash"):
            assert remote_settings is not None
            asyncio.create_task(
                self._run_remote_build_and_flash_job(
                    job=job,
                    rcfg=remote_settings,
                    esphome_bin=esphome_bin,
                    dev_path=dev_path,
                    clean_file=clean_file,
                    node_name=node_name,
                    dev_yaml_text=normalized_dev_yaml,
                    secrets_text=merged_sec,
                    target=target,
                )
            )
            return job.to_dict()

        if clean_mode == "compile_only":
            cmd = [esphome_bin, "compile", str(dev_path)]
        elif clean_mode == "upload_only":
            cached_bin = _find_local_precompiled_bin(node_name, is_usb=target.startswith("/dev/"))
            if cached_bin is not None:
                job.logs.append(f"[soilmonitor] Using cached binary {cached_bin}")
                cmd = [esphome_bin, "upload", str(dev_path), "--file", str(cached_bin), "--device", target]
            else:
                cmd = [esphome_bin, "upload", str(dev_path), "--device", target]
        else:
            cmd = [esphome_bin, "run", "--no-logs", str(dev_path), "--device", target]

        asyncio.create_task(self._run_subprocess_job(job, cmd))
        return job.to_dict()

    def _remote_compile_sync(
        self,
        *,
        job: BuildFlashJob,
        rcfg: dict[str, Any],
        clean_file: str,
        node_name: str,
        dev_yaml_text: str,
        secrets_text: str,
        target_ver: str,
    ) -> dict[str, Path]:
        client = _open_ssh_client(rcfg)
        sftp = None
        remote_secrets_path = ""
        try:
            job.logs.append(
                f"[soilmonitor] Connected via SSH to {rcfg['username']}@{rcfg['host']}:{rcfg['port']}"
            )
            base_expr = _remote_base_sh_expr(rcfg["cache_dir"])
            ver_spec = f"esphome=={target_ver}" if target_ver and re.fullmatch(r"[0-9A-Za-z._-]+", target_ver) else "esphome>=2024.12.0"

            setup_cmd = (
                "sh -c '"
                f"BASE={base_expr}; "
                'mkdir -p "$BASE" "$BASE/config" "$BASE/platformio" && chmod 700 "$BASE"; '
                'echo "SOIL_REMOTE_BASE=$BASE"; '
                'PY_BIN=""; for p in python3.12 python3.11 python3.10 python3; do '
                'command -v "$p" >/dev/null 2>&1 && { PY_BIN="$p"; break; }; done; '
                '[ -n "$PY_BIN" ] || { echo "ERROR: python3 (3.10+) not found on remote build host" >&2; exit 12; }; '
                'CUR_VER=""; [ -f "$BASE/.venv_ver" ] && CUR_VER=$(cat "$BASE/.venv_ver" 2>/dev/null || true); '
                'if [ ! -x "$BASE/venv/bin/esphome" ] || [ "$CUR_VER" != "' + target_ver + '" ]; then '
                '  echo "[remote-setup] Preparing isolated Python venv ($PY_BIN) and installing ' + ver_spec + '..."; '
                '  "$PY_BIN" -m venv "$BASE/venv" || exit 13; '
                '  "$BASE/venv/bin/pip" install --upgrade pip wheel setuptools >/dev/null || exit 14; '
                '  "$BASE/venv/bin/pip" install --no-input "' + ver_spec + '" || exit 15; '
                '  printf "%s" "' + target_ver + '" > "$BASE/.venv_ver"; '
                'else '
                '  echo "[remote-setup] Reusing cached remote ESPHome venv (' + (target_ver or "ready") + ')."; '
                'fi'
                "'"
            )
            _stdin, stdout, stderr = client.exec_command(setup_cmd, timeout=600)
            chan = stdout.channel
            chan.set_combine_stderr(True)
            job.remote_channel = chan
            remote_base = ""
            buf = ""
            while True:
                if job.status == "cancelled":
                    raise RuntimeError("Cancelled by user.")
                if chan.recv_ready():
                    chunk = chan.recv(4096).decode("utf-8", errors="replace")
                    if not chunk:
                        break
                    buf += chunk
                    while "\n" in buf:
                        ln, buf = buf.split("\n", 1)
                        clean_ln = _ANSI_ESCAPE_RE.sub("", ln).rstrip("\r")
                        if clean_ln.startswith("SOIL_REMOTE_BASE="):
                            remote_base = clean_ln.split("=", 1)[1].strip()
                        elif clean_ln:
                            job.logs.append(clean_ln)
                elif chan.exit_status_ready():
                    while chan.recv_ready():
                        buf += chan.recv(4096).decode("utf-8", errors="replace")
                    break
                else:
                    time.sleep(0.15)
            for tail_ln in buf.splitlines():
                clean_ln = _ANSI_ESCAPE_RE.sub("", tail_ln).rstrip("\r")
                if clean_ln.startswith("SOIL_REMOTE_BASE="):
                    remote_base = clean_ln.split("=", 1)[1].strip()
                elif clean_ln:
                    job.logs.append(clean_ln)
            setup_rc = int(chan.recv_exit_status())
            job.remote_channel = None
            if setup_rc != 0:
                raise RuntimeError(f"Remote ESPHome venv setup failed (exit code {setup_rc}).")
            if not remote_base:
                raise RuntimeError("Could not resolve remote cache directory path.")

            # SFTP upload YAML & secrets
            sftp = client.open_sftp()
            remote_cfg_dir = f"{remote_base.rstrip('/')}/config"
            remote_dev_path = f"{remote_cfg_dir}/{clean_file}"
            remote_secrets_path = f"{remote_cfg_dir}/secrets.yaml"
            remote_pio_dir = f"{remote_base.rstrip('/')}/platformio"

            remote_yaml_fast = _prepare_yaml_for_fast_remote(dev_yaml_text)
            with sftp.open(remote_dev_path, "wb") as fh:
                fh.write(remote_yaml_fast.encode("utf-8"))
            sftp.chmod(remote_dev_path, 0o644)

            with sftp.open(remote_secrets_path, "wb") as fh:
                fh.write(secrets_text.encode("utf-8"))
            sftp.chmod(remote_secrets_path, 0o600)
            job.logs.append(
                f"[soilmonitor] Uploaded {clean_file} + secrets.yaml via SFTP to {remote_cfg_dir}"
            )

            # Remote compile (all cores enabled, persistent PlatformIO & .esphome/build caches)
            job.phase = "compiling"
            compile_cmd = (
                f"cd {shlex.quote(remote_cfg_dir)} && "
                f"env PYTHONUNBUFFERED=1 NO_COLOR=1 TERM=dumb ESPHOME_IS_HA_ADDON=false "
                f"PLATFORMIO_CORE_DIR={shlex.quote(remote_pio_dir)} "
                f"{shlex.quote(remote_base.rstrip('/') + '/venv/bin/esphome')} compile {shlex.quote(clean_file)}"
            )
            job.logs.append(f"[remote] $ esphome compile {clean_file} (PLATFORMIO_CORE_DIR={remote_pio_dir})")
            _c_in, c_out, _c_err = client.exec_command(compile_cmd, timeout=1800)
            c_chan = c_out.channel
            c_chan.set_combine_stderr(True)
            job.remote_channel = c_chan
            cbuf = ""
            while True:
                if job.status == "cancelled":
                    raise RuntimeError("Cancelled by user.")
                if c_chan.recv_ready():
                    chunk = c_chan.recv(4096).decode("utf-8", errors="replace")
                    if not chunk:
                        break
                    cbuf += chunk
                    while "\n" in cbuf:
                        ln, cbuf = cbuf.split("\n", 1)
                        clean_ln = _ANSI_ESCAPE_RE.sub("", ln).rstrip("\r")
                        if clean_ln:
                            job.logs.append(clean_ln)
                elif c_chan.exit_status_ready():
                    while c_chan.recv_ready():
                        cbuf += c_chan.recv(4096).decode("utf-8", errors="replace")
                    break
                else:
                    time.sleep(0.15)
            for tail_ln in cbuf.splitlines():
                clean_ln = _ANSI_ESCAPE_RE.sub("", tail_ln).rstrip("\r")
                if clean_ln:
                    job.logs.append(clean_ln)
            comp_rc = int(c_chan.recv_exit_status())
            job.remote_channel = None
            if comp_rc != 0:
                raise RuntimeError(f"Remote esphome compile failed (exit code {comp_rc}).")

            # Locate & SFTP download firmware.factory.bin + firmware.ota.bin
            candidate_dirs = [
                f"{remote_cfg_dir}/.esphome/build/{node_name}/.pioenvs/{node_name}",
            ]
            # Fallback discovery in case esphome normalized '-' to '_' or used custom node name
            try:
                build_root = f"{remote_cfg_dir}/.esphome/build"
                for b_entry in sftp.listdir(build_root):
                    pio_sub = f"{build_root}/{b_entry}/.pioenvs"
                    try:
                        for p_entry in sftp.listdir(pio_sub):
                            cand_path = f"{pio_sub}/{p_entry}"
                            if cand_path not in candidate_dirs:
                                candidate_dirs.append(cand_path)
                    except OSError:
                        continue
            except OSError:
                pass

            remote_bin_dir = ""
            remote_files_found: list[str] = []
            for cdir in candidate_dirs:
                try:
                    names = sftp.listdir(cdir)
                except OSError:
                    continue
                if any(n in names for n in ("firmware.factory.bin", "firmware.ota.bin", "firmware.bin")):
                    remote_bin_dir = cdir
                    remote_files_found = names
                    break

            if not remote_bin_dir:
                raise RuntimeError(
                    f"Remote compile succeeded, but no firmware .bin was found under {remote_cfg_dir}/.esphome/build/."
                )

            local_bin_dir = _local_bins_dir() / node_name
            local_bin_dir.mkdir(parents=True, exist_ok=True)
            addon_pio_dir = _esphome_addon_build_dir() / node_name / ".pioenvs" / node_name
            addon_pio_dir.mkdir(parents=True, exist_ok=True)

            downloaded: dict[str, Path] = {}
            for bname in ("firmware.factory.bin", "firmware.ota.bin", "firmware.bin"):
                if bname not in remote_files_found:
                    continue
                rpath = f"{remote_bin_dir}/{bname}"
                lpath = local_bin_dir / bname
                tmp_dl = local_bin_dir / f".{bname}.tmp"
                sftp.get(rpath, str(tmp_dl))
                os.replace(tmp_dl, lpath)
                shutil.copy2(lpath, addon_pio_dir / bname)
                downloaded[bname] = lpath
                job.logs.append(
                    f"[soilmonitor] Downloaded {bname} ({format_bytes(lpath.stat().st_size)}) -> {lpath}"
                )

            if not downloaded:
                raise RuntimeError("No firmware binary could be downloaded from remote host.")
            return downloaded
        finally:
            job.remote_channel = None
            if sftp is not None:
                if rcfg.get("clean_remote_secrets", True) and remote_secrets_path:
                    try:
                        sftp.remove(remote_secrets_path)
                        job.logs.append("[soilmonitor] Removed temporary remote secrets.yaml.")
                    except OSError:
                        pass
                try:
                    sftp.close()
                except Exception:
                    pass
            try:
                client.close()
            except Exception:
                pass

    async def _run_remote_build_and_flash_job(
        self,
        *,
        job: BuildFlashJob,
        rcfg: dict[str, Any],
        esphome_bin: str,
        dev_path: Path,
        clean_file: str,
        node_name: str,
        dev_yaml_text: str,
        secrets_text: str,
        target: str,
    ) -> None:
        target_ver = self.esphome_version() or ""
        try:
            downloaded = await asyncio.to_thread(
                self._remote_compile_sync,
                job=job,
                rcfg=rcfg,
                clean_file=clean_file,
                node_name=node_name,
                dev_yaml_text=dev_yaml_text,
                secrets_text=secrets_text,
                target_ver=target_ver,
            )
            if job.status == "cancelled":
                job.phase = "cancelled"
                job.finished_ts = time.time()
                return

            if job.mode == "compile_only":
                job.exit_code = 0
                job.status = "ok"
                job.phase = "done"
                job.finished_ts = time.time()
                job.logs.append(f"[soilmonitor] Remote compile finished in {job.to_dict()['elapsed_s']}s.")
                return

            is_usb = target.startswith("/dev/")
            chosen_bin = (
                downloaded.get("firmware.factory.bin") or downloaded.get("firmware.bin")
                if is_usb
                else downloaded.get("firmware.ota.bin") or downloaded.get("firmware.bin")
            )
            if chosen_bin is None:
                raise RuntimeError(
                    f"Required binary ({'firmware.factory.bin' if is_usb else 'firmware.ota.bin'}) was not produced by remote build."
                )

            job.phase = "uploading"
            cmd = [esphome_bin, "upload", str(dev_path), "--file", str(chosen_bin), "--device", target]
            await self._run_subprocess_job(job, cmd, initial_phase="uploading")
        except Exception as exc:
            if job.status == "cancelled":
                job.phase = "cancelled"
            else:
                job.status = "error"
                job.phase = "error"
                job.error = str(exc)
                job.logs.append(f"[soilmonitor] REMOTE BUILD ERROR: {exc}")
            job.finished_ts = time.time()
        finally:
            if self._active_job_id == job.job_id:
                self._active_job_id = None

    async def _run_subprocess_job(
        self,
        job: BuildFlashJob,
        cmd: list[str],
        *,
        initial_phase: Optional[str] = None,
    ) -> None:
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

        if initial_phase != "uploading":
            job.logs.append(
                f"[soilmonitor] Compiler limit: {env['ESPHOME_DEFAULT_COMPILE_PROCESS_LIMIT']} process(es) (low-RAM Pi OOM protection)"
            )
        job.logs.append(f"[soilmonitor] $ {' '.join(cmd)}")
        job.phase = initial_phase or ("uploading" if job.mode == "upload_only" else "compiling")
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
                if job.mode != "compile_only":
                    log_blob = "\n".join(list(job.logs)[-80:])
                    chip_found, mac_found = _parse_esptool_chip_mac(log_blob)
                    if mac_found:
                        node_n = extract_yaml_node_name(job.device_yaml, job.filename)
                        _record_known_mac(
                            mac_found,
                            node_n,
                            chip=chip_found,
                            firmware_version=str(job.firmware_version or ""),
                            via=f"flash:{job.mode}",
                        )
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
