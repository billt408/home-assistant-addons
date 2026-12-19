#!/usr/bin/env bash
set -euo pipefail

# Generates the complete soil_monitor/ Home Assistant Add-on folder
# inside your home-assistant-addons repository (github.com/billt408/home-assistant-addons).
echo "Writing soil_monitor/ HA Add-on files..."
rm -f soil_monitor/build.yaml

mkdir -p "soil_monitor"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/config.yaml"
name: Yard Soil Monitor
version: "0.1.17"
slug: soil_monitor
description: "Multi-sensor ESP32 soil moisture monitor with SQLite storage, ProcessPool analytics, and React UI"
url: "https://github.com/billt408/home-assistant-addons"
arch:
  - amd64
  - aarch64
startup: application
init: false
ingress: true
ingress_port: 7124
panel_icon: mdi:sprout
panel_title: Soil Monitor
webui: "http://[HOST]:[PORT:7124]"
ports:
  7124/tcp: 7124
options:
  port: 7124
  mqtt_host: core-mosquitto
  mqtt_port: 1883
  mqtt_username: mqtt_soil
  mqtt_password: ""
  mqtt_topic_prefix: tumi
  timezone: America/Los_Angeles
  retention_days: 90
schema:
  port: int
  mqtt_host: str
  mqtt_port: int
  mqtt_username: str
  mqtt_password: password
  mqtt_topic_prefix: str
  timezone: str
  retention_days: int
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/Dockerfile"
# Global build args must appear before the first FROM so Buildx shares them across stages
ARG BUILD_ARCH=aarch64

# Stage 1: Compile React + TypeScript + Vite + Tailwind CSS UI
FROM node:22-alpine AS ui-builder

WORKDIR /ui
COPY ui/package.json ./
RUN npm install --no-audit --no-fund
COPY ui/ ./
RUN npm run build

# Stage 2: Home Assistant Python Runtime (with bashio & s6 support)
FROM ghcr.io/home-assistant/${BUILD_ARCH}-base-python:3.12-alpine3.20

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py ./
COPY DOCS.md README.md ./
COPY lib/ ./lib/
COPY --from=ui-builder /ui/dist ./ui/dist
COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD ["/run.sh"]
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/run.sh"
#!/usr/bin/with-contenv bashio

bashio::log.info "Starting Yard Soil Monitor Home Assistant Add-on"

PORT=$(bashio::config 'port')
[ -z "${PORT}" ] && PORT=7124

export PORT
export SOIL_DATA_DIR="/data"
export SOIL_PARMS_PATH="/data/parms.ini"
export SOIL_DB_PATH="/data/soil_monitor.db"
export SOIL_MQTT_HOST=$(bashio::config 'mqtt_host')
export SOIL_MQTT_PORT=$(bashio::config 'mqtt_port')
export SOIL_MQTT_USER=$(bashio::config 'mqtt_username')
export SOIL_MQTT_PASSWORD=$(bashio::config 'mqtt_password')
export SOIL_MQTT_TOPIC_PREFIX=$(bashio::config 'mqtt_topic_prefix')
export SOIL_TIMEZONE=$(bashio::config 'timezone')
export SOIL_RETENTION_DAYS=$(bashio::config 'retention_days')

mkdir -p /data
cd /app

# Support graceful dashboard-triggered restarts (exit code 75)
while true; do
  bashio::log.info "Launching Yard Soil Monitor on port ${PORT} (MQTT ${SOIL_MQTT_HOST}:${SOIL_MQTT_PORT}, prefix ${SOIL_MQTT_TOPIC_PREFIX})"
  python3 main.py --port "${PORT}"
  EXIT_CODE=$?
  if [ "${EXIT_CODE}" -eq 75 ]; then
    bashio::log.warning "Graceful restart requested (exit 75). Relaunching in 1s..."
    sleep 1
    continue
  fi
  exit "${EXIT_CODE}"
done
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/requirements.txt"
aiohttp>=3.10.0,<4.0.0
aiomqtt>=2.3.0,<3.0.0
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/DOCS.md"
# Yard Soil Monitor (Home Assistant Add-on)

Multi-sensor soil moisture collector, SQLite WAL time-series engine, and React + TypeScript + Tailwind dashboard designed for Home Assistant OS on Raspberry Pi 4B.

## Architecture

- **Frontend (`ui/`)**: React + TypeScript + Vite + Tailwind CSS compiled during Docker Stage 1 into `/app/ui/dist` with relative paths (`base: './'`) so it loads seamlessly under both **Home Assistant Ingress** and direct `http://homeassistant.local:7124`.
- **Parallel Async Backend (`main.py` + `lib/soilmonitor/`)**:
  - `MQTT_INGESTOR`: Async `aiomqtt` listener subscribing to `tumi/+/moisture` JSON payloads (`{ device_id, chip, voltage, unit, level, source, rssi_dbm, ts }`).
  - `STORAGE_WORKER`: Batched SQLite WAL writer storing readings and sensor metadata in `/data/soil_monitor.db`.
  - `ANALYTICS_POOL`: `ProcessPoolExecutor` computing linear drying slopes (`%/hr`) and irrigation jump events off the asyncio event loop.
  - `STALE_WATCHDOG`: Flags nodes silent longer than `sleep_minutes * stale_multiplier + grace`.
  - `PARMS_WATCHER`: Monitors `/data/parms.ini` SHA-256 checksums and supports secret-preserving `<REDACTED>` live edits.
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/README.md"
# Yard Soil Monitor — Home Assistant Add-on

Drop this `soil_monitor/` directory into `github.com/billt408/home-assistant-addons/soil_monitor/`.
See `DOCS.md` for architecture, `tumi/+/moisture` JSON contract, and `lib/parms.ini` options.
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/main.py"
#!/usr/bin/env python3
"""Yard Soil Monitor — Parallel Async & Multiprocessing HA Add-on Engine.

Patterned directly after multiStreamRSI.py's fault-isolated asyncio worker
architecture (WORKER_REGISTRY + run_worker_isolated + single-owner Coordinator)
paired with ProcessPoolExecutor for multi-sensor analytics off the event loop.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import threading
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path
from uuid import uuid4

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from lib.soilmonitor import config as _cfg  # noqa: E402
from lib.soilmonitor.coordinator import SoilCoordinator  # noqa: E402
from lib.soilmonitor.mqtt_ingestor import MqttIngestorWorker  # noqa: E402
from lib.soilmonitor.parms_watcher import ParmsWatcher  # noqa: E402
from lib.soilmonitor.storage import SoilStorage  # noqa: E402
from lib.soilmonitor.web_server import SoilWebServer  # noqa: E402

RUN_ID = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:8]
_RESTART_EXIT_CODE = 75
_RESTART_LOCK = threading.Lock()
_RESTART_REQUESTED = False
_SHUTDOWN_EVENT: asyncio.Event | None = None
_MAIN_LOOP: asyncio.AbstractEventLoop | None = None

WORKER_REGISTRY: dict[str, dict] = {}


def request_graceful_restart(reason: str = "dashboard_request") -> bool:
    global _RESTART_REQUESTED
    with _RESTART_LOCK:
        if _RESTART_REQUESTED:
            return False
        _RESTART_REQUESTED = True
        loop = _MAIN_LOOP
        ev = _SHUTDOWN_EVENT

    pw = (WORKER_REGISTRY.get("PARMS_WATCHER") or {}).get("worker")
    if pw is not None and hasattr(pw, "mark_restarting"):
        pw.mark_restarting(True)
    logging.warning("GRACEFUL_RESTART_REQUESTED reason=%s run_id=%s", reason, RUN_ID)
    if loop is not None and ev is not None and not loop.is_closed():
        loop.call_soon_threadsafe(loop.call_later, 0.25, ev.set)
    return True


async def run_worker_isolated(name: str, coro_fn, coordinator: SoilCoordinator) -> None:
    """Keep all sibling workers alive if an individual background worker faults."""
    try:
        await coro_fn()
    except asyncio.CancelledError:
        logging.info("WORKER_CANCELLED worker=%s", name)
        raise
    except Exception as exc:
        coordinator.set_connected(name, False, str(exc))
        logging.error("WORKER_CRASHED worker=%s error=%s detail=%s", name, type(exc).__name__, exc)
        await asyncio.Event().wait()


async def run_engine(port_override: int | None = None, ini_override: str | None = None) -> int:
    global _RESTART_REQUESTED, _SHUTDOWN_EVENT, _MAIN_LOOP
    with _RESTART_LOCK:
        _RESTART_REQUESTED = False
        _MAIN_LOOP = asyncio.get_running_loop()
        _SHUTDOWN_EVENT = asyncio.Event()

    parms_path = _cfg.load_settings(ini_override=ini_override)
    if port_override is not None:
        _cfg.DASHBOARD_PORT = int(port_override)

    logging.info(
        "STARTUP version=%s run_id=%s parms=%s mqtt=%s:%d prefix=%s web_port=%d workers=%d",
        _cfg.APP_VERSION,
        RUN_ID,
        parms_path,
        _cfg.MQTT_HOST,
        _cfg.MQTT_PORT,
        _cfg.MQTT_TOPIC_PREFIX,
        _cfg.DASHBOARD_PORT,
        _cfg.ANALYTICS_MAX_WORKERS,
    )

    storage = SoilStorage(_cfg.DB_PATH)
    executor = ProcessPoolExecutor(max_workers=_cfg.ANALYTICS_MAX_WORKERS) if _cfg.ANALYTICS_ENABLED else None
    coordinator = SoilCoordinator(storage, RUN_ID, executor=executor)

    mqtt_worker = MqttIngestorWorker(coordinator)
    parms_watcher = ParmsWatcher(coordinator, poll_interval_seconds=2.0)
    web_server = SoilWebServer(
        coordinator,
        host=_cfg.DASHBOARD_HOST,
        port=_cfg.DASHBOARD_PORT,
        request_restart_fn=request_graceful_restart,
    )

    specs = [
        ("STORAGE_WORKER", coordinator.run_storage_worker, coordinator),
        ("MQTT_INGESTOR", mqtt_worker.run, mqtt_worker),
        ("ANALYTICS_POOL", coordinator.run_analytics_pool_worker, coordinator),
        ("STALE_WATCHDOG", coordinator.run_stale_watchdog, coordinator),
        ("PARMS_WATCHER", parms_watcher.run, parms_watcher),
        ("WEB_ADMIN_PANEL", web_server.run, web_server),
    ]

    tasks = []
    for name, fn, obj in specs:
        task = asyncio.create_task(run_worker_isolated(name, fn, coordinator), name=name)
        WORKER_REGISTRY[name] = {"worker": obj, "task": task}
        tasks.append(task)

    try:
        await _SHUTDOWN_EVENT.wait()
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)
        storage.close()

    return _RESTART_EXIT_CODE if _RESTART_REQUESTED else 0


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    parser = argparse.ArgumentParser(description="Yard Soil Monitor Home Assistant Add-on")
    parser.add_argument("--port", type=int, default=None, help="Override HTTP/Ingress port (default 7124)")
    parser.add_argument("--ini", type=str, default=None, help="Optional path to parms.ini")
    args = parser.parse_args()

    try:
        return asyncio.run(run_engine(port_override=args.port, ini_override=args.ini))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor/lib"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/lib/parms.ini"
; =============================================================================
; Yard Soil Monitor — Complete Configuration Reference (lib/parms.ini)
; =============================================================================
; Patterned after multiStreamRSI configuration & secret-preservation conventions.
; Do NOT commit real MQTT passwords or tokens into source control.
; At Home Assistant runtime, /data/parms.ini is seeded from this file and
; environment overrides from HA add-on options (/data/options.json) take precedence
; unless edited live via the dashboard Edit parms.ini modal.
; =============================================================================

[general]
timezone = America/Los_Angeles       ; Display & logging timezone (e.g., PST, UTC, America/Los_Angeles)
site_name = Yard Soil Monitor        ; Friendly site label rendered in dashboard header
retention_days = 90                  ; Int >= 7 — Days of raw readings retained in SQLite before pruning
rollup_interval_seconds = 300        ; Int >= 30 — Interval for ProcessPoolExecutor analytics & rollup worker

[mqtt]
enabled = true                       ; true | false — Enable aiomqtt subscriber worker
host = core-mosquitto                ; Mosquitto hostname or IP (core-mosquitto for HA Add-on, or 192.168.0.199)
port = 1883                          ; Int 1-65535 — MQTT broker port
username = mqtt_soil                 ; MQTT username (leave blank for anonymous LAN broker)
password =                           ; MQTT password (masked as <REDACTED> in UI editor)
topic_prefix = tumi                  ; Root MQTT topic prefix -> subscribes to <topic_prefix>/+/moisture
client_id = ha_soil_monitor          ; MQTT client identifier
reconnect_max_seconds = 30           ; Int 5-300 — Max exponential backoff reconnect delay

[storage]
db_path = /data/soil_monitor.db      ; Path to SQLite WAL database (HA /data volume persists across rebuilds)
wal_mode = true                      ; true | false — Enable SQLite Write-Ahead Logging for concurrent reads
batch_flush_seconds = 1.0            ; Float >= 0.2 — Storage queue flush cadence

[analytics]
enabled = true                       ; true | false — Enable ProcessPoolExecutor multi-core analytics worker
max_workers = 2                      ; Int 1-4 — Worker processes for drying-rate & irrigation slope math
irrigation_jump_pct = 12.0           ; Float >= 3.0 — Moisture % jump between consecutive readings flagged as watering
slope_lookback_hours = 12            ; Int 2-72 — Window used to calculate %/hr moisture drying rate

[watchdog]
enabled = true                       ; true | false — Enable background stale-sensor watchdog task
check_interval_seconds = 60          ; Int 10-600 — How often watchdog checks last_seen timestamps
stale_multiplier = 2.5               ; Float >= 1.2 — Flag stale when silent > sleep_minutes * multiplier + grace
stale_grace_seconds = 180            ; Int >= 30 — Extra Wi-Fi / SNTP wake grace seconds before stale alert

[dashboard]
host = 0.0.0.0                       ; Bind host inside HA container
port = 7124                          ; Int 1-65535 — HTTP / HA Ingress port
poll_seconds = 5                     ; Int 2-60 — UI background telemetry refresh cadence
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor/lib/soilmonitor"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/lib/soilmonitor/__init__.py"
"""Yard Soil Monitor backend package."""

__all__ = [
    "config",
    "parms_watcher",
    "storage",
    "analytics",
    "coordinator",
    "mqtt_ingestor",
    "web_server",
]
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor/lib/soilmonitor"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/lib/soilmonitor/config.py"
"""Centralized runtime configuration loader for Yard Soil Monitor HA Add-on.

Loads defaults from lib/parms.ini (or /data/parms.ini inside Home Assistant OS),
applies environment overrides populated by run.sh / bashio, and exposes a live
SHA-256 baseline digest for ParmsWatcher change detection.
"""

from __future__ import annotations

import configparser
import hashlib
import os
import shutil
from pathlib import Path
from zoneinfo import ZoneInfo

APP_VERSION = "0.1.17"
APP_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.getenv("SOIL_DATA_DIR", str(APP_ROOT / "data"))).expanduser()
PARMS_TEMPLATE_PATH = APP_ROOT / "lib" / "parms.ini"
PARMS_PATH = Path(
    os.getenv("SOIL_PARMS_PATH", str(DATA_DIR / "parms.ini"))
).expanduser()

# Live configuration globals (populated by load_settings())
DISPLAY_TZ_NAME = "America/Los_Angeles"
DISPLAY_TZ = ZoneInfo(DISPLAY_TZ_NAME)
SITE_NAME = "Yard Soil Monitor"
RETENTION_DAYS = 90
ROLLUP_INTERVAL_SECONDS = 300

MQTT_ENABLED = True
MQTT_HOST = "core-mosquitto"
MQTT_PORT = 1883
MQTT_USER = "mqtt_soil"
MQTT_PASSWORD = ""
MQTT_TOPIC_PREFIX = "tumi"
MQTT_CLIENT_ID = "ha_soil_monitor"
MQTT_RECONNECT_MAX_SECONDS = 30

DB_PATH = str(DATA_DIR / "soil_monitor.db")
WAL_MODE = True
BATCH_FLUSH_SECONDS = 1.0

ANALYTICS_ENABLED = True
ANALYTICS_MAX_WORKERS = 2
IRRIGATION_JUMP_PCT = 12.0
SLOPE_LOOKBACK_HOURS = 12

WATCHDOG_ENABLED = True
WATCHDOG_CHECK_SECONDS = 60
STALE_MULTIPLIER = 2.5
STALE_GRACE_SECONDS = 180

DASHBOARD_HOST = "0.0.0.0"
DASHBOARD_PORT = 7124
DASHBOARD_POLL_SECONDS = 5

STARTUP_PARMS_SHA256 = ""

_TZ_ALIASES = {
    "PST": "America/Los_Angeles",
    "PDT": "America/Los_Angeles",
    "EST": "America/New_York",
    "EDT": "America/New_York",
    "CST": "America/Chicago",
    "CDT": "America/Chicago",
    "MST": "America/Denver",
    "MDT": "America/Denver",
    "UTC": "UTC",
}


def resolve_zoneinfo(raw_tz: str) -> tuple[str, ZoneInfo]:
    clean = str(raw_tz or "").strip() or "America/Los_Angeles"
    mapped = _TZ_ALIASES.get(clean.upper(), clean)
    try:
        return mapped, ZoneInfo(mapped)
    except Exception:
        return "UTC", ZoneInfo("UTC")


def ensure_parms_file() -> Path:
    """Ensure persistent PARMS_PATH exists (seeding from lib/parms.ini if absent)."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PARMS_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not PARMS_PATH.exists() and PARMS_TEMPLATE_PATH.exists():
        shutil.copy2(PARMS_TEMPLATE_PATH, PARMS_PATH)
    elif not PARMS_PATH.exists():
        PARMS_PATH.write_text("[general]\nsite_name = Yard Soil Monitor\n", encoding="utf-8")
    return PARMS_PATH


def compute_file_sha256(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def _strip_comment(raw: str) -> str:
    val = str(raw or "").strip()
    in_q = None
    for idx, ch in enumerate(val):
        if ch in ('"', "'"):
            if in_q is None:
                in_q = ch
            elif in_q == ch:
                in_q = None
        elif in_q is None and ch in (";", "#"):
            return val[:idx].strip()
    return val.strip().strip('"').strip("'")


def _as_bool(raw: str, default: bool) -> bool:
    clean = _strip_comment(raw).lower()
    if clean in ("true", "1", "yes", "on"):
        return True
    if clean in ("false", "0", "no", "off"):
        return False
    return default


def _as_int(raw: str, default: int, min_v: int, max_v: int) -> int:
    try:
        val = int(float(_strip_comment(raw)))
        return max(min_v, min(max_v, val))
    except (TypeError, ValueError):
        return default


def _as_float(raw: str, default: float, min_v: float, max_v: float) -> float:
    try:
        val = float(_strip_comment(raw))
        return max(min_v, min(max_v, val))
    except (TypeError, ValueError):
        return default


def load_settings(ini_override: str | None = None) -> Path:
    """Load INI + HA bashio env overrides and record STARTUP_PARMS_SHA256."""
    global PARMS_PATH, DISPLAY_TZ_NAME, DISPLAY_TZ, SITE_NAME, RETENTION_DAYS, ROLLUP_INTERVAL_SECONDS
    global MQTT_ENABLED, MQTT_HOST, MQTT_PORT, MQTT_USER, MQTT_PASSWORD, MQTT_TOPIC_PREFIX
    global MQTT_CLIENT_ID, MQTT_RECONNECT_MAX_SECONDS
    global DB_PATH, WAL_MODE, BATCH_FLUSH_SECONDS
    global ANALYTICS_ENABLED, ANALYTICS_MAX_WORKERS, IRRIGATION_JUMP_PCT, SLOPE_LOOKBACK_HOURS
    global WATCHDOG_ENABLED, WATCHDOG_CHECK_SECONDS, STALE_MULTIPLIER, STALE_GRACE_SECONDS
    global DASHBOARD_HOST, DASHBOARD_PORT, DASHBOARD_POLL_SECONDS, STARTUP_PARMS_SHA256

    if ini_override:
        PARMS_PATH = Path(ini_override).expanduser()

    path = ensure_parms_file()
    parser = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
    parser.read(path, encoding="utf-8-sig")

    def _get(sec: str, key: str, fallback: str = "") -> str:
        if parser.has_option(sec, key):
            return _strip_comment(parser.get(sec, key, fallback=fallback))
        return fallback

    tz_raw = os.getenv("SOIL_TIMEZONE") or _get("general", "timezone", DISPLAY_TZ_NAME)
    DISPLAY_TZ_NAME, DISPLAY_TZ = resolve_zoneinfo(tz_raw)
    SITE_NAME = os.getenv("SOIL_SITE_NAME") or _get("general", "site_name", SITE_NAME)
    RETENTION_DAYS = _as_int(
        os.getenv("SOIL_RETENTION_DAYS") or _get("general", "retention_days", str(RETENTION_DAYS)),
        90,
        7,
        3650,
    )
    ROLLUP_INTERVAL_SECONDS = _as_int(
        _get("general", "rollup_interval_seconds", str(ROLLUP_INTERVAL_SECONDS)),
        300,
        30,
        3600,
    )

    MQTT_ENABLED = _as_bool(_get("mqtt", "enabled", "true"), True)
    MQTT_HOST = os.getenv("SOIL_MQTT_HOST") or _get("mqtt", "host", MQTT_HOST)
    MQTT_PORT = _as_int(
        os.getenv("SOIL_MQTT_PORT") or _get("mqtt", "port", str(MQTT_PORT)),
        1883,
        1,
        65535,
    )
    MQTT_USER = os.getenv("SOIL_MQTT_USER", _get("mqtt", "username", MQTT_USER))
    MQTT_PASSWORD = os.getenv("SOIL_MQTT_PASSWORD", _get("mqtt", "password", ""))
    MQTT_TOPIC_PREFIX = (
        os.getenv("SOIL_MQTT_TOPIC_PREFIX") or _get("mqtt", "topic_prefix", MQTT_TOPIC_PREFIX)
    ).strip("/") or "tumi"
    MQTT_CLIENT_ID = _get("mqtt", "client_id", MQTT_CLIENT_ID) or "ha_soil_monitor"
    MQTT_RECONNECT_MAX_SECONDS = _as_int(_get("mqtt", "reconnect_max_seconds", "30"), 30, 5, 300)

    default_db = str(DATA_DIR / "soil_monitor.db")
    DB_PATH = os.getenv("SOIL_DB_PATH") or _get("storage", "db_path", default_db)
    WAL_MODE = _as_bool(_get("storage", "wal_mode", "true"), True)
    BATCH_FLUSH_SECONDS = _as_float(_get("storage", "batch_flush_seconds", "1.0"), 1.0, 0.2, 30.0)

    ANALYTICS_ENABLED = _as_bool(_get("analytics", "enabled", "true"), True)
    ANALYTICS_MAX_WORKERS = _as_int(_get("analytics", "max_workers", "2"), 2, 1, 4)
    IRRIGATION_JUMP_PCT = _as_float(_get("analytics", "irrigation_jump_pct", "12.0"), 12.0, 3.0, 60.0)
    SLOPE_LOOKBACK_HOURS = _as_int(_get("analytics", "slope_lookback_hours", "12"), 12, 2, 72)

    WATCHDOG_ENABLED = _as_bool(_get("watchdog", "enabled", "true"), True)
    WATCHDOG_CHECK_SECONDS = _as_int(_get("watchdog", "check_interval_seconds", "60"), 60, 10, 600)
    STALE_MULTIPLIER = _as_float(_get("watchdog", "stale_multiplier", "2.5"), 2.5, 1.2, 12.0)
    STALE_GRACE_SECONDS = _as_int(_get("watchdog", "stale_grace_seconds", "180"), 180, 30, 3600)

    DASHBOARD_HOST = os.getenv("SOIL_DASHBOARD_HOST") or _get("dashboard", "host", "0.0.0.0")
    DASHBOARD_PORT = _as_int(
        os.getenv("PORT") or os.getenv("SOIL_DASHBOARD_PORT") or _get("dashboard", "port", "7124"),
        7124,
        1,
        65535,
    )
    DASHBOARD_POLL_SECONDS = _as_int(_get("dashboard", "poll_seconds", "5"), 5, 2, 60)

    STARTUP_PARMS_SHA256 = compute_file_sha256(path)
    return path
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor/lib/soilmonitor"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/lib/soilmonitor/parms_watcher.py"
"""Background parms.ini change watcher and secret-redacting INI editor helpers.

Directly adapted from multiStreamRSI's lib/multistream/parms_watcher.py pattern:
- Masks password/token/secret INI keys with <REDACTED> when sending to the UI.
- Preserves existing disk secrets cleanly if <REDACTED> is left untouched on save.
- Validates INI syntax & numeric bounds before atomic write.
- Computes SHA-256 against STARTUP_PARMS_SHA256 so the UI shows In Sync / Restart Required.
"""

from __future__ import annotations

import asyncio
import configparser
import logging
import os
import re
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from lib.soilmonitor import config as _cfg

REDACTED_SENTINEL = "<REDACTED>"
MAX_PARMS_BYTES = 262144
_IO_LOCK = threading.Lock()
_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*(?:[;#].*)?$")
_SECRET_SUBSTRINGS = ("password", "passwd", "secret", "token", "api_key", "apikey")


class ParmsValidationError(ValueError):
    def __init__(self, errors: list[dict], message: Optional[str] = None):
        self.errors = list(errors or [])
        if message is None and self.errors:
            e0 = self.errors[0]
            loc = f"Line {e0.get('line')} " if e0.get("line") else ""
            message = f"{loc}[{e0.get('section', 'parms')}] {e0.get('key', '')}: {e0.get('reason', 'Invalid value')}".strip()
        super().__init__(message or "Invalid parms.ini configuration.")


def _is_secret_key(section_l: str, key_l: str) -> bool:
    return any(tok in key_l for tok in _SECRET_SUBSTRINGS)


def _split_value_and_comment(val_part: str) -> tuple[str, str, str]:
    in_q: Optional[str] = None
    comment_idx: Optional[int] = None
    for idx, ch in enumerate(val_part):
        if ch in ('"', "'"):
            if in_q is None:
                in_q = ch
            elif in_q == ch:
                in_q = None
        elif in_q is None and ch in (";", "#"):
            comment_idx = idx
            break
    before = val_part[:comment_idx] if comment_idx is not None else val_part
    comment = val_part[comment_idx:] if comment_idx is not None else ""
    trimmed = before.rstrip()
    ws_after = before[len(trimmed):]
    lead_len = len(trimmed) - len(trimmed.lstrip())
    return trimmed[:lead_len], trimmed[lead_len:], ws_after + comment


def redact_parms_ini_text(raw_text: str) -> tuple[str, list[dict], int]:
    """Return (redacted_text, sections_index, redacted_count)."""
    lines = raw_text.splitlines(keepends=True)
    out_lines: list[str] = []
    sections: list[dict] = []
    seen: set[str] = set()
    cur_sec = ""
    redacted = 0

    for line_no, line in enumerate(lines, start=1):
        nl = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
        body = line[: -len(nl)] if nl else line
        stripped = body.strip()
        m = _SECTION_RE.match(body)
        if m:
            sec_raw = m.group(1).strip()
            cur_sec = sec_raw.lower()
            if cur_sec not in seen:
                seen.add(cur_sec)
                sections.append({"name": sec_raw, "line": line_no})
            out_lines.append(line)
            continue
        if not stripped or stripped[0] in (";", "#") or "=" not in body:
            out_lines.append(line)
            continue
        key_part, val_part = body.split("=", 1)
        key_l = key_part.strip().lower()
        if _is_secret_key(cur_sec, key_l):
            lws, val_core, trailing = _split_value_and_comment(val_part)
            if val_core.strip():
                redacted += 1
                out_lines.append(f"{key_part}={lws}{REDACTED_SENTINEL}{trailing}{nl}")
            else:
                out_lines.append(line)
        else:
            out_lines.append(line)

    return "".join(out_lines), sections, redacted


def merge_redacted_parms_ini_text(edited_text: str, existing_raw_text: str) -> str:
    """Restore untouched <REDACTED> placeholders from existing_raw_text."""
    existing_secrets: dict[tuple[str, str], str] = {}
    cur_sec = ""
    for line in existing_raw_text.splitlines():
        body = line.rstrip("\r\n")
        m = _SECTION_RE.match(body)
        if m:
            cur_sec = m.group(1).strip().lower()
            continue
        if "=" not in body or body.strip().startswith((";", "#")):
            continue
        k, v = body.split("=", 1)
        kl = k.strip().lower()
        if _is_secret_key(cur_sec, kl):
            _lws, core, _tr = _split_value_and_comment(v)
            if core.strip():
                existing_secrets[(cur_sec, kl)] = core

    out_lines: list[str] = []
    cur_sec = ""
    for line_no, line in enumerate(edited_text.splitlines(keepends=True), start=1):
        nl = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
        body = line[: -len(nl)] if nl else line
        m = _SECTION_RE.match(body)
        if m:
            cur_sec = m.group(1).strip().lower()
            out_lines.append(line)
            continue
        if "=" not in body or body.strip().startswith((";", "#")):
            out_lines.append(line)
            continue
        k, v = body.split("=", 1)
        kl = k.strip().lower()
        if not _is_secret_key(cur_sec, kl):
            out_lines.append(line)
            continue
        lws, core, trailing = _split_value_and_comment(v)
        if core.strip() in (REDACTED_SENTINEL, f'"{REDACTED_SENTINEL}"', f"'{REDACTED_SENTINEL}'"):
            orig = existing_secrets.get((cur_sec, kl))
            if not orig:
                raise ParmsValidationError([
                    {"line": line_no, "section": cur_sec, "key": k.strip(), "reason": "No prior secret exists on disk for <REDACTED>."}
                ])
            out_lines.append(f"{k}={lws}{orig}{trailing}{nl}")
        else:
            out_lines.append(line)
    return "".join(out_lines)


def validate_parms_text(text: str) -> None:
    if len(text.encode("utf-8")) > MAX_PARMS_BYTES:
        raise ParmsValidationError([{"line": 1, "section": "parms.ini", "key": "", "reason": "File exceeds 256 KB limit."}])
    parser = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
    try:
        parser.read_string(text)
    except configparser.Error as exc:
        raise ParmsValidationError([{"line": getattr(exc, "lineno", 1), "section": "ini", "key": "", "reason": str(exc)}]) from exc

    errors: list[dict] = []
    if parser.has_option("mqtt", "port"):
        raw_port = _split_value_and_comment(parser.get("mqtt", "port"))[1]
        try:
            p = int(raw_port)
            if not (1 <= p <= 65535):
                raise ValueError
        except ValueError:
            errors.append({"section": "mqtt", "key": "port", "reason": "MQTT port must be between 1 and 65535."})

    if parser.has_option("dashboard", "port"):
        raw_dp = _split_value_and_comment(parser.get("dashboard", "port"))[1]
        try:
            p = int(raw_dp)
            if not (1 <= p <= 65535):
                raise ValueError
        except ValueError:
            errors.append({"section": "dashboard", "key": "port", "reason": "Dashboard port must be between 1 and 65535."})

    if errors:
        raise ParmsValidationError(errors)


def read_redacted_parms_ini() -> dict:
    path = _cfg.ensure_parms_file()
    with _IO_LOCK:
        raw_text = path.read_text(encoding="utf-8-sig")
        sha = _cfg.compute_file_sha256(path)
    redacted_text, sections, redacted_count = redact_parms_ini_text(raw_text)
    return {
        "path": str(path),
        "content": redacted_text,
        "sections": sections,
        "redacted_count": redacted_count,
        "sha256": sha,
        "startup_sha256": _cfg.STARTUP_PARMS_SHA256,
        "restart_required": bool(sha and _cfg.STARTUP_PARMS_SHA256 and sha != _cfg.STARTUP_PARMS_SHA256),
    }


def save_parms_ini_with_secret_preservation(edited_text: str) -> dict:
    path = _cfg.ensure_parms_file()
    with _IO_LOCK:
        existing_raw = path.read_text(encoding="utf-8-sig") if path.exists() else ""
        merged = merge_redacted_parms_ini_text(edited_text, existing_raw)
        validate_parms_text(merged)
        fd, tmp_name = tempfile.mkstemp(prefix=".parms.", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(merged)
            os.replace(tmp_name, path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        sha = _cfg.compute_file_sha256(path)
    return {
        "status": "ok",
        "path": str(path),
        "sha256": sha,
        "startup_sha256": _cfg.STARTUP_PARMS_SHA256,
        "restart_required": bool(sha and _cfg.STARTUP_PARMS_SHA256 and sha != _cfg.STARTUP_PARMS_SHA256),
    }


class ParmsWatcher:
    """Async background worker monitoring parms.ini SHA-256 changes against startup."""

    provider = "PARMS_WATCHER"

    def __init__(self, coordinator, poll_interval_seconds: float = 2.0):
        self.coordinator = coordinator
        self.poll_interval = max(1.0, float(poll_interval_seconds))
        self._restarting = False

    def mark_restarting(self, value: bool = True) -> None:
        self._restarting = bool(value)

    async def run(self) -> None:
        self.coordinator.set_connected(self.provider, True)
        while True:
            try:
                path = _cfg.PARMS_PATH
                cur_sha = _cfg.compute_file_sha256(path)
                dirty = bool(
                    cur_sha
                    and _cfg.STARTUP_PARMS_SHA256
                    and cur_sha != _cfg.STARTUP_PARMS_SHA256
                )
                self.coordinator.update_parms_status(
                    {
                        "path": str(path),
                        "startup_sha256": _cfg.STARTUP_PARMS_SHA256,
                        "current_sha256": cur_sha,
                        "restart_required": dirty,
                        "restarting": self._restarting,
                        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
                    }
                )
            except Exception as exc:
                logging.warning("PARMS_WATCHER_ERROR detail=%s", exc)
            await asyncio.sleep(self.poll_interval)
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor/lib/soilmonitor"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/lib/soilmonitor/storage.py"
"""Thread-safe SQLite WAL persistence for multi-sensor soil telemetry & CRUD."""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from lib.soilmonitor import config as _cfg


def clamp_moisture_pct(voltage: Optional[float], dry_v: float, wet_v: float) -> Optional[float]:
    if voltage is None:
        return None
    if voltage < 0.40:
        return None
    span = float(dry_v) - float(wet_v)
    if span <= 0.05:
        return 0.0
    pct = ((float(dry_v) - float(voltage)) / span) * 100.0
    return round(max(0.0, min(100.0, pct)), 1)


def classify_level(voltage: Optional[float], moisture_pct: Optional[float], dry_alert_pct: float) -> str:
    if voltage is None or voltage < 0.40:
        return "fault"
    if moisture_pct is None:
        return "fault"
    if moisture_pct < float(dry_alert_pct):
        return "dry"
    if moisture_pct < 65.0:
        return "moist"
    return "wet"


class SoilStorage:
    """Thread-safe SQLite WAL backend supporting 12-50+ ESP32 yard nodes."""

    def __init__(self, db_path: str | Path | None = None):
        self.db_path = Path(db_path or _cfg.DB_PATH)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False, timeout=15.0)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            if _cfg.WAL_MODE:
                cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA synchronous=NORMAL;")
            cur.execute("PRAGMA foreign_keys=ON;")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS sensors (
                    device_id TEXT PRIMARY KEY,
                    friendly_name TEXT NOT NULL,
                    zone TEXT NOT NULL DEFAULT 'Garden',
                    chip TEXT NOT NULL DEFAULT 'XIAO ESP32-S3',
                    dry_v REAL NOT NULL DEFAULT 2.45,
                    wet_v REAL NOT NULL DEFAULT 1.05,
                    dry_alert_pct REAL NOT NULL DEFAULT 28.0,
                    sleep_minutes INTEGER NOT NULL DEFAULT 30,
                    active INTEGER NOT NULL DEFAULT 1,
                    notes TEXT NOT NULL DEFAULT '',
                    created_ts INTEGER NOT NULL,
                    updated_ts INTEGER NOT NULL
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS readings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_id TEXT NOT NULL,
                    ts INTEGER NOT NULL,
                    voltage REAL,
                    moisture_pct REAL,
                    level TEXT NOT NULL,
                    rssi_dbm INTEGER,
                    chip TEXT,
                    source TEXT,
                    raw_payload TEXT
                );
                """
            )
            cur.execute("CREATE INDEX IF NOT EXISTS idx_readings_dev_ts ON readings(device_id, ts);")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS discovered_unregistered (
                    device_id TEXT PRIMARY KEY,
                    chip TEXT,
                    last_voltage REAL,
                    last_level TEXT,
                    last_rssi_dbm INTEGER,
                    topic TEXT,
                    last_seen_ts INTEGER NOT NULL,
                    message_count INTEGER NOT NULL DEFAULT 1
                );
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass

    def list_sensors(self, include_archived: bool = True) -> list[dict[str, Any]]:
        with self._lock:
            cur = self._conn.cursor()
            sql = """
                SELECT
                    s.*,
                    r.ts AS last_ts,
                    r.voltage AS last_voltage,
                    r.moisture_pct AS last_moisture_pct,
                    r.level AS last_level,
                    r.rssi_dbm AS last_rssi_dbm,
                    r.source AS last_source
                FROM sensors s
                LEFT JOIN readings r ON r.id = (
                    SELECT id FROM readings r2
                    WHERE r2.device_id = s.device_id
                    ORDER BY r2.ts DESC, r2.id DESC
                    LIMIT 1
                )
            """
            if not include_archived:
                sql += " WHERE s.active = 1"
            sql += " ORDER BY s.active DESC, s.zone ASC, s.friendly_name ASC;"
            rows = cur.execute(sql).fetchall()
            return [dict(row) for row in rows]

    def get_sensor(self, device_id: str) -> Optional[dict[str, Any]]:
        clean = str(device_id or "").strip()
        if not clean:
            return None
        with self._lock:
            row = self._conn.execute("SELECT * FROM sensors WHERE device_id = ?", (clean,)).fetchone()
            return dict(row) if row is not None else None

    def upsert_sensor(self, payload: dict[str, Any]) -> dict[str, Any]:
        device_id = str(payload.get("device_id") or "").strip()
        if not device_id:
            raise ValueError("device_id is required")
        friendly_name = str(payload.get("friendly_name") or device_id).strip()
        zone = str(payload.get("zone") or "Garden").strip() or "Garden"
        chip = str(payload.get("chip") or "XIAO ESP32-S3").strip() or "XIAO ESP32-S3"
        dry_v = round(float(payload.get("dry_v", 2.45)), 3)
        wet_v = round(float(payload.get("wet_v", 1.05)), 3)
        if dry_v <= wet_v + 0.05:
            raise ValueError("dry_v must be at least 0.05V higher than wet_v")
        dry_alert_pct = max(5.0, min(85.0, round(float(payload.get("dry_alert_pct", 28.0)), 1)))
        sleep_minutes = max(1, min(1440, int(payload.get("sleep_minutes", 30))))
        active = 1 if bool(payload.get("active", True)) else 0
        notes = str(payload.get("notes") or "").strip()[:500]
        now_ts = int(time.time())

        with self._lock:
            existing = self._conn.execute(
                "SELECT created_ts FROM sensors WHERE device_id = ?", (device_id,)
            ).fetchone()
            created_ts = int(existing["created_ts"]) if existing else now_ts
            self._conn.execute(
                """
                INSERT INTO sensors (
                    device_id, friendly_name, zone, chip, dry_v, wet_v,
                    dry_alert_pct, sleep_minutes, active, notes, created_ts, updated_ts
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    friendly_name = excluded.friendly_name,
                    zone = excluded.zone,
                    chip = excluded.chip,
                    dry_v = excluded.dry_v,
                    wet_v = excluded.wet_v,
                    dry_alert_pct = excluded.dry_alert_pct,
                    sleep_minutes = excluded.sleep_minutes,
                    active = excluded.active,
                    notes = excluded.notes,
                    updated_ts = excluded.updated_ts;
                """,
                (
                    device_id, friendly_name, zone, chip, dry_v, wet_v,
                    dry_alert_pct, sleep_minutes, active, notes, created_ts, now_ts,
                ),
            )
            self._conn.execute(
                "DELETE FROM discovered_unregistered WHERE device_id = ?", (device_id,)
            )
            self._conn.commit()
        return self.get_sensor(device_id) or {}

    def delete_sensor(self, device_id: str, purge_history: bool = False) -> bool:
        clean = str(device_id or "").strip()
        if not clean:
            return False
        with self._lock:
            cur = self._conn.execute("DELETE FROM sensors WHERE device_id = ?", (clean,))
            if purge_history:
                self._conn.execute("DELETE FROM readings WHERE device_id = ?", (clean,))
            self._conn.commit()
            return cur.rowcount > 0

    def list_unregistered(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM discovered_unregistered ORDER BY last_seen_ts DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def ingest_reading(
        self,
        *,
        device_id: str,
        chip: str,
        voltage: Optional[float],
        level: str,
        source: str,
        rssi_dbm: Optional[int],
        ts: Optional[int],
        topic: str = "",
        raw_payload: str = "",
    ) -> dict[str, Any]:
        clean_id = str(device_id or "").strip()
        eff_ts = int(ts) if ts and int(ts) > 1_600_000_000 else int(time.time())
        with self._lock:
            sensor = self._conn.execute(
                "SELECT * FROM sensors WHERE device_id = ?", (clean_id,)
            ).fetchone()
            if sensor is None:
                self._conn.execute(
                    """
                    INSERT INTO discovered_unregistered (
                        device_id, chip, last_voltage, last_level, last_rssi_dbm,
                        topic, last_seen_ts, message_count
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                    ON CONFLICT(device_id) DO UPDATE SET
                        chip = excluded.chip,
                        last_voltage = excluded.last_voltage,
                        last_level = excluded.last_level,
                        last_rssi_dbm = excluded.last_rssi_dbm,
                        topic = excluded.topic,
                        last_seen_ts = excluded.last_seen_ts,
                        message_count = discovered_unregistered.message_count + 1;
                    """,
                    (clean_id, chip, voltage, level, rssi_dbm, topic, eff_ts),
                )
                self._conn.commit()
                return {"registered": False, "device_id": clean_id, "ts": eff_ts}

            pct = clamp_moisture_pct(voltage, float(sensor["dry_v"]), float(sensor["wet_v"]))
            eff_level = classify_level(voltage, pct, float(sensor["dry_alert_pct"]))
            self._conn.execute(
                """
                INSERT INTO readings (
                    device_id, ts, voltage, moisture_pct, level, rssi_dbm, chip, source, raw_payload
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (clean_id, eff_ts, voltage, pct, eff_level, rssi_dbm, chip, source, raw_payload[:1000]),
            )
            self._conn.commit()
            return {
                "registered": True,
                "device_id": clean_id,
                "ts": eff_ts,
                "voltage": voltage,
                "moisture_pct": pct,
                "level": eff_level,
                "rssi_dbm": rssi_dbm,
            }

    def query_history(
        self,
        *,
        device_ids: Optional[list[str]] = None,
        hours: float = 24.0,
        limit_per_sensor: int = 720,
    ) -> dict[str, list[dict[str, Any]]]:
        cutoff = int(time.time() - max(1.0, float(hours)) * 3600)
        with self._lock:
            if device_ids:
                ids = [str(d).strip() for d in device_ids if str(d).strip()]
            else:
                ids = [
                    r["device_id"]
                    for r in self._conn.execute("SELECT device_id FROM sensors WHERE active = 1").fetchall()
                ]
            out: dict[str, list[dict[str, Any]]] = {}
            for dev_id in ids:
                rows = self._conn.execute(
                    """
                    SELECT ts, voltage, moisture_pct, level, rssi_dbm
                    FROM readings
                    WHERE device_id = ? AND ts >= ?
                    ORDER BY ts ASC
                    LIMIT ?;
                    """,
                    (dev_id, cutoff, int(limit_per_sensor)),
                ).fetchall()
                out[dev_id] = [dict(r) for r in rows]
            return out

    def prune_old_readings(self, retention_days: int) -> int:
        cutoff = int(time.time() - max(7, int(retention_days)) * 86400)
        with self._lock:
            cur = self._conn.execute("DELETE FROM readings WHERE ts < ?", (cutoff,))
            self._conn.commit()
            return int(cur.rowcount or 0)

    def db_stats(self) -> dict[str, Any]:
        with self._lock:
            s_cnt = self._conn.execute("SELECT COUNT(*) FROM sensors").fetchone()[0]
            r_cnt = self._conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
            u_cnt = self._conn.execute("SELECT COUNT(*) FROM discovered_unregistered").fetchone()[0]
        try:
            size_kb = round(self.db_path.stat().st_size / 1024.0, 1)
        except OSError:
            size_kb = 0.0
        return {
            "sensors_count": int(s_cnt),
            "readings_count": int(r_cnt),
            "unregistered_count": int(u_cnt),
            "db_size_kb": size_kb,
            "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        }
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor/lib/soilmonitor"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/lib/soilmonitor/analytics.py"
"""CPU-isolated multiprocessing analytics executed in ProcessPoolExecutor.

Mirrors multiStreamRSI's parallel analytics philosophy without blocking the asyncio
MQTT ingestion or HTTP web server loops. Computes linear drying rates (%/hr),
irrigation jump detection, 24h min/avg/max moisture, and RSSI stability per node.
"""

from __future__ import annotations

from typing import Any


def compute_sensor_analytics_batch(
    history_by_sensor: dict[str, list[dict[str, Any]]],
    *,
    irrigation_jump_pct: float = 12.0,
) -> dict[str, dict[str, Any]]:
    """Pure-Python batch computation suitable for ProcessPoolExecutor pickling."""
    results: dict[str, dict[str, Any]] = {}

    for device_id, points in history_by_sensor.items():
        valid = [p for p in points if p.get("moisture_pct") is not None]
        if not valid:
            results[device_id] = {
                "sample_count": len(points),
                "drying_rate_pct_per_hr": None,
                "min_moisture_pct": None,
                "max_moisture_pct": None,
                "avg_moisture_pct": None,
                "avg_rssi_dbm": None,
                "last_irrigation_ts": None,
                "irrigation_events": 0,
            }
            continue

        pcts = [float(p["moisture_pct"]) for p in valid]
        rssis = [int(p["rssi_dbm"]) for p in valid if p.get("rssi_dbm") is not None]

        # Detect irrigation surges
        last_irrig_ts = None
        irrig_count = 0
        for idx in range(1, len(valid)):
            delta = float(valid[idx]["moisture_pct"]) - float(valid[idx - 1]["moisture_pct"])
            if delta >= float(irrigation_jump_pct):
                irrig_count += 1
                last_irrig_ts = int(valid[idx]["ts"])

        # Ordinary least-squares slope since most recent irrigation (or full window)
        slope_window = [p for p in valid if last_irrig_ts is None or int(p["ts"]) >= last_irrig_ts]
        slope_pct_hr = None
        if len(slope_window) >= 3:
            t0 = float(slope_window[0]["ts"])
            xs = [(float(p["ts"]) - t0) / 3600.0 for p in slope_window]
            ys = [float(p["moisture_pct"]) for p in slope_window]
            span_h = xs[-1] - xs[0]
            if span_h >= 0.25:
                mx = sum(xs) / len(xs)
                my = sum(ys) / len(ys)
                denom = sum((x - mx) ** 2 for x in xs)
                if denom > 1e-6:
                    numer = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
                    slope_pct_hr = round(numer / denom, 2)

        results[device_id] = {
            "sample_count": len(valid),
            "drying_rate_pct_per_hr": slope_pct_hr,
            "min_moisture_pct": round(min(pcts), 1),
            "max_moisture_pct": round(max(pcts), 1),
            "avg_moisture_pct": round(sum(pcts) / len(pcts), 1),
            "avg_rssi_dbm": round(sum(rssis) / len(rssis), 1) if rssis else None,
            "last_irrigation_ts": last_irrig_ts,
            "irrigation_events": irrig_count,
        }

    return results
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor/lib/soilmonitor"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/lib/soilmonitor/coordinator.py"
"""Single-owner event-loop Coordinator for multi-sensor collection, analytics & watchdog.

Mirrors multiStreamRSI's MinuteCoordinator design:
- Single authoritative state owner updated cleanly by isolated async tasks.
- Dispatches batched CPU analytics to a ProcessPoolExecutor without blocking asyncio.
- Runs the StaleWatchdog check on configured sleep_minutes * multiplier + grace.
"""

from __future__ import annotations

import asyncio
import logging
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from typing import Any, Optional

from lib.soilmonitor import config as _cfg
from lib.soilmonitor.analytics import compute_sensor_analytics_batch
from lib.soilmonitor.storage import SoilStorage


class SoilCoordinator:
    def __init__(self, storage: SoilStorage, run_id: str, executor: Optional[ProcessPoolExecutor] = None):
        self.storage = storage
        self.run_id = run_id
        self.executor = executor
        self.started_at = datetime.now(timezone.utc)
        self.connected: dict[str, bool] = {}
        self.worker_errors: dict[str, str] = {}
        self.parms_status: dict[str, Any] = {
            "path": str(_cfg.PARMS_PATH),
            "startup_sha256": _cfg.STARTUP_PARMS_SHA256,
            "current_sha256": _cfg.STARTUP_PARMS_SHA256,
            "restart_required": False,
            "restarting": False,
        }
        self.analytics_by_sensor: dict[str, dict[str, Any]] = {}
        self.stale_devices: set[str] = set()
        self.messages_ingested = 0
        self.last_mqtt_ingest_ts: Optional[int] = None
        self.last_analytics_duration_ms: Optional[float] = None
        self._ingest_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=2048)

    def set_connected(self, worker_name: str, state: bool, error_msg: str = "") -> None:
        self.connected[worker_name] = bool(state)
        if error_msg:
            self.worker_errors[worker_name] = str(error_msg)[:240]
        elif state:
            self.worker_errors.pop(worker_name, None)

    def update_parms_status(self, payload: dict[str, Any]) -> None:
        self.parms_status = dict(payload)

    async def enqueue_mqtt_reading(self, reading: dict[str, Any]) -> None:
        try:
            self._ingest_queue.put_nowait(reading)
        except asyncio.QueueFull:
            logging.warning("MQTT_INGEST_QUEUE_FULL dropping oldest message")
            try:
                _ = self._ingest_queue.get_nowait()
                self._ingest_queue.put_nowait(reading)
            except Exception:
                pass

    async def run_storage_worker(self) -> None:
        """Dedicated async consumer draining MQTT readings to SQLite WAL."""
        self.set_connected("STORAGE_WORKER", True)
        last_prune = 0.0
        while True:
            try:
                item = await asyncio.wait_for(self._ingest_queue.get(), timeout=_cfg.BATCH_FLUSH_SECONDS)
                batch = [item]
                while not self._ingest_queue.empty() and len(batch) < 100:
                    batch.append(self._ingest_queue.get_nowait())

                def _write_batch() -> list[dict[str, Any]]:
                    results = []
                    for msg in batch:
                        res = self.storage.ingest_reading(**msg)
                        results.append(res)
                    return results

                outcomes = await asyncio.to_thread(_write_batch)
                for res in outcomes:
                    self.messages_ingested += 1
                    self.last_mqtt_ingest_ts = max(self.last_mqtt_ingest_ts or 0, int(res.get("ts") or 0))
            except asyncio.TimeoutError:
                pass
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logging.error("STORAGE_WORKER_ERROR detail=%s", exc)
                self.set_connected("STORAGE_WORKER", False, str(exc))
                await asyncio.sleep(2.0)
                self.set_connected("STORAGE_WORKER", True)

            now_mono = time.monotonic()
            if now_mono - last_prune > 3600.0:
                last_prune = now_mono
                try:
                    pruned = await asyncio.to_thread(self.storage.prune_old_readings, _cfg.RETENTION_DAYS)
                    if pruned > 0:
                        logging.info("SQLITE_RETENTION_PRUNED rows=%d retention_days=%d", pruned, _cfg.RETENTION_DAYS)
                except Exception as exc:
                    logging.warning("SQLITE_PRUNE_ERROR detail=%s", exc)

    async def run_analytics_pool_worker(self) -> None:
        """Runs CPU-heavy drying slope & irrigation detection inside ProcessPoolExecutor."""
        if not _cfg.ANALYTICS_ENABLED:
            self.set_connected("ANALYTICS_POOL", False, "Disabled in parms.ini")
            await asyncio.Event().wait()
            return

        self.set_connected("ANALYTICS_POOL", True)
        loop = asyncio.get_running_loop()
        while True:
            t0 = time.monotonic()
            try:
                hist = await asyncio.to_thread(
                    self.storage.query_history,
                    hours=float(_cfg.SLOPE_LOOKBACK_HOURS),
                    limit_per_sensor=1440,
                )
                if hist:
                    if self.executor is not None:
                        computed = await loop.run_in_executor(
                            self.executor,
                            compute_sensor_analytics_batch,
                            hist,
                        )
                    else:
                        computed = compute_sensor_analytics_batch(
                            hist, irrigation_jump_pct=_cfg.IRRIGATION_JUMP_PCT
                        )
                    self.analytics_by_sensor = computed
                self.last_analytics_duration_ms = round((time.monotonic() - t0) * 1000.0, 2)
                self.set_connected("ANALYTICS_POOL", True)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logging.error("ANALYTICS_POOL_ERROR detail=%s", exc)
                self.set_connected("ANALYTICS_POOL", False, str(exc))
            await asyncio.sleep(_cfg.ROLLUP_INTERVAL_SECONDS)

    async def run_stale_watchdog(self) -> None:
        """Tracks sensors that missed sleep_minutes * multiplier + grace without LWT churn."""
        if not _cfg.WATCHDOG_ENABLED:
            self.set_connected("STALE_WATCHDOG", False, "Disabled in parms.ini")
            await asyncio.Event().wait()
            return

        self.set_connected("STALE_WATCHDOG", True)
        while True:
            try:
                sensors = await asyncio.to_thread(self.storage.list_sensors, False)
                now_ts = int(time.time())
                stale: set[str] = set()
                for s in sensors:
                    last_ts = s.get("last_ts")
                    sleep_s = max(60, int(s.get("sleep_minutes") or 30) * 60)
                    max_age_s = sleep_s * float(_cfg.STALE_MULTIPLIER) + float(_cfg.STALE_GRACE_SECONDS)
                    if last_ts is None or (now_ts - int(last_ts)) > max_age_s:
                        stale.add(s["device_id"])
                self.stale_devices = stale
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logging.warning("STALE_WATCHDOG_ERROR detail=%s", exc)
            await asyncio.sleep(_cfg.WATCHDOG_CHECK_SECONDS)

    async def build_dashboard_state(self) -> dict[str, Any]:
        sensors, unregistered, db_stats = await asyncio.gather(
            asyncio.to_thread(self.storage.list_sensors, True),
            asyncio.to_thread(self.storage.list_unregistered),
            asyncio.to_thread(self.storage.db_stats),
        )
        now_ts = int(time.time())
        enriched_sensors: list[dict[str, Any]] = []
        for s in sensors:
            dev_id = s["device_id"]
            last_ts = s.get("last_ts")
            sleep_s = max(60, int(s.get("sleep_minutes") or 30) * 60)
            max_age_s = sleep_s * float(_cfg.STALE_MULTIPLIER) + float(_cfg.STALE_GRACE_SECONDS)
            is_stale = bool(s.get("active")) and (last_ts is None or (now_ts - int(last_ts)) > max_age_s)
            row = dict(s)
            row["active"] = bool(s.get("active"))
            row["is_stale"] = is_stale
            row["age_seconds"] = (now_ts - int(last_ts)) if last_ts else None
            row["analytics"] = self.analytics_by_sensor.get(dev_id, {})
            enriched_sensors.append(row)

        return {
            "app_version": _cfg.APP_VERSION,
            "run_id": self.run_id,
            "site_name": _cfg.SITE_NAME,
            "timezone": _cfg.DISPLAY_TZ_NAME,
            "topic_prefix": _cfg.MQTT_TOPIC_PREFIX,
            "mqtt_host": _cfg.MQTT_HOST,
            "mqtt_port": _cfg.MQTT_PORT,
            "poll_seconds": _cfg.DASHBOARD_POLL_SECONDS,
            "server_ts": now_ts,
            "messages_ingested": self.messages_ingested,
            "last_mqtt_ingest_ts": self.last_mqtt_ingest_ts,
            "last_analytics_duration_ms": self.last_analytics_duration_ms,
            "workers": {
                k: {
                    "connected": bool(v),
                    "error": self.worker_errors.get(k),
                }
                for k, v in self.connected.items()
            },
            "parms_status": self.parms_status,
            "db_stats": db_stats,
            "sensors": enriched_sensors,
            "unregistered": unregistered,
        }
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor/lib/soilmonitor"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/lib/soilmonitor/mqtt_ingestor.py"
"""Async MQTT Ingestor subscribing to uniform tumi/+/moisture JSON payloads."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Optional

from lib.soilmonitor import config as _cfg

try:
    import aiomqtt
except ImportError:  # pragma: no cover
    aiomqtt = None  # type: ignore[assignment]


class MqttIngestorWorker:
    """Subscribes to <topic_prefix>/+/moisture and pushes parsed readings to Coordinator."""

    provider = "MQTT_INGESTOR"

    def __init__(self, coordinator):
        self.coordinator = coordinator

    @staticmethod
    def parse_moisture_payload(topic: str, raw_text: str) -> Optional[dict]:
        """Validate & normalize uniform tumi/<device_id>/moisture JSON payload."""
        try:
            data = json.loads(raw_text)
        except Exception:
            return None
        if not isinstance(data, dict):
            return None

        parts = [p for p in str(topic or "").split("/") if p]
        topic_dev = parts[1] if len(parts) >= 3 else ""
        device_id = str(data.get("device_id") or topic_dev).strip()
        if not device_id:
            return None

        raw_v = data.get("voltage")
        try:
            voltage = round(float(raw_v), 4) if raw_v is not None else None
        except (TypeError, ValueError):
            voltage = None

        raw_rssi = data.get("rssi_dbm")
        try:
            rssi_dbm = int(round(float(raw_rssi))) if raw_rssi is not None else None
        except (TypeError, ValueError):
            rssi_dbm = None

        raw_ts = data.get("ts")
        try:
            ts = int(float(raw_ts)) if raw_ts is not None and int(float(raw_ts)) > 1_600_000_000 else int(time.time())
        except (TypeError, ValueError):
            ts = int(time.time())

        return {
            "device_id": device_id,
            "chip": str(data.get("chip") or "XIAO ESP32-S3").strip(),
            "voltage": voltage,
            "level": str(data.get("level") or "unknown").strip().lower(),
            "source": str(data.get("source") or "mqtt").strip(),
            "rssi_dbm": rssi_dbm,
            "ts": ts,
            "topic": topic,
            "raw_payload": raw_text,
        }

    async def run(self) -> None:
        if not _cfg.MQTT_ENABLED:
            self.coordinator.set_connected(self.provider, False, "Disabled in parms.ini")
            await asyncio.Event().wait()
            return

        if aiomqtt is None:
            self.coordinator.set_connected(self.provider, False, "aiomqtt package missing")
            await asyncio.Event().wait()
            return

        topic_filter = f"{_cfg.MQTT_TOPIC_PREFIX}/+/moisture"
        backoff = 2.0
        while True:
            try:
                client_kwargs = {
                    "hostname": _cfg.MQTT_HOST,
                    "port": int(_cfg.MQTT_PORT),
                    "identifier": _cfg.MQTT_CLIENT_ID,
                }
                if _cfg.MQTT_USER:
                    client_kwargs["username"] = _cfg.MQTT_USER
                if _cfg.MQTT_PASSWORD:
                    client_kwargs["password"] = _cfg.MQTT_PASSWORD

                async with aiomqtt.Client(**client_kwargs) as client:
                    await client.subscribe(topic_filter, qos=0)
                    self.coordinator.set_connected(self.provider, True)
                    backoff = 2.0
                    logging.info("MQTT_SUBSCRIBED host=%s port=%d topic=%s", _cfg.MQTT_HOST, _cfg.MQTT_PORT, topic_filter)

                    async for message in client.messages:
                        try:
                            payload_str = message.payload.decode("utf-8", errors="replace")
                            parsed = self.parse_moisture_payload(str(message.topic), payload_str)
                            if parsed is not None:
                                await self.coordinator.enqueue_mqtt_reading(parsed)
                        except Exception as exc:
                            logging.warning("MQTT_MESSAGE_PARSE_ERROR topic=%s detail=%s", message.topic, exc)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.coordinator.set_connected(self.provider, False, str(exc))
                logging.warning("MQTT_RECONNECTING host=%s backoff_s=%.1f detail=%s", _cfg.MQTT_HOST, backoff, exc)
                await asyncio.sleep(backoff)
                backoff = min(float(_cfg.MQTT_RECONNECT_MAX_SECONDS), backoff * 1.75)
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor/lib/soilmonitor"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/lib/soilmonitor/web_server.py"
"""aiohttp Web Server serving compiled React UI (dist/) and /api/* routes for HA Ingress."""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import random
import time
from pathlib import Path
from typing import Callable, Optional

from aiohttp import web

from lib.soilmonitor import config as _cfg
from lib.soilmonitor.parms_watcher import (
    ParmsValidationError,
    read_redacted_parms_ini,
    save_parms_ini_with_secret_preservation,
)


class SoilWebServer:
    """Async HTTP server compatible with Home Assistant Ingress & direct port access."""

    provider = "WEB_ADMIN_PANEL"

    def __init__(
        self,
        coordinator,
        *,
        host: str = "0.0.0.0",
        port: int = 7124,
        request_restart_fn: Optional[Callable[[str], bool]] = None,
    ):
        self.coordinator = coordinator
        self.host = host
        self.port = int(port)
        self.request_restart_fn = request_restart_fn
        self.ui_dist = _cfg.APP_ROOT / "ui" / "dist"

    def create_app(self) -> web.Application:
        app = web.Application(client_max_size=512 * 1024)
        app.router.add_get("/api/health", self.handle_health)
        app.router.add_get("/api/state", self.handle_state)
        app.router.add_get("/api/history", self.handle_history)
        app.router.add_get("/api/sensors", self.handle_list_sensors)
        app.router.add_post("/api/sensors", self.handle_upsert_sensor)
        app.router.add_put("/api/sensors/{device_id}", self.handle_upsert_sensor)
        app.router.add_delete("/api/sensors/{device_id}", self.handle_delete_sensor)
        app.router.add_get("/api/parms", self.handle_get_parms)
        app.router.add_post("/api/parms", self.handle_save_parms)
        app.router.add_get("/api/docs", self.handle_docs)
        app.router.add_post("/api/restart", self.handle_restart)
        app.router.add_post("/api/simulate", self.handle_simulate)
        app.router.add_get("/", self.handle_index)
        app.router.add_get("/{tail:.*}", self.handle_static_or_spa)
        return app

    async def handle_health(self, _request: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "version": _cfg.APP_VERSION, "run_id": self.coordinator.run_id})

    async def handle_state(self, _request: web.Request) -> web.Response:
        state = await self.coordinator.build_dashboard_state()
        return web.json_response(state)

    async def handle_history(self, request: web.Request) -> web.Response:
        try:
            hours = float(request.query.get("hours", "24"))
        except ValueError:
            hours = 24.0
        raw_ids = request.query.get("device_ids", "")
        ids = [d.strip() for d in raw_ids.split(",") if d.strip()] if raw_ids else None
        hist = await asyncio.to_thread(self.coordinator.storage.query_history, device_ids=ids, hours=hours)
        return web.json_response({"hours": hours, "series": hist})

    async def handle_list_sensors(self, _request: web.Request) -> web.Response:
        rows = await asyncio.to_thread(self.coordinator.storage.list_sensors, True)
        return web.json_response({"sensors": rows})

    async def handle_upsert_sensor(self, request: web.Request) -> web.Response:
        try:
            payload = await request.json()
        except Exception:
            return web.json_response({"status": "error", "message": "Invalid JSON body."}, status=400)
        if not isinstance(payload, dict):
            return web.json_response({"status": "error", "message": "Expected JSON object."}, status=400)
        route_id = request.match_info.get("device_id")
        if route_id:
            payload["device_id"] = route_id
        try:
            saved = await asyncio.to_thread(self.coordinator.storage.upsert_sensor, payload)
            return web.json_response({"status": "ok", "sensor": saved})
        except ValueError as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        except Exception as exc:
            logging.error("UPSERT_SENSOR_ERROR detail=%s", exc)
            return web.json_response({"status": "error", "message": "Failed to save sensor."}, status=500)

    async def handle_delete_sensor(self, request: web.Request) -> web.Response:
        device_id = request.match_info.get("device_id", "")
        purge = request.query.get("purge_history", "false").lower() == "true"
        deleted = await asyncio.to_thread(self.coordinator.storage.delete_sensor, device_id, purge)
        if not deleted:
            return web.json_response({"status": "error", "message": "Sensor not found."}, status=404)
        return web.json_response({"status": "ok", "deleted": device_id})

    async def handle_get_parms(self, _request: web.Request) -> web.Response:
        data = await asyncio.to_thread(read_redacted_parms_ini)
        return web.json_response(data)

    async def handle_save_parms(self, request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            text = str(payload.get("content") or "")
        except Exception:
            return web.json_response({"status": "error", "message": "Invalid JSON body."}, status=400)
        try:
            res = await asyncio.to_thread(save_parms_ini_with_secret_preservation, text)
            return web.json_response(res)
        except ParmsValidationError as exc:
            return web.json_response({"status": "error", "message": str(exc), "errors": exc.errors}, status=400)
        except Exception as exc:
            logging.error("SAVE_PARMS_ERROR detail=%s", exc)
            return web.json_response({"status": "error", "message": str(exc)}, status=500)

    async def handle_docs(self, _request: web.Request) -> web.Response:
        docs: list[dict[str, str]] = []
        for candidate in ("DOCS.md", "README.md"):
            fp = _cfg.APP_ROOT / candidate
            if fp.is_file():
                docs.append({"id": candidate, "title": candidate, "content": fp.read_text(encoding="utf-8", errors="replace")})
        return web.json_response({"docs": docs})

    async def handle_restart(self, _request: web.Request) -> web.Response:
        if callable(self.request_restart_fn):
            ok = bool(self.request_restart_fn("dashboard_request"))
            return web.json_response({"status": "ok" if ok else "pending", "restarting": ok})
        return web.json_response({"status": "error", "message": "Restart hook unavailable."}, status=500)

    async def handle_simulate(self, request: web.Request) -> web.Response:
        """Optional test helper to inject a sample uniform tumi/<id>/moisture reading."""
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        dev_id = str((payload or {}).get("device_id") or "moisture1").strip()
        voltage = float((payload or {}).get("voltage") or round(random.uniform(1.15, 2.25), 3))
        msg = {
            "device_id": dev_id,
            "chip": str((payload or {}).get("chip") or "XIAO ESP32-S3"),
            "voltage": voltage,
            "level": "moist",
            "source": f"{dev_id.replace('-', '_')}_soil_moisture_raw",
            "rssi_dbm": int((payload or {}).get("rssi_dbm") or random.randint(-76, -48)),
            "ts": int(time.time()),
            "topic": f"{_cfg.MQTT_TOPIC_PREFIX}/{dev_id}/moisture",
            "raw_payload": json.dumps({"device_id": dev_id, "voltage": voltage}),
        }
        await self.coordinator.enqueue_mqtt_reading(msg)
        return web.json_response({"status": "ok", "queued": msg})

    async def handle_index(self, _request: web.Request) -> web.Response:
        index_path = self.ui_dist / "index.html"
        if index_path.is_file():
            return web.FileResponse(index_path)
        return web.Response(
            text="Yard Soil Monitor backend running. Build ui/dist to serve frontend.",
            content_type="text/plain",
        )

    async def handle_static_or_spa(self, request: web.Request) -> web.Response:
        rel = request.match_info.get("tail", "").lstrip("/")
        if rel.startswith("api/"):
            return web.json_response({"status": "error", "message": "Unknown API endpoint."}, status=404)
        candidate = (self.ui_dist / rel).resolve()
        try:
            dist_resolved = self.ui_dist.resolve()
            if str(candidate).startswith(str(dist_resolved)) and candidate.is_file():
                ctype, _ = mimetypes.guess_type(str(candidate))
                return web.FileResponse(candidate, headers={"Content-Type": ctype or "application/octet-stream"})
        except Exception:
            pass
        return await self.handle_index(request)

    async def run(self) -> None:
        app = self.create_app()
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        site = web.TCPSite(runner, self.host, self.port)
        await site.start()
        self.coordinator.set_connected(self.provider, True)
        logging.info("WEB_ADMIN_LISTENING url=http://%s:%d dist=%s", self.host, self.port, self.ui_dist)
        try:
            await asyncio.Event().wait()
        finally:
            await runner.cleanup()
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor/ui"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/ui/package.json"
{
  "name": "yard-soil-monitor-ui",
  "private": true,
  "version": "0.1.17",
  "type": "module",
  "scripts": {
    "dev": "vite --port=5173 --host=0.0.0.0",
    "build": "vite build",
    "lint": "tsc --noEmit"
  },
  "dependencies": {
    "lucide-react": "^0.546.0",
    "react": "^19.0.1",
    "react-dom": "^19.0.1"
  },
  "devDependencies": {
    "@tailwindcss/vite": "^4.1.0",
    "@vitejs/plugin-react": "^4.4.0",
    "@types/react": "^19.1.0",
    "@types/react-dom": "^19.1.0",
    "tailwindcss": "^4.1.0",
    "typescript": "^5.8.0",
    "vite": "^6.2.0"
  }
}
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor/ui"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/ui/vite.config.ts"
import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

export default defineConfig({
  base: './',
  plugins: [react(), tailwindcss()],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:7124',
    },
  },
});
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor/ui"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/ui/index.html"
<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>Yard Soil Monitor — Home Assistant</title>
    <link rel="preconnect" href="https://fonts.googleapis.com" />
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
    <link
      href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600;700&display=swap"
      rel="stylesheet"
    />
  </head>
  <body class="bg-slate-50 text-slate-900 antialiased">
    <div id="root"></div>
    <script type="module" src="./src/main.tsx"></script>
  </body>
</html>
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor/ui"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/ui/tsconfig.json"
{
  "compilerOptions": {
    "target": "ES2022",
    "lib": ["ES2022", "DOM", "DOM.Iterable"],
    "module": "ESNext",
    "moduleResolution": "Bundler",
    "jsx": "react-jsx",
    "strict": true,
    "skipLibCheck": true,
    "noEmit": true
  },
  "include": ["src"]
}
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor/ui/src"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/ui/src/index.css"
@import "tailwindcss";

@layer base {
  :root {
    --font-sans: "IBM Plex Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    --font-mono: "IBM Plex Mono", ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  }

  body {
    font-family: var(--font-sans);
    background-color: #f8fafc;
    color: #0f172a;
  }

  code,
  pre,
  .font-mono {
    font-family: var(--font-mono);
  }
}

.tabular-nums {
  font-variant-numeric: tabular-nums;
}
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor/ui/src"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/ui/src/main.tsx"
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import { App } from './App';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>
);
EOF_SOIL_MONITOR_FILE

mkdir -p "soil_monitor/ui/src"
cat <<'EOF_SOIL_MONITOR_FILE' > "soil_monitor/ui/src/App.tsx"
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  BookOpen,
  FileCode2,
  Plus,
  RefreshCw,
  RotateCcw,
  Trash2,
  X,
} from 'lucide-react';

export interface SensorAnalytics {
  sample_count?: number;
  drying_rate_pct_per_hr?: number | null;
  min_moisture_pct?: number | null;
  max_moisture_pct?: number | null;
  avg_moisture_pct?: number | null;
  avg_rssi_dbm?: number | null;
  last_irrigation_ts?: number | null;
  irrigation_events?: number;
}

export interface SensorRow {
  device_id: string;
  friendly_name: string;
  zone: string;
  chip: string;
  dry_v: number;
  wet_v: number;
  dry_alert_pct: number;
  sleep_minutes: number;
  active: boolean;
  notes: string;
  last_ts: number | null;
  last_voltage: number | null;
  last_moisture_pct: number | null;
  last_level: string | null;
  last_rssi_dbm: number | null;
  is_stale: boolean;
  age_seconds: number | null;
  analytics?: SensorAnalytics;
}

export interface UnregisteredNode {
  device_id: string;
  chip: string | null;
  last_voltage: number | null;
  last_level: string | null;
  last_rssi_dbm: number | null;
  topic: string | null;
  last_seen_ts: number;
  message_count: number;
}

export interface HistoryPoint {
  ts: number;
  voltage: number | null;
  moisture_pct: number | null;
  level: string;
  rssi_dbm: number | null;
}

export interface WorkerHealth {
  connected: boolean;
  error?: string | null;
}

export interface DashboardState {
  app_version: string;
  run_id: string;
  site_name: string;
  timezone: string;
  topic_prefix: string;
  mqtt_host: string;
  mqtt_port: number;
  poll_seconds: number;
  server_ts: number;
  messages_ingested: number;
  last_mqtt_ingest_ts: number | null;
  last_analytics_duration_ms: number | null;
  workers: Record<string, WorkerHealth>;
  parms_status: {
    path?: string;
    restart_required?: boolean;
    restarting?: boolean;
  };
  db_stats: {
    sensors_count: number;
    readings_count: number;
    unregistered_count: number;
    db_size_kb: number;
  };
  sensors: SensorRow[];
  unregistered: UnregisteredNode[];
}

const CHART_PALETTE = [
  '#0891b2',
  '#16a34a',
  '#d97706',
  '#4f46e5',
  '#dc2626',
  '#0d9488',
  '#9333ea',
  '#ca8a04',
];

function formatRelativeAge(seconds: number | null): string {
  if (seconds === null || seconds < 0) return 'Never';
  if (seconds < 60) return `${Math.round(seconds)}s ago`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m ago`;
  if (seconds < 86400) return `${(seconds / 3600).toFixed(1)}h ago`;
  return `${(seconds / 86400).toFixed(1)}d ago`;
}

function formatClock(ts: number): string {
  return new Date(ts * 1000).toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function levelTextClass(level: string | null, stale: boolean): string {
  if (stale) return 'text-amber-700 font-semibold';
  if (level === 'fault' || level === 'dry') return 'text-rose-700 font-semibold';
  if (level === 'wet') return 'text-cyan-700 font-semibold';
  if (level === 'moist') return 'text-emerald-700 font-semibold';
  return 'text-slate-600';
}

export function App() {
  const [state, setState] = useState<DashboardState | null>(null);
  const [history, setHistory] = useState<Record<string, HistoryPoint[]>>({});
  const [hours, setHours] = useState<number>(24);
  const [metric, setMetric] = useState<'moisture_pct' | 'voltage'>('moisture_pct');
  const [zoneFilter, setZoneFilter] = useState<string>('ALL');
  const [searchText, setSearchText] = useState<string>('');
  const [hiddenNodes, setHiddenNodes] = useState<Record<string, boolean>>({});
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [toast, setToast] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);

  // Modals
  const [sensorModalOpen, setSensorModalOpen] = useState(false);
  const [editingSensor, setEditingSensor] = useState<Partial<SensorRow>>({});
  const [parmsModalOpen, setParmsModalOpen] = useState(false);
  const [parmsContent, setParmsContent] = useState('');
  const [parmsRedactedCount, setParmsRedactedCount] = useState(0);
  const [parmsError, setParmsError] = useState<string | null>(null);
  const [docsModalOpen, setDocsModalOpen] = useState(false);
  const [docsContent, setDocsContent] = useState('');

  const notify = useCallback((kind: 'ok' | 'err', text: string) => {
    setToast({ kind, text });
    window.setTimeout(() => setToast(null), 4000);
  }, []);

  const fetchAll = useCallback(async () => {
    try {
      const [stRes, hRes] = await Promise.all([
        fetch('api/state'),
        fetch(`api/history?hours=${hours}`),
      ]);
      if (!stRes.ok) throw new Error(`HTTP ${stRes.status}`);
      const stJson: DashboardState = await stRes.json();
      setState(stJson);
      if (hRes.ok) {
        const hJson = await hRes.json();
        setHistory(hJson.series || {});
      }
    } catch (err) {
      notify('err', `Backend sync failed: ${err instanceof Error ? err.message : 'Unknown error'}`);
    } finally {
      setLoading(false);
    }
  }, [hours, notify]);

  useEffect(() => {
    fetchAll();
    const timer = window.setInterval(fetchAll, Math.max(3, state?.poll_seconds || 5) * 1000);
    return () => window.clearInterval(timer);
  }, [fetchAll, state?.poll_seconds]);

  const zones = useMemo(() => {
    const s = state?.sensors || [];
    return ['ALL', ...Array.from(new Set(s.map((x) => x.zone || 'Garden')))];
  }, [state?.sensors]);

  const filteredSensors = useMemo(() => {
    const list = state?.sensors || [];
    const q = searchText.trim().toLowerCase();
    return list.filter((s) => {
      if (zoneFilter !== 'ALL' && s.zone !== zoneFilter) return false;
      if (q && !`${s.device_id} ${s.friendly_name} ${s.zone} ${s.chip}`.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [state?.sensors, zoneFilter, searchText]);

  const kpis = useMemo(() => {
    const sensors = state?.sensors || [];
    const active = sensors.filter((s) => s.active);
    const dryOrFault = active.filter((s) => s.last_level === 'dry' || s.last_level === 'fault').length;
    const stale = active.filter((s) => s.is_stale).length;
    const unreg = state?.unregistered?.length || 0;
    return {
      activeCount: active.length,
      totalCount: sensors.length,
      dryOrFault,
      stale,
      unreg,
    };
  }, [state]);

  const openAddSensor = (preset?: Partial<SensorRow>) => {
    setEditingSensor({
      device_id: preset?.device_id || '',
      friendly_name: preset?.friendly_name || preset?.device_id || '',
      zone: preset?.zone || 'Garden',
      chip: preset?.chip || 'XIAO ESP32-S3',
      dry_v: preset?.dry_v ?? 2.45,
      wet_v: preset?.wet_v ?? 1.05,
      dry_alert_pct: preset?.dry_alert_pct ?? 28,
      sleep_minutes: preset?.sleep_minutes ?? 30,
      active: preset?.active ?? true,
      notes: preset?.notes || '',
    });
    setSensorModalOpen(true);
  };

  const handleSaveSensor = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const res = await fetch('api/sensors', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(editingSensor),
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.message || 'Save failed');
      setSensorModalOpen(false);
      notify('ok', `Saved node ${editingSensor.device_id}`);
      fetchAll();
    } catch (err) {
      notify('err', err instanceof Error ? err.message : 'Save error');
    }
  };

  const handleDeleteSensor = async (deviceId: string) => {
    try {
      const res = await fetch(`api/sensors/${encodeURIComponent(deviceId)}`, { method: 'DELETE' });
      if (!res.ok) throw new Error('Delete failed');
      notify('ok', `Removed sensor ${deviceId}`);
      fetchAll();
    } catch (err) {
      notify('err', err instanceof Error ? err.message : 'Delete error');
    }
  };

  const handleOpenParms = async () => {
    try {
      const res = await fetch('api/parms');
      const json = await res.json();
      setParmsContent(json.content || '');
      setParmsRedactedCount(json.redacted_count || 0);
      setParmsError(null);
      setParmsModalOpen(true);
    } catch {
      notify('err', 'Could not load parms.ini');
    }
  };

  const handleSaveParms = async () => {
    setParmsError(null);
    try {
      const res = await fetch('api/parms', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content: parmsContent }),
      });
      const json = await res.json();
      if (!res.ok) {
        setParmsError(json.message || 'Validation failed');
        return;
      }
      notify('ok', json.restart_required ? 'Saved parms.ini (Restart required to apply)' : 'Saved parms.ini');
      setParmsModalOpen(false);
      fetchAll();
    } catch (err) {
      setParmsError(err instanceof Error ? err.message : 'Save failed');
    }
  };

  const handleRestartEngine = async () => {
    try {
      await fetch('api/restart', { method: 'POST' });
      notify('ok', 'Graceful engine restart initiated (exit 75)');
    } catch {
      notify('err', 'Restart request failed');
    }
  };

  const handleOpenDocs = async () => {
    try {
      const res = await fetch('api/docs');
      const json = await res.json();
      const combined = (json.docs || []).map((d: { content: string }) => d.content).join('\n\n---\n\n');
      setDocsContent(combined || 'No documentation files found.');
      setDocsModalOpen(true);
    } catch {
      notify('err', 'Could not fetch docs');
    }
  };

  const handleSimulateTick = async () => {
    const firstId = state?.sensors?.[0]?.device_id || 'moisture1';
    try {
      await fetch('api/simulate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ device_id: firstId }),
      });
      notify('ok', `Simulated reading pushed for ${firstId}`);
      fetchAll();
    } catch {
      notify('err', 'Simulation failed');
    }
  };

  // Build aligned SVG chart geometry
  const chartModel = useMemo(() => {
    const visibleSensors = (state?.sensors || []).filter((s) => !hiddenNodes[s.device_id]);
    const seriesList = visibleSensors
      .map((s, idx) => ({
        sensor: s,
        color: CHART_PALETTE[idx % CHART_PALETTE.length],
        points: (history[s.device_id] || []).filter((p) =>
          metric === 'moisture_pct' ? p.moisture_pct !== null : p.voltage !== null
        ),
      }))
      .filter((entry) => entry.points.length > 0);

    const allTs = seriesList.flatMap((e) => e.points.map((p) => p.ts));
    const minTs = allTs.length ? Math.min(...allTs) : Math.floor(Date.now() / 1000) - hours * 3600;
    const maxTs = allTs.length ? Math.max(...allTs) : Math.floor(Date.now() / 1000);
    const tsSpan = Math.max(60, maxTs - minTs);

    const yMin = metric === 'moisture_pct' ? 0 : 0.6;
    const yMax = metric === 'moisture_pct' ? 100 : 2.8;
    const width = 920;
    const height = 280;
    const padL = 46;
    const padR = 16;
    const padT = 18;
    const padB = 34;
    const plotW = width - padL - padR;
    const plotH = height - padT - padB;

    const toX = (ts: number) => padL + ((ts - minTs) / tsSpan) * plotW;
    const toY = (val: number) => {
      const clamped = Math.max(yMin, Math.min(yMax, val));
      return padT + plotH - ((clamped - yMin) / (yMax - yMin)) * plotH;
    };

    const uniqueSortedTs = Array.from(new Set(allTs)).sort((a, b) => a - b);

    return {
      width,
      height,
      padL,
      padR,
      padT,
      padB,
      plotW,
      plotH,
      minTs,
      maxTs,
      yMin,
      yMax,
      seriesList,
      uniqueSortedTs,
      toX,
      toY,
    };
  }, [state?.sensors, hiddenNodes, history, metric, hours]);

  const hoverTs =
    hoverIdx !== null && chartModel.uniqueSortedTs[hoverIdx] !== undefined
      ? chartModel.uniqueSortedTs[hoverIdx]
      : null;

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 flex flex-col">
      {/* Three-Zone Top Bar */}
      <header className="bg-white border-b border-slate-200 sticky top-0 z-30">
        <div className="max-w-[1380px] mx-auto px-6 py-3.5 flex items-center justify-between gap-8">
          <span className="text-base font-bold tracking-tight text-slate-900 whitespace-nowrap shrink-0">
            {state?.site_name || 'Yard Soil Monitor'}
          </span>

          <nav className="hidden md:flex items-center gap-6 text-sm font-medium text-slate-600">
            <button
              type="button"
              onClick={handleOpenParms}
              className="py-1 border-b-2 border-transparent hover:text-slate-900 hover:border-slate-300 transition-colors whitespace-nowrap shrink-0 cursor-pointer"
            >
              parms.ini
            </button>
            <button
              type="button"
              onClick={handleOpenDocs}
              className="py-1 border-b-2 border-transparent hover:text-slate-900 hover:border-slate-300 transition-colors whitespace-nowrap shrink-0 cursor-pointer"
            >
              Docs
            </button>
            <button
              type="button"
              onClick={fetchAll}
              className="py-1 border-b-2 border-transparent hover:text-slate-900 hover:border-slate-300 transition-colors whitespace-nowrap shrink-0 cursor-pointer"
            >
              Refresh
            </button>
          </nav>

          <div className="flex items-center shrink-0">
            <button
              type="button"
              onClick={() => openAddSensor()}
              className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-slate-900 rounded-md hover:bg-slate-800 transition-colors whitespace-nowrap shrink-0 cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" />
              Add Sensor
            </button>
          </div>
        </div>
      </header>

      <main className="flex-1 max-w-[1380px] w-full mx-auto px-6 py-6 space-y-6">
        {toast && (
          <div
            className={`px-4 py-2.5 rounded-md border text-xs font-medium ${
              toast.kind === 'ok'
                ? 'bg-emerald-50 border-emerald-200 text-emerald-900'
                : 'bg-rose-50 border-rose-200 text-rose-900'
            }`}
          >
            {toast.text}
          </div>
        )}

        {/* Workspace Toolbar & Runtime Metadata */}
        <section className="flex flex-wrap items-center justify-between gap-4 pb-4 border-b border-slate-200">
          <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
            <span>MQTT: <strong className="font-mono text-slate-900">{state?.topic_prefix || 'tumi'}/+/moisture</strong></span>
            <span aria-hidden="true">·</span>
            <span>Broker: <strong className="font-mono text-slate-900">{state ? `${state.mqtt_host}:${state.mqtt_port}` : '--'}</strong></span>
            <span aria-hidden="true">·</span>
            <span>TZ: <strong className="font-mono text-slate-900">{state?.timezone || '--'}</strong></span>
            <span aria-hidden="true">·</span>
            <span>
              Parms:{' '}
              <strong className={`font-mono ${state?.parms_status?.restart_required ? 'text-amber-700' : 'text-emerald-700'}`}>
                {state?.parms_status?.restart_required ? 'Restart Required' : 'In Sync'}
              </strong>
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {state?.parms_status?.restart_required && (
              <button
                type="button"
                onClick={handleRestartEngine}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-amber-900 bg-amber-100 border border-amber-300 rounded-md hover:bg-amber-200 cursor-pointer whitespace-nowrap"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                Apply Restart
              </button>
            )}
            <button
              type="button"
              onClick={handleSimulateTick}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-slate-700 bg-white border border-slate-300 rounded-md hover:bg-slate-50 cursor-pointer whitespace-nowrap"
            >
              <Activity className="w-3.5 h-3.5" />
              Test Reading
            </button>
          </div>
        </section>

        {/* Full-Width 4-Column KPI Strip */}
        <section className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="bg-white border border-slate-200 rounded-lg p-4">
            <div className="text-xs text-slate-500">Active Yard Nodes</div>
            <div className="mt-1 text-2xl font-semibold text-slate-900 font-mono tabular-nums">
              {kpis.activeCount} / {kpis.totalCount}
            </div>
            <div className="mt-1 text-xs text-slate-500 tabular-nums">
              {state?.db_stats?.readings_count ?? 0} stored readings · {state?.db_stats?.db_size_kb ?? 0} KB
            </div>
          </div>

          <div className="bg-white border border-slate-200 rounded-lg p-4">
            <div className="text-xs text-slate-500">Dry / Fault Alerts</div>
            <div className={`mt-1 text-2xl font-semibold font-mono tabular-nums ${kpis.dryOrFault > 0 ? 'text-rose-700' : 'text-emerald-700'}`}>
              {kpis.dryOrFault}
            </div>
            <div className="mt-1 text-xs text-slate-500">Threshold &lt; node dry_alert_pct or &lt; 0.40V</div>
          </div>

          <div className="bg-white border border-slate-200 rounded-lg p-4">
            <div className="text-xs text-slate-500">Stale Watchdog</div>
            <div className={`mt-1 text-2xl font-semibold font-mono tabular-nums ${kpis.stale > 0 ? 'text-amber-700' : 'text-slate-900'}`}>
              {kpis.stale}
            </div>
            <div className="mt-1 text-xs text-slate-500">Missed wake window ({kpis.unreg} unregistered)</div>
          </div>

          <div className="bg-white border border-slate-200 rounded-lg p-4">
            <div className="text-xs text-slate-500">Async Worker Health</div>
            <div className="mt-1 text-2xl font-semibold text-slate-900 font-mono tabular-nums">
              {Object.values(state?.workers || {}).filter((w) => w.connected).length} / {Object.keys(state?.workers || {}).length || 6}
            </div>
            <div className="mt-1 text-xs text-slate-500 font-mono tabular-nums">
              Pool: {state?.last_analytics_duration_ms !== null && state?.last_analytics_duration_ms !== undefined ? `${state.last_analytics_duration_ms}ms` : '--'}
            </div>
          </div>
        </section>

        {/* Unregistered MQTT Auto-Discovery Banner */}
        {(state?.unregistered?.length || 0) > 0 && (
          <section className="bg-cyan-50/70 border border-cyan-200 rounded-lg p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">
                  Unregistered MQTT Nodes Detected ({state?.unregistered.length})
                </h2>
                <p className="text-xs text-slate-600">
                  Nodes publishing valid payloads to <span className="font-mono">{state?.topic_prefix}/+/moisture</span> can be added with 1 click.
                </p>
              </div>
            </div>
            <div className="divide-y divide-cyan-200/70 bg-white border border-cyan-200 rounded-md">
              {state?.unregistered.map((u) => (
                <div key={u.device_id} className="px-4 py-2.5 flex flex-wrap items-center justify-between gap-4 text-xs">
                  <div className="flex flex-wrap items-center gap-2">
                    <strong className="font-mono text-slate-900">{u.device_id}</strong>
                    <span aria-hidden="true">·</span>
                    <span className="text-slate-600">{u.chip || 'ESP32'}</span>
                    <span aria-hidden="true">·</span>
                    <span className="font-mono tabular-nums">{u.last_voltage !== null ? `${u.last_voltage.toFixed(3)} V` : '--'}</span>
                    <span aria-hidden="true">·</span>
                    <span className="font-mono tabular-nums">{u.last_rssi_dbm !== null ? `${u.last_rssi_dbm} dBm` : '--'}</span>
                    <span aria-hidden="true">·</span>
                    <span className="text-slate-500">{u.message_count} msgs</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => openAddSensor({ device_id: u.device_id, friendly_name: u.device_id, chip: u.chip || 'XIAO ESP32-S3' })}
                    className="px-3 py-1.5 text-xs font-medium text-white bg-cyan-700 rounded hover:bg-cyan-800 cursor-pointer whitespace-nowrap"
                  >
                    Register Sensor
                  </button>
                </div>
              ))}
            </div>
          </section>
        )}

        {/* Historical Multi-Sensor Interactive Chart */}
        <section className="bg-white border border-slate-200 rounded-lg p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                Multi-Sensor Historical Timeline
              </h2>
              <p className="text-xs text-slate-500">
                Hover chart points to inspect timestamped calibration values across active nodes.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <div className="flex items-center gap-1 p-1 bg-slate-100 rounded-md">
                {[6, 24, 168, 720].map((h) => (
                  <button
                    key={h}
                    type="button"
                    onClick={() => setHours(h)}
                    className={`px-2.5 py-1 text-xs rounded transition-colors cursor-pointer whitespace-nowrap ${
                      hours === h ? 'bg-white text-slate-900 font-medium shadow-xs' : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    {h < 48 ? `${h}h` : `${Math.round(h / 24)}d`}
                  </button>
                ))}
              </div>

              <div className="flex items-center gap-1 p-1 bg-slate-100 rounded-md">
                <button
                  type="button"
                  onClick={() => setMetric('moisture_pct')}
                  className={`px-2.5 py-1 text-xs rounded transition-colors cursor-pointer whitespace-nowrap ${
                    metric === 'moisture_pct' ? 'bg-white text-slate-900 font-medium shadow-xs' : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  Moisture %
                </button>
                <button
                  type="button"
                  onClick={() => setMetric('voltage')}
                  className={`px-2.5 py-1 text-xs rounded transition-colors cursor-pointer whitespace-nowrap ${
                    metric === 'voltage' ? 'bg-white text-slate-900 font-medium shadow-xs' : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  Voltage (V)
                </button>
              </div>
            </div>
          </div>

          {chartModel.seriesList.length === 0 ? (
            <div className="h-[240px] flex flex-col items-center justify-center border border-dashed border-slate-200 rounded-md text-center px-6">
              <p className="text-sm font-medium text-slate-700">No time-series readings in this window</p>
              <p className="text-xs text-slate-500 mt-1">
                Register an ESP32 node publishing to {state?.topic_prefix || 'tumi'}/+/moisture or click Test Reading above.
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              <div className="overflow-x-auto">
                <svg
                  viewBox={`0 0 ${chartModel.width} ${chartModel.height}`}
                  className="w-full h-[280px] select-none"
                  onMouseLeave={() => setHoverIdx(null)}
                  onMouseMove={(e) => {
                    if (!chartModel.uniqueSortedTs.length) return;
                    const rect = e.currentTarget.getBoundingClientRect();
                    const relX = ((e.clientX - rect.left) / rect.width) * chartModel.width;
                    const targetTs =
                      chartModel.minTs +
                      ((relX - chartModel.padL) / chartModel.plotW) *
                        Math.max(60, chartModel.maxTs - chartModel.minTs);
                    let bestIdx = 0;
                    let bestDiff = Infinity;
                    chartModel.uniqueSortedTs.forEach((t, i) => {
                      const d = Math.abs(t - targetTs);
                      if (d < bestDiff) {
                        bestDiff = d;
                        bestIdx = i;
                      }
                    });
                    setHoverIdx(bestIdx);
                  }}
                >
                  {/* Moisture threshold bands */}
                  {metric === 'moisture_pct' && (
                    <>
                      <rect
                        x={chartModel.padL}
                        y={chartModel.toY(28)}
                        width={chartModel.plotW}
                        height={chartModel.toY(0) - chartModel.toY(28)}
                        fill="#fef2f2"
                      />
                      <rect
                        x={chartModel.padL}
                        y={chartModel.toY(100)}
                        width={chartModel.plotW}
                        height={chartModel.toY(65) - chartModel.toY(100)}
                        fill="#ecfeff"
                      />
                    </>
                  )}

                  {/* Horizontal gridlines */}
                  {[0, 0.25, 0.5, 0.75, 1].map((frac) => {
                    const val = chartModel.yMin + frac * (chartModel.yMax - chartModel.yMin);
                    const y = chartModel.toY(val);
                    return (
                      <g key={frac}>
                        <line
                          x1={chartModel.padL}
                          x2={chartModel.width - chartModel.padR}
                          y1={y}
                          y2={y}
                          stroke="#e2e8f0"
                          strokeDasharray="3 3"
                        />
                        <text
                          x={chartModel.padL - 8}
                          y={y + 4}
                          textAnchor="end"
                          className="fill-slate-500 text-[10px] font-mono"
                        >
                          {metric === 'moisture_pct' ? `${Math.round(val)}%` : `${val.toFixed(1)}V`}
                        </text>
                      </g>
                    );
                  })}

                  {/* Lines */}
                  {chartModel.seriesList.map(({ sensor, color, points }) => {
                    const pathData = points
                      .map((p, idx) => {
                        const val = metric === 'moisture_pct' ? p.moisture_pct! : p.voltage!;
                        return `${idx === 0 ? 'M' : 'L'} ${chartModel.toX(p.ts).toFixed(1)} ${chartModel.toY(val).toFixed(1)}`;
                      })
                      .join(' ');
                    return (
                      <g key={sensor.device_id}>
                        <path
                          d={pathData}
                          fill="none"
                          stroke={color}
                          strokeWidth="2"
                          strokeLinejoin="round"
                        />
                      </g>
                    );
                  })}

                  {/* Hover crosshair */}
                  {hoverTs !== null && (
                    <line
                      x1={chartModel.toX(hoverTs)}
                      x2={chartModel.toX(hoverTs)}
                      y1={chartModel.padT}
                      y2={chartModel.height - chartModel.padB}
                      stroke="#64748b"
                      strokeDasharray="4 4"
                    />
                  )}

                  {/* X-axis start/end timestamps */}
                  <text x={chartModel.padL} y={chartModel.height - 8} className="fill-slate-500 text-[10px] font-mono">
                    {formatClock(chartModel.minTs)}
                  </text>
                  <text
                    x={chartModel.width - chartModel.padR}
                    y={chartModel.height - 8}
                    textAnchor="end"
                    className="fill-slate-500 text-[10px] font-mono"
                  >
                    {formatClock(chartModel.maxTs)}
                  </text>
                </svg>
              </div>

              {/* Interactive Series Legend & Hover Inspect */}
              <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-100 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  {(state?.sensors || []).map((s, idx) => {
                    const hidden = !!hiddenNodes[s.device_id];
                    const color = CHART_PALETTE[idx % CHART_PALETTE.length];
                    return (
                      <button
                        key={s.device_id}
                        type="button"
                        onClick={() => setHiddenNodes((prev) => ({ ...prev, [s.device_id]: !prev[s.device_id] }))}
                        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded border text-xs cursor-pointer transition-opacity ${
                          hidden ? 'opacity-45 bg-slate-50 border-slate-200' : 'bg-white border-slate-300'
                        }`}
                      >
                        <span className="w-2.5 h-2.5 rounded-xs shrink-0" style={{ backgroundColor: color }} />
                        <span className="font-medium text-slate-800">{s.friendly_name}</span>
                      </button>
                    );
                  })}
                </div>
                {hoverTs !== null && (
                  <span className="font-mono text-slate-600 tabular-nums">
                    Cursor: {formatClock(hoverTs)}
                  </span>
                )}
              </div>
            </div>
          )}
        </section>

        {/* Yard Sensor Fleet Table + CRUD */}
        <section className="bg-white border border-slate-200 rounded-lg overflow-hidden">
          <div className="px-5 py-4 border-b border-slate-200 flex flex-wrap items-center justify-between gap-4">
            <div>
              <h2 className="text-base font-semibold text-slate-900">Yard Sensor Fleet</h2>
              <p className="text-xs text-slate-500">
                Calibrate dry/wet thresholds, sleep cadence, and inspect ProcessPool drying slopes without reflashing nodes.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div className="flex items-center gap-1 p-1 bg-slate-100 rounded-md">
                {zones.map((z) => (
                  <button
                    key={z}
                    type="button"
                    onClick={() => setZoneFilter(z)}
                    className={`px-2.5 py-1 text-xs rounded transition-colors cursor-pointer whitespace-nowrap ${
                      zoneFilter === z ? 'bg-white text-slate-900 font-medium shadow-xs' : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    {z}
                  </button>
                ))}
              </div>
              <input
                type="search"
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
                placeholder="Filter nodes..."
                className="rounded-md border border-slate-300 px-3 py-1.5 text-xs text-slate-900 focus:outline-none focus:ring-2 focus:ring-cyan-600"
              />
            </div>
          </div>

          {loading ? (
            <div className="p-6 text-xs text-slate-500">Loading sensor telemetry...</div>
          ) : filteredSensors.length === 0 ? (
            <div className="p-8 text-center space-y-2">
              <p className="text-sm font-medium text-slate-700">No sensors match the current filter</p>
              <button
                type="button"
                onClick={() => openAddSensor()}
                className="px-3.5 py-1.5 text-xs font-medium text-white bg-slate-900 rounded-md hover:bg-slate-800 cursor-pointer"
              >
                Register First Sensor
              </button>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="bg-slate-50 border-b border-slate-200 text-slate-600">
                    <th className="py-2.5 px-4 font-semibold">Node / Zone</th>
                    <th className="py-2.5 px-4 font-semibold text-right">Moisture</th>
                    <th className="py-2.5 px-4 font-semibold text-right">Voltage</th>
                    <th className="py-2.5 px-4 font-semibold">State</th>
                    <th className="py-2.5 px-4 font-semibold text-right">Drying Rate</th>
                    <th className="py-2.5 px-4 font-semibold text-right">Wi-Fi RSSI</th>
                    <th className="py-2.5 px-4 font-semibold text-right">Last Seen</th>
                    <th className="py-2.5 px-4 font-semibold text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {filteredSensors.map((s) => (
                    <tr key={s.device_id} className={`hover:bg-slate-50/75 ${!s.active ? 'opacity-55' : ''}`}>
                      <td className="py-2.5 px-4">
                        <div className="font-medium text-slate-900">{s.friendly_name}</div>
                        <div className="text-[11px] text-slate-500 font-mono">
                          {s.device_id} · {s.zone} · {s.chip}
                        </div>
                      </td>
                      <td className="py-2.5 px-4 text-right font-mono tabular-nums font-semibold text-slate-900">
                        {s.last_moisture_pct !== null ? `${s.last_moisture_pct.toFixed(1)}%` : '--'}
                      </td>
                      <td className="py-2.5 px-4 text-right font-mono tabular-nums text-slate-700">
                        {s.last_voltage !== null ? `${s.last_voltage.toFixed(3)} V` : '--'}
                      </td>
                      <td className={`py-2.5 px-4 uppercase tracking-wide text-[11px] ${levelTextClass(s.last_level, s.is_stale)}`}>
                        {s.is_stale ? 'STALE' : s.last_level || 'WAIT'}
                      </td>
                      <td className="py-2.5 px-4 text-right font-mono tabular-nums text-slate-700">
                        {s.analytics?.drying_rate_pct_per_hr !== null && s.analytics?.drying_rate_pct_per_hr !== undefined
                          ? `${s.analytics.drying_rate_pct_per_hr > 0 ? '+' : ''}${s.analytics.drying_rate_pct_per_hr.toFixed(2)}%/h`
                          : '--'}
                      </td>
                      <td className="py-2.5 px-4 text-right font-mono tabular-nums text-slate-700">
                        {s.last_rssi_dbm !== null ? `${s.last_rssi_dbm} dBm` : '--'}
                      </td>
                      <td className="py-2.5 px-4 text-right font-mono tabular-nums text-slate-600">
                        {formatRelativeAge(s.age_seconds)}
                      </td>
                      <td className="py-2.5 px-4 text-right space-x-2 whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() => openAddSensor(s)}
                          className="text-cyan-700 hover:text-cyan-900 font-medium cursor-pointer"
                        >
                          Edit
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDeleteSensor(s.device_id)}
                          className="text-rose-600 hover:text-rose-800 font-medium cursor-pointer inline-flex items-center gap-1"
                        >
                          <Trash2 className="w-3 h-3" />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {/* Worker Health Registry Strip */}
        <section className="bg-white border border-slate-200 rounded-lg p-5">
          <h3 className="text-sm font-semibold text-slate-900 mb-3">
            Parallel Async Worker &amp; ProcessPool Telemetry
          </h3>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 text-xs">
            {Object.entries(state?.workers || {}).map(([name, info]) => (
              <div key={name} className="px-3.5 py-2.5 rounded-md border border-slate-200 bg-slate-50/70 flex items-center justify-between gap-2">
                <div>
                  <div className="font-mono font-semibold text-slate-800">{name}</div>
                  {info.error && <div className="text-[11px] text-rose-700 truncate max-w-[210px]">{info.error}</div>}
                </div>
                <span className={`font-mono font-semibold ${info.connected ? 'text-emerald-700' : 'text-amber-700'}`}>
                  {info.connected ? 'RUNNING' : 'IDLE / ERR'}
                </span>
              </div>
            ))}
          </div>
        </section>
      </main>

      {/* Add / Edit Sensor Modal */}
      {sensorModalOpen && (
        <div className="fixed inset-0 z-50 bg-slate-950/50 flex items-center justify-center p-4">
          <form
            onSubmit={handleSaveSensor}
            className="bg-white border border-slate-200 rounded-lg max-w-lg w-full p-5 space-y-4 shadow-xl"
          >
            <div className="flex items-center justify-between border-b border-slate-200 pb-3">
              <h3 className="text-base font-semibold text-slate-900">Configure Yard Sensor Node</h3>
              <button type="button" onClick={() => setSensorModalOpen(false)} className="text-slate-400 hover:text-slate-700 cursor-pointer">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
              <div>
                <label className="block font-medium text-slate-700 mb-1">MQTT device_id</label>
                <input
                  required
                  value={editingSensor.device_id || ''}
                  onChange={(e) => setEditingSensor((p) => ({ ...p, device_id: e.target.value }))}
                  placeholder="moisture2"
                  className="w-full rounded border border-slate-300 px-3 py-1.5 font-mono"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Friendly Plant / Bed Name</label>
                <input
                  required
                  value={editingSensor.friendly_name || ''}
                  onChange={(e) => setEditingSensor((p) => ({ ...p, friendly_name: e.target.value }))}
                  placeholder="Raised Bed Tomato"
                  className="w-full rounded border border-slate-300 px-3 py-1.5"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Yard Zone</label>
                <input
                  value={editingSensor.zone || 'Garden'}
                  onChange={(e) => setEditingSensor((p) => ({ ...p, zone: e.target.value }))}
                  className="w-full rounded border border-slate-300 px-3 py-1.5"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Hardware Chip</label>
                <select
                  value={editingSensor.chip || 'XIAO ESP32-S3'}
                  onChange={(e) => setEditingSensor((p) => ({ ...p, chip: e.target.value }))}
                  className="w-full rounded border border-slate-300 px-3 py-1.5 bg-white"
                >
                  <option value="XIAO ESP32-S3">XIAO ESP32-S3</option>
                  <option value="XIAO ESP32-C3">XIAO ESP32-C3</option>
                </select>
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Dry Calibration (V)</label>
                <input
                  type="number"
                  step="0.01"
                  value={editingSensor.dry_v ?? 2.45}
                  onChange={(e) => setEditingSensor((p) => ({ ...p, dry_v: parseFloat(e.target.value) }))}
                  className="w-full rounded border border-slate-300 px-3 py-1.5 font-mono"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Wet Calibration (V)</label>
                <input
                  type="number"
                  step="0.01"
                  value={editingSensor.wet_v ?? 1.05}
                  onChange={(e) => setEditingSensor((p) => ({ ...p, wet_v: parseFloat(e.target.value) }))}
                  className="w-full rounded border border-slate-300 px-3 py-1.5 font-mono"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Dry Alert (%)</label>
                <input
                  type="number"
                  step="1"
                  value={editingSensor.dry_alert_pct ?? 28}
                  onChange={(e) => setEditingSensor((p) => ({ ...p, dry_alert_pct: parseFloat(e.target.value) }))}
                  className="w-full rounded border border-slate-300 px-3 py-1.5 font-mono"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Deep Sleep (min)</label>
                <input
                  type="number"
                  step="1"
                  value={editingSensor.sleep_minutes ?? 30}
                  onChange={(e) => setEditingSensor((p) => ({ ...p, sleep_minutes: parseInt(e.target.value, 10) }))}
                  className="w-full rounded border border-slate-300 px-3 py-1.5 font-mono"
                />
              </div>
            </div>

            <div className="flex items-center justify-between pt-3 border-t border-slate-200">
              <label className="inline-flex items-center gap-2 text-xs text-slate-700">
                <input
                  type="checkbox"
                  checked={editingSensor.active ?? true}
                  onChange={(e) => setEditingSensor((p) => ({ ...p, active: e.target.checked }))}
                />
                Sensor Active (Watchdog Enabled)
              </label>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setSensorModalOpen(false)}
                  className="px-3.5 py-1.5 text-xs font-medium text-slate-700 border border-slate-300 rounded-md hover:bg-slate-50 cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-4 py-1.5 text-xs font-medium text-white bg-slate-900 rounded-md hover:bg-slate-800 cursor-pointer"
                >
                  Save Node
                </button>
              </div>
            </div>
          </form>
        </div>
      )}

      {/* Edit parms.ini Modal */}
      {parmsModalOpen && (
        <div className="fixed inset-0 z-50 bg-slate-950/50 flex items-center justify-center p-4">
          <div className="bg-white border border-slate-200 rounded-lg max-w-3xl w-full p-5 space-y-4 shadow-xl">
            <div className="flex items-center justify-between border-b border-slate-200 pb-3">
              <div>
                <h3 className="text-base font-semibold text-slate-900 flex items-center gap-2">
                  <FileCode2 className="w-4 h-4 text-cyan-700" />
                  Edit parms.ini
                </h3>
                <p className="text-xs text-slate-500">
                  {parmsRedactedCount} secret field(s) masked with &lt;REDACTED&gt; and preserved automatically on save.
                </p>
              </div>
              <button type="button" onClick={() => setParmsModalOpen(false)} className="text-slate-400 hover:text-slate-700 cursor-pointer">
                <X className="w-4 h-4" />
              </button>
            </div>

            {parmsError && (
              <div className="p-2.5 rounded bg-rose-50 border border-rose-200 text-xs text-rose-800 font-mono">
                {parmsError}
              </div>
            )}

            <textarea
              value={parmsContent}
              onChange={(e) => setParmsContent(e.target.value)}
              rows={16}
              spellCheck={false}
              className="w-full rounded-md border border-slate-300 bg-slate-950 text-slate-100 p-3 font-mono text-xs leading-relaxed"
            />

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-200">
              <button
                type="button"
                onClick={() => setParmsModalOpen(false)}
                className="px-3.5 py-1.5 text-xs font-medium text-slate-700 border border-slate-300 rounded-md hover:bg-slate-50 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleSaveParms}
                className="px-4 py-1.5 text-xs font-medium text-white bg-slate-900 rounded-md hover:bg-slate-800 cursor-pointer"
              >
                Validate &amp; Save
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Docs Modal */}
      {docsModalOpen && (
        <div className="fixed inset-0 z-50 bg-slate-950/50 flex items-center justify-center p-4">
          <div className="bg-white border border-slate-200 rounded-lg max-w-3xl w-full p-5 space-y-4 shadow-xl">
            <div className="flex items-center justify-between border-b border-slate-200 pb-3">
              <h3 className="text-base font-semibold text-slate-900 flex items-center gap-2">
                <BookOpen className="w-4 h-4 text-cyan-700" />
                Yard Soil Monitor Documentation
              </h3>
              <button type="button" onClick={() => setDocsModalOpen(false)} className="text-slate-400 hover:text-slate-700 cursor-pointer">
                <X className="w-4 h-4" />
              </button>
            </div>
            <pre className="max-h-[420px] overflow-auto bg-slate-50 border border-slate-200 rounded p-4 text-xs font-mono whitespace-pre-wrap text-slate-800">
              {docsContent}
            </pre>
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => setDocsModalOpen(false)}
                className="px-4 py-1.5 text-xs font-medium text-white bg-slate-900 rounded-md cursor-pointer"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default App;
EOF_SOIL_MONITOR_FILE

chmod +x soil_monitor/run.sh
echo "Done! Commit and push soil_monitor/ to billt408/home-assistant-addons, then Reload & Install in Home Assistant."