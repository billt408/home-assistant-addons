"""Thread-safe SQLite WAL persistence for multi-sensor soil telemetry & CRUD."""

from __future__ import annotations

import json
import logging
import math
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from lib.soilmonitor import config as _cfg


_NO_SENSOR_LEVELS = frozenset(
    {"no_sensor", "no moisture sensor", "no_moisture_sensor", "missing", "unconnected", "fault"}
)
_VALID_SENSOR_MODES = ("auto", "installed", "none")


def normalize_sensor_mode(raw: object) -> str:
    val = str(raw or "auto").strip().lower()
    if val in ("none", "absent", "false", "0", "uninstalled", "no_sensor"):
        return "none"
    if val in ("installed", "present", "true", "1", "yes"):
        return "installed"
    return "auto"


def is_low_or_unwired_reading(voltage: Optional[float], level: Optional[str] = None) -> bool:
    lvl = str(level or "").strip().lower()
    if lvl in _NO_SENSOR_LEVELS:
        return True
    if voltage is None:
        return True
    try:
        return float(voltage) < 0.40
    except (TypeError, ValueError):
        return True


def _count_rapid_reversals(points: list[dict[str, Any]], *, max_dt_s: int = 300, min_dv: float = 0.15) -> int:
    reversals = 0
    prev_dir = 0
    for idx in range(1, len(points)):
        p0 = points[idx - 1]
        p1 = points[idx]
        v0 = p0.get("voltage")
        v1 = p1.get("voltage")
        t0 = p0.get("ts")
        t1 = p1.get("ts")
        if v0 is None or v1 is None or t0 is None or t1 is None:
            prev_dir = 0
            continue
        dt = int(t1) - int(t0)
        if dt <= 0 or dt > max_dt_s:
            prev_dir = 0
            continue
        dv = float(v1) - float(v0)
        if abs(dv) < min_dv:
            continue
        cur_dir = 1 if dv > 0 else -1
        if prev_dir != 0 and cur_dir != prev_dir:
            reversals += 1
        prev_dir = cur_dir
    return reversals


def diagnose_sensor_presence(
    points: list[dict[str, Any]],
    *,
    sensor_mode: str = "auto",
    sleep_minutes: int = 30,
    current_sensor_present: Optional[bool] = None,
    current_diag_reason: str = "",
) -> tuple[bool, str]:
    """Diagnose whether a physical moisture probe is attached based on mode, firmware flag, and ADC stability."""
    mode = normalize_sensor_mode(sensor_mode)
    if mode == "none":
        return False, "Configured as no moisture sensor installed"
    if current_sensor_present is False:
        return False, current_diag_reason or "Firmware diagnostic: no moisture sensor detected"
    if not points:
        return True, ""

    last = points[-1]
    last_v = last.get("voltage")
    last_lvl = str(last.get("level") or "").strip().lower()
    if is_low_or_unwired_reading(last_v, last_lvl):
        if last_v is not None:
            return False, f"ADC {float(last_v):.3f} V < 0.40 V floor (open/disconnected probe)"
        return False, "No moisture probe voltage detected"

    if mode == "installed":
        return True, ""

    recent = points[-12:]
    last8 = points[-8:]
    if any(is_low_or_unwired_reading(p.get("voltage"), p.get("level")) for p in last8):
        tail: list[dict[str, Any]] = []
        for p in reversed(recent):
            pv = p.get("voltage")
            pl = str(p.get("level") or "").strip().lower()
            if pv is None or float(pv) < 0.40 or pl == "fault":
                break
            tail.append(p)
        tail.reverse()
        min_calm = 3 if int(sleep_minutes or 30) >= 5 else 5
        tail_vs = [float(p["voltage"]) for p in tail if p.get("voltage") is not None]
        spread = (max(tail_vs) - min(tail_vs)) if tail_vs else 9.9
        if len(tail) < min_calm or spread > 0.22:
            return False, "Floating/unsettled ADC bounce after <0.40V reading"

    reversals = _count_rapid_reversals(recent)
    if reversals >= 3:
        return False, f"Floating open-pin oscillation ({reversals} rapid voltage reversals)"

    if len(recent) >= 6:
        t_span = int(recent[-1]["ts"]) - int(recent[0]["ts"])
        vs = [float(p["voltage"]) for p in recent if p.get("voltage") is not None]
        if 0 < t_span <= 1800 and vs and (max(vs) - min(vs)) >= 0.35 and reversals >= 2:
            return False, "Floating open-pin instability"

    return True, ""


def filter_noisy_history_points(
    points: list[dict[str, Any]],
    *,
    sensor_mode: str = "auto",
    sleep_minutes: int = 30,
    latest_present: bool = True,
) -> list[dict[str, Any]]:
    """Strip <0.40V fault rows and open-pin floating ADC noise segments from chart/analytics series."""
    mode = normalize_sensor_mode(sensor_mode)
    if mode == "none" or not points:
        return []

    if mode == "installed":
        return [
            p for p in points
            if not is_low_or_unwired_reading(p.get("voltage"), p.get("level"))
            and p.get("moisture_pct") is not None
        ]

    has_low = any(is_low_or_unwired_reading(p.get("voltage"), p.get("level")) for p in points)
    reversals = _count_rapid_reversals(points)
    if not latest_present and (has_low or reversals >= 3):
        return []

    # Keep only calm contiguous segments when no_sensor / floating ADC noise occurred in the window
    min_calm = 3 if int(sleep_minutes or 30) >= 5 else 5
    segments: list[tuple[bool, list[dict[str, Any]]]] = []
    cur: list[dict[str, Any]] = []
    bounded_left = False

    for p in points:
        if is_low_or_unwired_reading(p.get("voltage"), p.get("level")) or p.get("moisture_pct") is None:
            if cur:
                segments.append((bounded_left or True, cur))
                cur = []
            bounded_left = True
        else:
            cur.append(p)
    if cur:
        segments.append((bounded_left, cur))

    kept: list[dict[str, Any]] = []
    for seg_idx, (has_fault_neighbor, seg) in enumerate(segments):
        seg_reversals = _count_rapid_reversals(seg)
        if seg_reversals >= 3:
            continue
        is_trailing_tail = seg_idx == len(segments) - 1
        if has_fault_neighbor:
            # Drop short isolated spikes between/after <0.40V readings, or unstable trailing spikes
            if len(seg) < min_calm:
                continue
            seg_vs = [float(p["voltage"]) for p in seg if p.get("voltage") is not None]
            if seg_vs and len(seg) <= min_calm + 1 and (max(seg_vs) - min(seg_vs)) > 0.25:
                continue
            if not is_trailing_tail and len(seg) <= 8 and seg_reversals >= 2:
                continue
        kept.extend(seg)
    return kept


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


def classify_level(
    voltage: Optional[float],
    moisture_pct: Optional[float],
    dry_alert_pct: float,
    *,
    sensor_present: bool = True,
) -> str:
    if not sensor_present or voltage is None or float(voltage) < 0.40 or moisture_pct is None:
        return "no_sensor"
    if moisture_pct < float(dry_alert_pct):
        return "dry"
    if moisture_pct < 65.0:
        return "moist"
    return "wet"


def clamp_battery_pct(
    battery_pct: Optional[float],
    battery_v: Optional[float],
    full_v: float = 4.20,
    empty_v: float = 3.30,
) -> Optional[float]:
    if battery_pct is not None:
        return round(max(0.0, min(100.0, float(battery_pct))), 1)
    if battery_v is not None:
        v = float(battery_v)
        if 2.0 <= v <= 5.0 and full_v > empty_v:
            pct = ((v - empty_v) / (full_v - empty_v)) * 100.0
            return round(max(0.0, min(100.0, pct)), 1)
    return None


def c_to_f(temp_c: float) -> float:
    return round((float(temp_c) * 9.0 / 5.0) + 32.0, 2)


def f_to_c(temp_f: float) -> float:
    return round((float(temp_f) - 32.0) * 5.0 / 9.0, 2)


def normalize_temperature_pair(
    temp_f: Optional[float] = None,
    temp_c: Optional[float] = None,
) -> tuple[Optional[float], Optional[float]]:
    eff_c: Optional[float] = None
    eff_f: Optional[float] = None
    if temp_c is not None:
        try:
            c_val = float(temp_c)
            if math.isfinite(c_val) and -50.0 <= c_val <= 125.0:
                eff_c = round(c_val, 2)
        except (TypeError, ValueError):
            eff_c = None
    if temp_f is not None:
        try:
            f_val = float(temp_f)
            if math.isfinite(f_val) and -58.0 <= f_val <= 257.0:
                eff_f = round(f_val, 2)
        except (TypeError, ValueError):
            eff_f = None
    if eff_c is None and eff_f is not None:
        eff_c = f_to_c(eff_f)
    elif eff_f is None and eff_c is not None:
        eff_f = c_to_f(eff_c)
    if eff_c is None or eff_f is None:
        return None, None
    return eff_f, eff_c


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
                    battery_alert_pct REAL NOT NULL DEFAULT 20.0,
                    sleep_minutes INTEGER NOT NULL DEFAULT 30,
                    active INTEGER NOT NULL DEFAULT 1,
                    keep_awake INTEGER NOT NULL DEFAULT 0,
                    sensor_mode TEXT NOT NULL DEFAULT 'auto',
                    notes TEXT NOT NULL DEFAULT '',
                    last_dry_sms_ts INTEGER NOT NULL DEFAULT 0,
                    sms_cooldown_ts INTEGER NOT NULL DEFAULT 0,
                    sms_armed INTEGER NOT NULL DEFAULT 1,
                    last_battery_sms_ts INTEGER NOT NULL DEFAULT 0,
                    battery_sms_cooldown_ts INTEGER NOT NULL DEFAULT 0,
                    battery_sms_armed INTEGER NOT NULL DEFAULT 1,
                    last_rssi_dbm INTEGER,
                    last_rssi_ts INTEGER,
                    ip_address TEXT,
                    node_name TEXT,
                    firmware_version TEXT,
                    created_ts INTEGER NOT NULL,
                    updated_ts INTEGER NOT NULL
                );
                """
            )
            # Safe schema migration for existing /data/soil_monitor.db files
            cols = {
                r["name"]
                for r in cur.execute("PRAGMA table_info(sensors);").fetchall()
            }
            if "sensor_mode" not in cols:
                cur.execute("ALTER TABLE sensors ADD COLUMN sensor_mode TEXT NOT NULL DEFAULT 'auto';")
            if "last_dry_sms_ts" not in cols:
                cur.execute("ALTER TABLE sensors ADD COLUMN last_dry_sms_ts INTEGER NOT NULL DEFAULT 0;")
            if "sms_cooldown_ts" not in cols:
                cur.execute("ALTER TABLE sensors ADD COLUMN sms_cooldown_ts INTEGER NOT NULL DEFAULT 0;")
                cur.execute(
                    "UPDATE sensors SET sms_cooldown_ts = last_dry_sms_ts WHERE last_dry_sms_ts > 0;"
                )
            if "sms_armed" not in cols:
                cur.execute("ALTER TABLE sensors ADD COLUMN sms_armed INTEGER NOT NULL DEFAULT 1;")
            if "last_rssi_dbm" not in cols:
                cur.execute("ALTER TABLE sensors ADD COLUMN last_rssi_dbm INTEGER;")
            if "last_rssi_ts" not in cols:
                cur.execute("ALTER TABLE sensors ADD COLUMN last_rssi_ts INTEGER;")
            if "ip_address" not in cols:
                cur.execute("ALTER TABLE sensors ADD COLUMN ip_address TEXT;")
            if "node_name" not in cols:
                cur.execute("ALTER TABLE sensors ADD COLUMN node_name TEXT;")
            if "firmware_version" not in cols:
                cur.execute("ALTER TABLE sensors ADD COLUMN firmware_version TEXT;")
            if "battery_alert_pct" not in cols:
                cur.execute("ALTER TABLE sensors ADD COLUMN battery_alert_pct REAL NOT NULL DEFAULT 20.0;")
            if "last_battery_sms_ts" not in cols:
                cur.execute("ALTER TABLE sensors ADD COLUMN last_battery_sms_ts INTEGER NOT NULL DEFAULT 0;")
            if "battery_sms_cooldown_ts" not in cols:
                cur.execute("ALTER TABLE sensors ADD COLUMN battery_sms_cooldown_ts INTEGER NOT NULL DEFAULT 0;")
            if "battery_sms_armed" not in cols:
                cur.execute("ALTER TABLE sensors ADD COLUMN battery_sms_armed INTEGER NOT NULL DEFAULT 1;")
            if "keep_awake" not in cols:
                cur.execute("ALTER TABLE sensors ADD COLUMN keep_awake INTEGER NOT NULL DEFAULT 0;")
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
                CREATE TABLE IF NOT EXISTS battery_readings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_id TEXT NOT NULL,
                    ts INTEGER NOT NULL,
                    battery_pct REAL,
                    battery_v REAL,
                    source TEXT,
                    raw_payload TEXT
                );
                """
            )
            cur.execute("CREATE INDEX IF NOT EXISTS idx_battery_dev_ts ON battery_readings(device_id, ts);")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS signal_readings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_id TEXT NOT NULL,
                    ts INTEGER NOT NULL,
                    rssi_dbm INTEGER NOT NULL,
                    source TEXT,
                    raw_payload TEXT
                );
                """
            )
            cur.execute("CREATE INDEX IF NOT EXISTS idx_signal_dev_ts ON signal_readings(device_id, ts);")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS temperature_readings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_id TEXT NOT NULL,
                    ts INTEGER NOT NULL,
                    temp_f REAL,
                    temp_c REAL,
                    source TEXT,
                    raw_payload TEXT
                );
                """
            )
            cur.execute("CREATE INDEX IF NOT EXISTS idx_temp_dev_ts ON temperature_readings(device_id, ts);")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS discovered_unregistered (
                    device_id TEXT PRIMARY KEY,
                    chip TEXT,
                    last_voltage REAL,
                    last_level TEXT,
                    last_rssi_dbm INTEGER,
                    last_battery_pct REAL,
                    last_battery_v REAL,
                    last_temp_f REAL,
                    last_temp_c REAL,
                    last_temp_ts INTEGER,
                    ip_address TEXT,
                    node_name TEXT,
                    firmware_version TEXT,
                    topic TEXT,
                    last_seen_ts INTEGER NOT NULL,
                    message_count INTEGER NOT NULL DEFAULT 1
                );
                """
            )
            unreg_cols = {
                r["name"]
                for r in cur.execute("PRAGMA table_info(discovered_unregistered);").fetchall()
            }
            if "last_battery_pct" not in unreg_cols:
                cur.execute("ALTER TABLE discovered_unregistered ADD COLUMN last_battery_pct REAL;")
            if "last_battery_v" not in unreg_cols:
                cur.execute("ALTER TABLE discovered_unregistered ADD COLUMN last_battery_v REAL;")
            if "last_temp_f" not in unreg_cols:
                cur.execute("ALTER TABLE discovered_unregistered ADD COLUMN last_temp_f REAL;")
            if "last_temp_c" not in unreg_cols:
                cur.execute("ALTER TABLE discovered_unregistered ADD COLUMN last_temp_c REAL;")
            if "last_temp_ts" not in unreg_cols:
                cur.execute("ALTER TABLE discovered_unregistered ADD COLUMN last_temp_ts INTEGER;")
            if "ip_address" not in unreg_cols:
                cur.execute("ALTER TABLE discovered_unregistered ADD COLUMN ip_address TEXT;")
            if "node_name" not in unreg_cols:
                cur.execute("ALTER TABLE discovered_unregistered ADD COLUMN node_name TEXT;")
            if "firmware_version" not in unreg_cols:
                cur.execute("ALTER TABLE discovered_unregistered ADD COLUMN firmware_version TEXT;")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS alert_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts INTEGER NOT NULL,
                    device_id TEXT NOT NULL,
                    friendly_name TEXT NOT NULL DEFAULT '',
                    zone TEXT NOT NULL DEFAULT '',
                    provider TEXT NOT NULL,
                    status TEXT NOT NULL,
                    is_test INTEGER NOT NULL DEFAULT 0,
                    alert_type TEXT NOT NULL DEFAULT 'dry_soil',
                    moisture_pct REAL,
                    dry_alert_pct REAL,
                    voltage REAL,
                    battery_pct REAL,
                    battery_alert_pct REAL,
                    battery_v REAL,
                    recipients_json TEXT NOT NULL DEFAULT '[]',
                    sent_json TEXT NOT NULL DEFAULT '[]',
                    errors_json TEXT NOT NULL DEFAULT '[]',
                    message_body TEXT NOT NULL DEFAULT ''
                );
                """
            )
            alert_cols = {
                r["name"]
                for r in cur.execute("PRAGMA table_info(alert_logs);").fetchall()
            }
            if "alert_type" not in alert_cols:
                cur.execute("ALTER TABLE alert_logs ADD COLUMN alert_type TEXT NOT NULL DEFAULT 'dry_soil';")
            if "battery_pct" not in alert_cols:
                cur.execute("ALTER TABLE alert_logs ADD COLUMN battery_pct REAL;")
            if "battery_alert_pct" not in alert_cols:
                cur.execute("ALTER TABLE alert_logs ADD COLUMN battery_alert_pct REAL;")
            if "battery_v" not in alert_cols:
                cur.execute("ALTER TABLE alert_logs ADD COLUMN battery_v REAL;")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_alert_logs_ts ON alert_logs(ts DESC, id DESC);")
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
                    COALESCE(s.last_rssi_dbm, r.rssi_dbm) AS last_rssi_dbm,
                    COALESCE(s.last_rssi_ts, CASE WHEN r.rssi_dbm IS NOT NULL THEN r.ts ELSE NULL END) AS last_rssi_ts,
                    r.source AS last_source,
                    b.ts AS last_battery_ts,
                    b.battery_pct AS last_battery_pct,
                    b.battery_v AS last_battery_v,
                    t.ts AS last_temp_ts,
                    t.temp_f AS last_temp_f,
                    t.temp_c AS last_temp_c
                FROM sensors s
                LEFT JOIN readings r ON r.id = (
                    SELECT id FROM readings r2
                    WHERE r2.device_id = s.device_id
                    ORDER BY r2.ts DESC, r2.id DESC
                    LIMIT 1
                )
                LEFT JOIN battery_readings b ON b.id = (
                    SELECT id FROM battery_readings b2
                    WHERE b2.device_id = s.device_id
                    ORDER BY b2.ts DESC, b2.id DESC
                    LIMIT 1
                )
                LEFT JOIN temperature_readings t ON t.id = (
                    SELECT id FROM temperature_readings t2
                    WHERE t2.device_id = s.device_id
                    ORDER BY t2.ts DESC, t2.id DESC
                    LIMIT 1
                )
            """
            if not include_archived:
                sql += " WHERE s.active = 1"
            sql += " ORDER BY s.active DESC, s.zone ASC, s.friendly_name ASC;"
            rows = [dict(row) for row in cur.execute(sql).fetchall()]
            for item in rows:
                mode = normalize_sensor_mode(item.get("sensor_mode"))
                item["sensor_mode"] = mode
                dev_id = item["device_id"]
                recent_rows = cur.execute(
                    """
                    SELECT ts, voltage, moisture_pct, level
                    FROM readings
                    WHERE device_id = ?
                    ORDER BY ts DESC, id DESC
                    LIMIT 12;
                    """,
                    (dev_id,),
                ).fetchall()
                recent_asc = [dict(r) for r in reversed(recent_rows)]
                last_lvl = str(item.get("last_level") or "").strip().lower()
                fw_present: Optional[bool] = False if last_lvl in ("no_sensor", "no moisture sensor", "no_moisture_sensor") else None
                present, diag_reason = diagnose_sensor_presence(
                    recent_asc,
                    sensor_mode=mode,
                    sleep_minutes=int(item.get("sleep_minutes") or 30),
                    current_sensor_present=fw_present,
                )
                item["moisture_sensor_present"] = present
                item["diag_reason"] = diag_reason
                if not present and (recent_asc or mode == "none"):
                    item["last_moisture_pct"] = None
                    item["last_level"] = "no_sensor"
                elif last_lvl == "fault":
                    item["last_moisture_pct"] = None
                    item["last_level"] = "no_sensor"
                    item["moisture_sensor_present"] = False
            return rows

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
        raw_bat_alert = payload.get("battery_alert_pct")
        battery_alert_pct = max(1.0, min(95.0, round(float(20.0 if raw_bat_alert is None or raw_bat_alert == "" else raw_bat_alert), 1)))
        sleep_minutes = max(1, min(1440, int(payload.get("sleep_minutes", 30))))
        active = 1 if bool(payload.get("active", True)) else 0
        sensor_mode = normalize_sensor_mode(payload.get("sensor_mode"))
        notes = str(payload.get("notes") or "").strip()[:500]
        now_ts = int(time.time())

        with self._lock:
            existing = self._conn.execute(
                "SELECT created_ts, keep_awake, ip_address, node_name, firmware_version FROM sensors WHERE device_id = ?",
                (device_id,),
            ).fetchone()
            unreg = self._conn.execute(
                "SELECT ip_address, node_name, firmware_version FROM discovered_unregistered WHERE device_id = ?",
                (device_id,),
            ).fetchone()
            created_ts = int(existing["created_ts"]) if existing else now_ts
            keep_awake = (
                (1 if bool(payload.get("keep_awake")) else 0)
                if "keep_awake" in payload
                else (int(existing["keep_awake"]) if existing and "keep_awake" in existing.keys() else 0)
            )
            if "ip_address" in payload:
                raw_ip = str(payload.get("ip_address") or "").strip()[:64]
                eff_ip: Optional[str] = raw_ip or None
            else:
                eff_ip = (
                    (existing["ip_address"] if existing else None)
                    or (unreg["ip_address"] if unreg else None)
                )
            if "node_name" in payload:
                raw_nn = str(payload.get("node_name") or "").strip()[:120]
                eff_nn: Optional[str] = raw_nn or None
            else:
                eff_nn = (
                    (existing["node_name"] if existing else None)
                    or (unreg["node_name"] if unreg else None)
                )
            if "firmware_version" in payload:
                raw_fw = str(payload.get("firmware_version") or "").strip()[:64]
                eff_fw: Optional[str] = raw_fw or None
            else:
                eff_fw = (
                    (existing["firmware_version"] if existing else None)
                    or (unreg["firmware_version"] if unreg else None)
                )
            self._conn.execute(
                """
                INSERT INTO sensors (
                    device_id, friendly_name, zone, chip, dry_v, wet_v,
                    dry_alert_pct, battery_alert_pct, sleep_minutes, active, keep_awake, sensor_mode, notes,
                    ip_address, node_name, firmware_version, created_ts, updated_ts
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    friendly_name = excluded.friendly_name,
                    zone = excluded.zone,
                    chip = excluded.chip,
                    dry_v = excluded.dry_v,
                    wet_v = excluded.wet_v,
                    dry_alert_pct = excluded.dry_alert_pct,
                    battery_alert_pct = excluded.battery_alert_pct,
                    sleep_minutes = excluded.sleep_minutes,
                    active = excluded.active,
                    keep_awake = excluded.keep_awake,
                    sensor_mode = excluded.sensor_mode,
                    notes = excluded.notes,
                    ip_address = excluded.ip_address,
                    node_name = excluded.node_name,
                    firmware_version = excluded.firmware_version,
                    updated_ts = excluded.updated_ts;
                """,
                (
                    device_id, friendly_name, zone, chip, dry_v, wet_v,
                    dry_alert_pct, battery_alert_pct, sleep_minutes, active, keep_awake, sensor_mode, notes,
                    eff_ip, eff_nn, eff_fw, created_ts, now_ts,
                ),
            )
            self._conn.execute(
                "DELETE FROM discovered_unregistered WHERE device_id = ?", (device_id,)
            )
            self._conn.commit()
        return self.get_sensor(device_id) or {}

    def set_sensor_keep_awake(self, device_id: str, keep_awake: bool) -> Optional[dict[str, Any]]:
        clean = str(device_id or "").strip()
        if not clean:
            return None
        with self._lock:
            cur = self._conn.execute(
                "UPDATE sensors SET keep_awake = ?, updated_ts = ? WHERE device_id = ?;",
                (1 if keep_awake else 0, int(time.time()), clean),
            )
            self._conn.commit()
            if cur.rowcount == 0:
                return None
        return self.get_sensor(clean)

    def set_sensor_active(self, device_id: str, active: bool) -> Optional[dict[str, Any]]:
        clean = str(device_id or "").strip()
        if not clean:
            return None
        with self._lock:
            cur = self._conn.execute(
                "UPDATE sensors SET active = ?, updated_ts = ? WHERE device_id = ?;",
                (1 if active else 0, int(time.time()), clean),
            )
            self._conn.commit()
            if cur.rowcount == 0:
                return None
        return self.get_sensor(clean)

    def calibrate_sensor_point(
        self,
        device_id: str,
        target: str,
        voltage: Optional[float] = None,
    ) -> dict[str, Any]:
        clean = str(device_id or "").strip()
        clean_target = str(target or "").strip().lower()
        if clean_target not in ("dry", "wet"):
            raise ValueError("target must be 'dry' or 'wet'")
        with self._lock:
            sensor = self._conn.execute(
                "SELECT * FROM sensors WHERE device_id = ?;", (clean,)
            ).fetchone()
            if sensor is None:
                raise KeyError("Sensor not found.")
            captured_v: Optional[float] = None
            if voltage is not None:
                captured_v = round(float(voltage), 3)
            else:
                r = self._conn.execute(
                    """
                    SELECT voltage FROM readings
                    WHERE device_id = ? AND voltage IS NOT NULL
                    ORDER BY ts DESC, id DESC LIMIT 1;
                    """,
                    (clean,),
                ).fetchone()
                if r is not None and r["voltage"] is not None:
                    captured_v = round(float(r["voltage"]), 3)
            if captured_v is None or math.isnan(captured_v):
                raise ValueError("No moisture voltage reading available to capture.")
            if captured_v < 0.05 or captured_v > 4.5:
                raise ValueError(f"Voltage {captured_v:.3f}V is outside valid calibration range (0.05V - 4.50V).")

            dry_v = float(sensor["dry_v"])
            wet_v = float(sensor["wet_v"])
            if clean_target == "dry":
                if captured_v <= wet_v + 0.05:
                    raise ValueError(
                        f"Dry V ({captured_v:.3f}V) must be at least 0.05V higher than Wet V ({wet_v:.3f}V)."
                    )
                dry_v = captured_v
            else:
                if dry_v <= captured_v + 0.05:
                    raise ValueError(
                        f"Wet V ({captured_v:.3f}V) must be at least 0.05V lower than Dry V ({dry_v:.3f}V)."
                    )
                wet_v = captured_v

            self._conn.execute(
                "UPDATE sensors SET dry_v = ?, wet_v = ?, updated_ts = ? WHERE device_id = ?;",
                (round(dry_v, 3), round(wet_v, 3), int(time.time()), clean),
            )
            self._conn.commit()
        updated = self.get_sensor(clean) or {}
        return {
            "device_id": clean,
            "target": clean_target,
            "captured_voltage": captured_v,
            "dry_v": round(dry_v, 3),
            "wet_v": round(wet_v, 3),
            "sensor": updated,
        }

    def delete_sensor(self, device_id: str, purge_history: bool = False) -> bool:
        clean = str(device_id or "").strip()
        if not clean:
            return False
        with self._lock:
            cur = self._conn.execute("DELETE FROM sensors WHERE device_id = ?", (clean,))
            if purge_history:
                self._conn.execute("DELETE FROM readings WHERE device_id = ?", (clean,))
                self._conn.execute("DELETE FROM battery_readings WHERE device_id = ?", (clean,))
                self._conn.execute("DELETE FROM signal_readings WHERE device_id = ?", (clean,))
                self._conn.execute("DELETE FROM temperature_readings WHERE device_id = ?", (clean,))
            self._conn.commit()
            return cur.rowcount > 0

    def list_unregistered(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM discovered_unregistered ORDER BY last_seen_ts DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def _resolve_registered_sensor_locked(
        self,
        clean_id: str,
        *,
        node_name: Optional[str] = None,
        ip_address: Optional[str] = None,
    ) -> tuple[str, Optional[sqlite3.Row]]:
        cid = str(clean_id or "").strip()
        nn = str(node_name or "").strip()
        ip = str(ip_address or "").strip()
        if cid:
            row = self._conn.execute(
                "SELECT * FROM sensors WHERE device_id = ? LIMIT 1;",
                (cid,),
            ).fetchone()
            if row is not None:
                return str(row["device_id"]), row
            row = self._conn.execute(
                "SELECT * FROM sensors WHERE LOWER(device_id) = LOWER(?) ORDER BY active DESC, updated_ts DESC LIMIT 1;",
                (cid,),
            ).fetchone()
            if row is not None:
                return str(row["device_id"]), row

        name_candidates: list[str] = []
        for raw in (cid, nn):
            val = str(raw or "").strip().lower()
            if not val:
                continue
            for v in (val, val.replace("_", "-"), val.replace("-", "_")):
                if v and v not in name_candidates:
                    name_candidates.append(v)

        for cand in name_candidates:
            row = self._conn.execute(
                """
                SELECT * FROM sensors
                WHERE LOWER(TRIM(COALESCE(node_name, ''))) = ?
                ORDER BY active DESC, updated_ts DESC
                LIMIT 1;
                """,
                (cand,),
            ).fetchone()
            if row is not None:
                return str(row["device_id"]), row

        if ip:
            ip_rows = self._conn.execute(
                "SELECT * FROM sensors WHERE TRIM(COALESCE(ip_address, '')) = ? AND active = 1;",
                (ip,),
            ).fetchall()
            if len(ip_rows) == 1:
                return str(ip_rows[0]["device_id"]), ip_rows[0]

        return cid, None

    def resolve_registered_device_id(
        self,
        candidate: str,
        *,
        node_name: Optional[str] = None,
        ip_address: Optional[str] = None,
    ) -> Optional[str]:
        with self._lock:
            resolved_id, row = self._resolve_registered_sensor_locked(
                candidate,
                node_name=node_name,
                ip_address=ip_address,
            )
            return resolved_id if row is not None else None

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
        battery_pct: Optional[float] = None,
        battery_v: Optional[float] = None,
        temp_f: Optional[float] = None,
        temp_c: Optional[float] = None,
        sensor_present: Optional[bool] = None,
        diag_reason: str = "",
        ip_address: Optional[str] = None,
        node_name: Optional[str] = None,
        firmware_version: Optional[str] = None,
        topic: str = "",
        raw_payload: str = "",
    ) -> dict[str, Any]:
        orig_id = str(device_id or "").strip()
        clean_id = orig_id
        eff_ts = int(ts) if ts and int(ts) > 1_600_000_000 else int(time.time())
        eff_bat_pct = clamp_battery_pct(battery_pct, battery_v)
        eff_temp_f, eff_temp_c = normalize_temperature_pair(temp_f, temp_c)
        eff_ip = str(ip_address).strip()[:64] if ip_address and str(ip_address).strip() else None
        eff_nn = str(node_name).strip()[:120] if node_name and str(node_name).strip() else None
        eff_fw = str(firmware_version).strip()[:64] if firmware_version and str(firmware_version).strip() else None
        lvl_low = str(level or "").strip().lower()
        explicit_absent = (sensor_present is False) or (lvl_low in ("no_sensor", "no moisture sensor", "no_moisture_sensor", "missing", "unconnected"))
        with self._lock:
            clean_id, sensor = self._resolve_registered_sensor_locked(
                orig_id, node_name=eff_nn, ip_address=eff_ip
            )
            if sensor is not None and orig_id and orig_id.lower() != clean_id.lower():
                self._conn.execute(
                    "DELETE FROM discovered_unregistered WHERE LOWER(device_id) = LOWER(?);",
                    (orig_id,),
                )
            if sensor is None:
                unreg_level = "no_sensor" if (explicit_absent or voltage is None or float(voltage) < 0.40) else level
                self._conn.execute(
                    """
                    INSERT INTO discovered_unregistered (
                        device_id, chip, last_voltage, last_level, last_rssi_dbm,
                        last_battery_pct, last_battery_v, last_temp_f, last_temp_c, last_temp_ts,
                        ip_address, node_name, firmware_version,
                        topic, last_seen_ts, message_count
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                    ON CONFLICT(device_id) DO UPDATE SET
                        chip = excluded.chip,
                        last_voltage = COALESCE(excluded.last_voltage, discovered_unregistered.last_voltage),
                        last_level = excluded.last_level,
                        last_rssi_dbm = COALESCE(excluded.last_rssi_dbm, discovered_unregistered.last_rssi_dbm),
                        last_battery_pct = COALESCE(excluded.last_battery_pct, discovered_unregistered.last_battery_pct),
                        last_battery_v = COALESCE(excluded.last_battery_v, discovered_unregistered.last_battery_v),
                        last_temp_f = COALESCE(excluded.last_temp_f, discovered_unregistered.last_temp_f),
                        last_temp_c = COALESCE(excluded.last_temp_c, discovered_unregistered.last_temp_c),
                        last_temp_ts = COALESCE(excluded.last_temp_ts, discovered_unregistered.last_temp_ts),
                        ip_address = COALESCE(excluded.ip_address, discovered_unregistered.ip_address),
                        node_name = COALESCE(excluded.node_name, discovered_unregistered.node_name),
                        firmware_version = COALESCE(excluded.firmware_version, discovered_unregistered.firmware_version),
                        topic = excluded.topic,
                        last_seen_ts = excluded.last_seen_ts,
                        message_count = discovered_unregistered.message_count + 1;
                    """,
                    (
                        clean_id, chip, voltage, unreg_level, rssi_dbm,
                        eff_bat_pct, battery_v, eff_temp_f, eff_temp_c,
                        eff_ts if eff_temp_f is not None else None,
                        eff_ip, eff_nn, eff_fw, topic, eff_ts,
                    ),
                )
                self._conn.commit()
                return {
                    "registered": False,
                    "device_id": clean_id,
                    "ip_address": eff_ip,
                    "node_name": eff_nn,
                    "firmware_version": eff_fw,
                    "temp_f": eff_temp_f,
                    "temp_c": eff_temp_c,
                    "ts": eff_ts,
                }

            mode = normalize_sensor_mode(sensor["sensor_mode"] if "sensor_mode" in sensor.keys() else "auto")
            recent_rows = self._conn.execute(
                """
                SELECT ts, voltage, moisture_pct, level
                FROM readings
                WHERE device_id = ?
                ORDER BY ts DESC, id DESC
                LIMIT 11;
                """,
                (clean_id,),
            ).fetchall()
            diag_window = [dict(r) for r in reversed(recent_rows)]
            diag_window.append(
                {
                    "ts": eff_ts,
                    "voltage": voltage,
                    "moisture_pct": None,
                    "level": lvl_low or "unknown",
                }
            )
            eff_present, eff_diag_reason = diagnose_sensor_presence(
                diag_window,
                sensor_mode=mode,
                sleep_minutes=int(sensor["sleep_minutes"] or 30),
                current_sensor_present=False if explicit_absent else sensor_present,
                current_diag_reason=diag_reason,
            )

            pct = (
                clamp_moisture_pct(voltage, float(sensor["dry_v"]), float(sensor["wet_v"]))
                if eff_present
                else None
            )
            eff_level = classify_level(
                voltage,
                pct,
                float(sensor["dry_alert_pct"]),
                sensor_present=eff_present,
            )
            self._conn.execute(
                """
                INSERT INTO readings (
                    device_id, ts, voltage, moisture_pct, level, rssi_dbm, chip, source, raw_payload
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (clean_id, eff_ts, voltage, pct, eff_level, rssi_dbm, chip, source, raw_payload[:1000]),
            )
            if rssi_dbm is not None:
                self._conn.execute(
                    "UPDATE sensors SET last_rssi_dbm = ?, last_rssi_ts = ? WHERE device_id = ?;",
                    (int(rssi_dbm), eff_ts, clean_id),
                )
                self._conn.execute(
                    """
                    INSERT INTO signal_readings (
                        device_id, ts, rssi_dbm, source, raw_payload
                    ) VALUES (?, ?, ?, ?, ?);
                    """,
                    (clean_id, eff_ts, int(rssi_dbm), source, raw_payload[:1000]),
                )
            if eff_ip or eff_nn or eff_fw:
                self._conn.execute(
                    """
                    UPDATE sensors
                    SET ip_address = COALESCE(?, ip_address),
                        node_name = COALESCE(?, node_name),
                        firmware_version = COALESCE(?, firmware_version)
                    WHERE device_id = ?;
                    """,
                    (eff_ip, eff_nn, eff_fw, clean_id),
                )
            if eff_bat_pct is not None or battery_v is not None:
                self._conn.execute(
                    """
                    INSERT INTO battery_readings (
                        device_id, ts, battery_pct, battery_v, source, raw_payload
                    ) VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (clean_id, eff_ts, eff_bat_pct, battery_v, source, raw_payload[:1000]),
                )
            if eff_temp_f is not None or eff_temp_c is not None:
                self._conn.execute(
                    """
                    INSERT INTO temperature_readings (
                        device_id, ts, temp_f, temp_c, source, raw_payload
                    ) VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (clean_id, eff_ts, eff_temp_f, eff_temp_c, source, raw_payload[:1000]),
                )
            self._conn.commit()
            return {
                "registered": True,
                "device_id": clean_id,
                "friendly_name": sensor["friendly_name"],
                "zone": sensor["zone"],
                "chip": chip,
                "ip_address": eff_ip or sensor["ip_address"],
                "node_name": eff_nn or sensor["node_name"],
                "firmware_version": eff_fw or sensor["firmware_version"],
                "dry_v": float(sensor["dry_v"]),
                "wet_v": float(sensor["wet_v"]),
                "dry_alert_pct": float(sensor["dry_alert_pct"]),
                "battery_alert_pct": float(sensor["battery_alert_pct"] if "battery_alert_pct" in sensor.keys() and sensor["battery_alert_pct"] is not None else 20.0),
                "active": bool(sensor["active"]),
                "sensor_mode": mode,
                "moisture_sensor_present": eff_present,
                "diag_reason": eff_diag_reason,
                "last_dry_sms_ts": int(sensor["last_dry_sms_ts"] or 0),
                "sms_cooldown_ts": int(sensor["sms_cooldown_ts"] or 0),
                "sms_armed": bool(sensor["sms_armed"] if sensor["sms_armed"] is not None else 1),
                "last_battery_sms_ts": int(sensor["last_battery_sms_ts"] or 0) if "last_battery_sms_ts" in sensor.keys() else 0,
                "battery_sms_cooldown_ts": int(sensor["battery_sms_cooldown_ts"] or 0) if "battery_sms_cooldown_ts" in sensor.keys() else 0,
                "battery_sms_armed": bool(sensor["battery_sms_armed"] if "battery_sms_armed" in sensor.keys() and sensor["battery_sms_armed"] is not None else 1),
                "ts": eff_ts,
                "voltage": voltage,
                "moisture_pct": pct,
                "level": eff_level,
                "rssi_dbm": rssi_dbm,
                "battery_pct": eff_bat_pct,
                "battery_v": battery_v,
                "temp_f": eff_temp_f,
                "temp_c": eff_temp_c,
            }

    def ingest_battery_reading(
        self,
        *,
        device_id: str,
        battery_pct: Optional[float] = None,
        battery_v: Optional[float] = None,
        chip: str = "XIAO ESP32-S3",
        source: str = "mqtt_battery",
        rssi_dbm: Optional[int] = None,
        ip_address: Optional[str] = None,
        node_name: Optional[str] = None,
        firmware_version: Optional[str] = None,
        ts: Optional[int] = None,
        topic: str = "",
        raw_payload: str = "",
    ) -> dict[str, Any]:
        orig_id = str(device_id or "").strip()
        clean_id = orig_id
        eff_ts = int(ts) if ts and int(ts) > 1_600_000_000 else int(time.time())
        eff_bat_pct = clamp_battery_pct(battery_pct, battery_v)
        eff_ip = str(ip_address).strip()[:64] if ip_address and str(ip_address).strip() else None
        eff_nn = str(node_name).strip()[:120] if node_name and str(node_name).strip() else None
        eff_fw = str(firmware_version).strip()[:64] if firmware_version and str(firmware_version).strip() else None
        if eff_bat_pct is None and battery_v is None and eff_ip is None and eff_nn is None and eff_fw is None:
            return {"registered": False, "device_id": clean_id, "ts": eff_ts, "recorded": False}
        with self._lock:
            clean_id, sensor = self._resolve_registered_sensor_locked(
                orig_id, node_name=eff_nn, ip_address=eff_ip
            )
            if sensor is not None and orig_id and orig_id.lower() != clean_id.lower():
                self._conn.execute(
                    "DELETE FROM discovered_unregistered WHERE LOWER(device_id) = LOWER(?);",
                    (orig_id,),
                )
            if sensor is None:
                self._conn.execute(
                    """
                    INSERT INTO discovered_unregistered (
                        device_id, chip, last_voltage, last_level, last_rssi_dbm,
                        last_battery_pct, last_battery_v, ip_address, node_name, firmware_version,
                        topic, last_seen_ts, message_count
                    ) VALUES (?, ?, NULL, 'battery', ?, ?, ?, ?, ?, ?, ?, ?, 1)
                    ON CONFLICT(device_id) DO UPDATE SET
                        chip = excluded.chip,
                        last_rssi_dbm = COALESCE(excluded.last_rssi_dbm, discovered_unregistered.last_rssi_dbm),
                        last_battery_pct = COALESCE(excluded.last_battery_pct, discovered_unregistered.last_battery_pct),
                        last_battery_v = COALESCE(excluded.last_battery_v, discovered_unregistered.last_battery_v),
                        ip_address = COALESCE(excluded.ip_address, discovered_unregistered.ip_address),
                        node_name = COALESCE(excluded.node_name, discovered_unregistered.node_name),
                        firmware_version = COALESCE(excluded.firmware_version, discovered_unregistered.firmware_version),
                        topic = excluded.topic,
                        last_seen_ts = excluded.last_seen_ts,
                        message_count = discovered_unregistered.message_count + 1;
                    """,
                    (clean_id, chip, rssi_dbm, eff_bat_pct, battery_v, eff_ip, eff_nn, eff_fw, topic, eff_ts),
                )
                self._conn.commit()
                return {"registered": False, "device_id": clean_id, "ts": eff_ts, "recorded": False}

            if eff_bat_pct is not None or battery_v is not None:
                self._conn.execute(
                    """
                    INSERT INTO battery_readings (
                        device_id, ts, battery_pct, battery_v, source, raw_payload
                    ) VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (clean_id, eff_ts, eff_bat_pct, battery_v, source, raw_payload[:1000]),
                )
            if rssi_dbm is not None:
                self._conn.execute(
                    "UPDATE sensors SET last_rssi_dbm = ?, last_rssi_ts = ? WHERE device_id = ?;",
                    (int(rssi_dbm), eff_ts, clean_id),
                )
                self._conn.execute(
                    """
                    INSERT INTO signal_readings (
                        device_id, ts, rssi_dbm, source, raw_payload
                    ) VALUES (?, ?, ?, ?, ?);
                    """,
                    (clean_id, eff_ts, int(rssi_dbm), source, raw_payload[:1000]),
                )
            if eff_ip or eff_nn or eff_fw:
                self._conn.execute(
                    """
                    UPDATE sensors
                    SET ip_address = COALESCE(?, ip_address),
                        node_name = COALESCE(?, node_name),
                        firmware_version = COALESCE(?, firmware_version)
                    WHERE device_id = ?;
                    """,
                    (eff_ip, eff_nn, eff_fw, clean_id),
                )
            self._conn.commit()
            return {
                "registered": True,
                "device_id": clean_id,
                "friendly_name": sensor["friendly_name"],
                "zone": sensor["zone"],
                "chip": chip or sensor["chip"],
                "active": bool(sensor["active"]),
                "battery_alert_pct": float(sensor["battery_alert_pct"] if "battery_alert_pct" in sensor.keys() and sensor["battery_alert_pct"] is not None else 20.0),
                "last_battery_sms_ts": int(sensor["last_battery_sms_ts"] or 0) if "last_battery_sms_ts" in sensor.keys() else 0,
                "battery_sms_cooldown_ts": int(sensor["battery_sms_cooldown_ts"] or 0) if "battery_sms_cooldown_ts" in sensor.keys() else 0,
                "battery_sms_armed": bool(sensor["battery_sms_armed"] if "battery_sms_armed" in sensor.keys() and sensor["battery_sms_armed"] is not None else 1),
                "ts": eff_ts,
                "battery_pct": eff_bat_pct,
                "battery_v": battery_v,
                "ip_address": eff_ip or sensor["ip_address"],
                "node_name": eff_nn or sensor["node_name"],
                "firmware_version": eff_fw or sensor["firmware_version"],
                "rssi_dbm": int(rssi_dbm) if rssi_dbm is not None else sensor["last_rssi_dbm"],
                "recorded": True,
            }

    def ingest_signal_reading(
        self,
        *,
        device_id: str,
        rssi_dbm: Optional[int],
        chip: str = "XIAO ESP32-S3",
        source: str = "mqtt_signal",
        ip_address: Optional[str] = None,
        node_name: Optional[str] = None,
        firmware_version: Optional[str] = None,
        ts: Optional[int] = None,
        topic: str = "",
        raw_payload: str = "",
    ) -> dict[str, Any]:
        orig_id = str(device_id or "").strip()
        clean_id = orig_id
        eff_ts = int(ts) if ts and int(ts) > 1_600_000_000 else int(time.time())
        eff_ip = str(ip_address).strip()[:64] if ip_address and str(ip_address).strip() else None
        eff_nn = str(node_name).strip()[:120] if node_name and str(node_name).strip() else None
        eff_fw = str(firmware_version).strip()[:64] if firmware_version and str(firmware_version).strip() else None
        if not clean_id or (rssi_dbm is None and eff_ip is None and eff_nn is None and eff_fw is None):
            return {"registered": False, "device_id": clean_id, "ts": eff_ts, "recorded": False}
        eff_rssi = int(rssi_dbm) if rssi_dbm is not None else None
        with self._lock:
            clean_id, sensor = self._resolve_registered_sensor_locked(
                orig_id, node_name=eff_nn, ip_address=eff_ip
            )
            if sensor is not None and orig_id and orig_id.lower() != clean_id.lower():
                self._conn.execute(
                    "DELETE FROM discovered_unregistered WHERE LOWER(device_id) = LOWER(?);",
                    (orig_id,),
                )
            if sensor is None:
                self._conn.execute(
                    """
                    INSERT INTO discovered_unregistered (
                        device_id, chip, last_voltage, last_level, last_rssi_dbm,
                        ip_address, node_name, firmware_version, topic, last_seen_ts, message_count
                    ) VALUES (?, ?, NULL, 'signal', ?, ?, ?, ?, ?, ?, 1)
                    ON CONFLICT(device_id) DO UPDATE SET
                        chip = excluded.chip,
                        last_rssi_dbm = COALESCE(excluded.last_rssi_dbm, discovered_unregistered.last_rssi_dbm),
                        ip_address = COALESCE(excluded.ip_address, discovered_unregistered.ip_address),
                        node_name = COALESCE(excluded.node_name, discovered_unregistered.node_name),
                        firmware_version = COALESCE(excluded.firmware_version, discovered_unregistered.firmware_version),
                        topic = excluded.topic,
                        last_seen_ts = excluded.last_seen_ts,
                        message_count = discovered_unregistered.message_count + 1;
                    """,
                    (clean_id, chip, eff_rssi, eff_ip, eff_nn, eff_fw, topic, eff_ts),
                )
                self._conn.commit()
                return {
                    "registered": False,
                    "device_id": clean_id,
                    "ts": eff_ts,
                    "rssi_dbm": eff_rssi,
                    "ip_address": eff_ip,
                    "node_name": eff_nn,
                    "firmware_version": eff_fw,
                    "source": source,
                    "recorded": False,
                }

            if eff_rssi is not None:
                self._conn.execute(
                    "UPDATE sensors SET last_rssi_dbm = ?, last_rssi_ts = ? WHERE device_id = ?;",
                    (eff_rssi, eff_ts, clean_id),
                )
                self._conn.execute(
                    """
                    INSERT INTO signal_readings (
                        device_id, ts, rssi_dbm, source, raw_payload
                    ) VALUES (?, ?, ?, ?, ?);
                    """,
                    (clean_id, eff_ts, eff_rssi, source, raw_payload[:1000]),
                )
            if eff_ip or eff_nn or eff_fw:
                self._conn.execute(
                    """
                    UPDATE sensors
                    SET ip_address = COALESCE(?, ip_address),
                        node_name = COALESCE(?, node_name),
                        firmware_version = COALESCE(?, firmware_version)
                    WHERE device_id = ?;
                    """,
                    (eff_ip, eff_nn, eff_fw, clean_id),
                )
            self._conn.commit()
            return {
                "registered": True,
                "device_id": clean_id,
                "ts": eff_ts,
                "rssi_dbm": eff_rssi,
                "ip_address": eff_ip or sensor["ip_address"],
                "node_name": eff_nn or sensor["node_name"],
                "firmware_version": eff_fw or sensor["firmware_version"],
                "source": source,
                "recorded": True,
            }

    def ingest_temperature_reading(
        self,
        *,
        device_id: str,
        temp_f: Optional[float] = None,
        temp_c: Optional[float] = None,
        chip: str = "XIAO ESP32-S3",
        source: str = "mqtt_temperature",
        rssi_dbm: Optional[int] = None,
        ip_address: Optional[str] = None,
        node_name: Optional[str] = None,
        firmware_version: Optional[str] = None,
        ts: Optional[int] = None,
        topic: str = "",
        raw_payload: str = "",
    ) -> dict[str, Any]:
        orig_id = str(device_id or "").strip()
        clean_id = orig_id
        eff_ts = int(ts) if ts and int(ts) > 1_600_000_000 else int(time.time())
        eff_temp_f, eff_temp_c = normalize_temperature_pair(temp_f, temp_c)
        eff_ip = str(ip_address).strip()[:64] if ip_address and str(ip_address).strip() else None
        eff_nn = str(node_name).strip()[:120] if node_name and str(node_name).strip() else None
        eff_fw = str(firmware_version).strip()[:64] if firmware_version and str(firmware_version).strip() else None
        if not clean_id or (eff_temp_f is None and eff_ip is None and eff_nn is None and eff_fw is None and rssi_dbm is None):
            return {"registered": False, "device_id": clean_id, "ts": eff_ts, "recorded": False}
        eff_rssi = int(rssi_dbm) if rssi_dbm is not None else None
        with self._lock:
            clean_id, sensor = self._resolve_registered_sensor_locked(
                orig_id, node_name=eff_nn, ip_address=eff_ip
            )
            if sensor is not None and orig_id and orig_id.lower() != clean_id.lower():
                self._conn.execute(
                    "DELETE FROM discovered_unregistered WHERE LOWER(device_id) = LOWER(?);",
                    (orig_id,),
                )
            if sensor is None:
                self._conn.execute(
                    """
                    INSERT INTO discovered_unregistered (
                        device_id, chip, last_voltage, last_level, last_rssi_dbm,
                        last_temp_f, last_temp_c, last_temp_ts,
                        ip_address, node_name, firmware_version, topic, last_seen_ts, message_count
                    ) VALUES (?, ?, NULL, 'temperature', ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                    ON CONFLICT(device_id) DO UPDATE SET
                        chip = excluded.chip,
                        last_rssi_dbm = COALESCE(excluded.last_rssi_dbm, discovered_unregistered.last_rssi_dbm),
                        last_temp_f = COALESCE(excluded.last_temp_f, discovered_unregistered.last_temp_f),
                        last_temp_c = COALESCE(excluded.last_temp_c, discovered_unregistered.last_temp_c),
                        last_temp_ts = COALESCE(excluded.last_temp_ts, discovered_unregistered.last_temp_ts),
                        ip_address = COALESCE(excluded.ip_address, discovered_unregistered.ip_address),
                        node_name = COALESCE(excluded.node_name, discovered_unregistered.node_name),
                        firmware_version = COALESCE(excluded.firmware_version, discovered_unregistered.firmware_version),
                        topic = excluded.topic,
                        last_seen_ts = excluded.last_seen_ts,
                        message_count = discovered_unregistered.message_count + 1;
                    """,
                    (
                        clean_id, chip, eff_rssi,
                        eff_temp_f, eff_temp_c, eff_ts if eff_temp_f is not None else None,
                        eff_ip, eff_nn, eff_fw, topic, eff_ts,
                    ),
                )
                self._conn.commit()
                return {
                    "registered": False,
                    "device_id": clean_id,
                    "ts": eff_ts,
                    "temp_f": eff_temp_f,
                    "temp_c": eff_temp_c,
                    "rssi_dbm": eff_rssi,
                    "ip_address": eff_ip,
                    "node_name": eff_nn,
                    "firmware_version": eff_fw,
                    "source": source,
                    "recorded": False,
                }

            if eff_temp_f is not None or eff_temp_c is not None:
                self._conn.execute(
                    """
                    INSERT INTO temperature_readings (
                        device_id, ts, temp_f, temp_c, source, raw_payload
                    ) VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (clean_id, eff_ts, eff_temp_f, eff_temp_c, source, raw_payload[:1000]),
                )
            if eff_rssi is not None:
                self._conn.execute(
                    "UPDATE sensors SET last_rssi_dbm = ?, last_rssi_ts = ? WHERE device_id = ?;",
                    (eff_rssi, eff_ts, clean_id),
                )
                self._conn.execute(
                    """
                    INSERT INTO signal_readings (
                        device_id, ts, rssi_dbm, source, raw_payload
                    ) VALUES (?, ?, ?, ?, ?);
                    """,
                    (clean_id, eff_ts, eff_rssi, source, raw_payload[:1000]),
                )
            if eff_ip or eff_nn or eff_fw:
                self._conn.execute(
                    """
                    UPDATE sensors
                    SET ip_address = COALESCE(?, ip_address),
                        node_name = COALESCE(?, node_name),
                        firmware_version = COALESCE(?, firmware_version)
                    WHERE device_id = ?;
                    """,
                    (eff_ip, eff_nn, eff_fw, clean_id),
                )
            self._conn.commit()
            return {
                "registered": True,
                "device_id": clean_id,
                "friendly_name": sensor["friendly_name"],
                "zone": sensor["zone"],
                "ts": eff_ts,
                "temp_f": eff_temp_f,
                "temp_c": eff_temp_c,
                "rssi_dbm": eff_rssi if eff_rssi is not None else sensor["last_rssi_dbm"],
                "ip_address": eff_ip or sensor["ip_address"],
                "node_name": eff_nn or sensor["node_name"],
                "firmware_version": eff_fw or sensor["firmware_version"],
                "source": source,
                "recorded": True,
            }

    def update_sensor_network_info(
        self,
        device_id: str,
        *,
        ip_address: Optional[str] = None,
        node_name: Optional[str] = None,
        unregistered: bool = False,
    ) -> None:
        clean_id = str(device_id or "").strip()
        eff_ip = str(ip_address).strip()[:64] if ip_address and str(ip_address).strip() else None
        eff_nn = str(node_name).strip()[:120] if node_name and str(node_name).strip() else None
        if not clean_id or (eff_ip is None and eff_nn is None):
            return
        table = "discovered_unregistered" if unregistered else "sensors"
        with self._lock:
            self._conn.execute(
                f"""
                UPDATE {table}
                SET ip_address = COALESCE(?, ip_address),
                    node_name = COALESCE(node_name, ?)
                WHERE device_id = ?;
                """,
                (eff_ip, eff_nn, clean_id),
            )
            self._conn.commit()

    def update_sensor_sms_state(
        self,
        device_id: str,
        *,
        sms_armed: Optional[bool] = None,
        last_dry_sms_ts: Optional[int] = None,
        sms_cooldown_ts: Optional[int] = None,
    ) -> None:
        clean_id = str(device_id or "").strip()
        if not clean_id:
            return
        updates: list[str] = []
        params: list[Any] = []
        if sms_armed is not None:
            updates.append("sms_armed = ?")
            params.append(1 if sms_armed else 0)
        if last_dry_sms_ts is not None:
            updates.append("last_dry_sms_ts = ?")
            params.append(int(last_dry_sms_ts))
        if sms_cooldown_ts is not None:
            updates.append("sms_cooldown_ts = ?")
            params.append(int(sms_cooldown_ts))
        if not updates:
            return
        params.append(clean_id)
        with self._lock:
            self._conn.execute(f"UPDATE sensors SET {', '.join(updates)} WHERE device_id = ?", params)
            self._conn.commit()

    def evaluate_and_update_sms_state(
        self,
        device_id: str,
        *,
        moisture_pct: float,
        hysteresis_pct: float,
        cooldown_s: float,
        eval_ts: int,
        sms_enabled: bool,
        has_recipients: bool,
        in_send_window: bool,
    ) -> dict[str, Any]:
        """Atomically evaluate recovery/cooldown against authoritative SQLite sensor state."""
        clean_id = str(device_id or "").strip()
        if not clean_id:
            return {"action": "skip", "reason": "missing_device_id"}

        pct = float(moisture_pct)
        hyst = max(0.0, float(hysteresis_pct))
        eff_eval_ts = int(eval_ts)

        with self._lock:
            sensor = self._conn.execute(
                """
                SELECT device_id, active, dry_alert_pct, sms_armed, last_dry_sms_ts, sms_cooldown_ts
                FROM sensors
                WHERE device_id = ?
                """,
                (clean_id,),
            ).fetchone()
            if sensor is None or not bool(sensor["active"]):
                return {"action": "skip", "reason": "inactive_or_missing"}

            dry_thresh = float(sensor["dry_alert_pct"] or 28.0)
            armed = bool(sensor["sms_armed"] if sensor["sms_armed"] is not None else 1)
            cooldown_anchor = int(sensor["sms_cooldown_ts"] or 0)

            # Recovery marks sms_armed=1 WITHOUT resetting active sms_cooldown_ts
            if pct >= (dry_thresh + hyst):
                if not armed:
                    self._conn.execute(
                        "UPDATE sensors SET sms_armed = 1 WHERE device_id = ?;",
                        (clean_id,),
                    )
                    self._conn.commit()
                return {
                    "action": "recovered",
                    "dry_alert_pct": dry_thresh,
                    "sms_armed": True,
                    "sms_cooldown_ts": cooldown_anchor,
                }

            if pct <= dry_thresh and sms_enabled and has_recipients:
                if not in_send_window:
                    return {
                        "action": "outside_window",
                        "dry_alert_pct": dry_thresh,
                        "sms_cooldown_ts": cooldown_anchor,
                    }

                cooldown_elapsed = (cooldown_anchor <= 0) or ((eff_eval_ts - cooldown_anchor) >= float(cooldown_s))
                if not cooldown_elapsed:
                    remaining_s = max(0, int(math.ceil((cooldown_anchor + float(cooldown_s)) - eff_eval_ts)))
                    return {
                        "action": "cooldown_active",
                        "dry_alert_pct": dry_thresh,
                        "sms_cooldown_ts": cooldown_anchor,
                        "remaining_s": remaining_s,
                    }

                self._conn.execute(
                    """
                    UPDATE sensors
                    SET sms_armed = 0, last_dry_sms_ts = ?, sms_cooldown_ts = ?
                    WHERE device_id = ?;
                    """,
                    (eff_eval_ts, eff_eval_ts, clean_id),
                )
                self._conn.commit()
                return {
                    "action": "send",
                    "dry_alert_pct": dry_thresh,
                    "eval_ts": eff_eval_ts,
                    "prev_cooldown_ts": cooldown_anchor,
                }

            return {
                "action": "deadband",
                "dry_alert_pct": dry_thresh,
                "sms_cooldown_ts": cooldown_anchor,
            }

    def update_sensor_battery_sms_state(
        self,
        device_id: str,
        *,
        battery_sms_armed: Optional[bool] = None,
        last_battery_sms_ts: Optional[int] = None,
        battery_sms_cooldown_ts: Optional[int] = None,
    ) -> None:
        clean_id = str(device_id or "").strip()
        if not clean_id:
            return
        updates: list[str] = []
        params: list[Any] = []
        if battery_sms_armed is not None:
            updates.append("battery_sms_armed = ?")
            params.append(1 if battery_sms_armed else 0)
        if last_battery_sms_ts is not None:
            updates.append("last_battery_sms_ts = ?")
            params.append(int(last_battery_sms_ts))
        if battery_sms_cooldown_ts is not None:
            updates.append("battery_sms_cooldown_ts = ?")
            params.append(int(battery_sms_cooldown_ts))
        if not updates:
            return
        params.append(clean_id)
        with self._lock:
            self._conn.execute(f"UPDATE sensors SET {', '.join(updates)} WHERE device_id = ?", params)
            self._conn.commit()

    def evaluate_and_update_battery_sms_state(
        self,
        device_id: str,
        *,
        battery_pct: float,
        hysteresis_pct: float,
        cooldown_s: float,
        eval_ts: int,
        sms_enabled: bool,
        battery_alert_enabled: bool,
        has_recipients: bool,
        in_send_window: bool,
    ) -> dict[str, Any]:
        """Atomically evaluate low-battery recovery/cooldown against authoritative SQLite sensor state."""
        clean_id = str(device_id or "").strip()
        if not clean_id:
            return {"action": "skip", "reason": "missing_device_id"}

        pct = float(battery_pct)
        hyst = max(0.0, float(hysteresis_pct))
        eff_eval_ts = int(eval_ts)

        with self._lock:
            sensor = self._conn.execute(
                """
                SELECT
                    device_id, active, battery_alert_pct,
                    battery_sms_armed, last_battery_sms_ts, battery_sms_cooldown_ts
                FROM sensors
                WHERE device_id = ?
                """,
                (clean_id,),
            ).fetchone()
            if sensor is None or not bool(sensor["active"]):
                return {"action": "skip", "reason": "inactive_or_missing"}

            bat_thresh = float(sensor["battery_alert_pct"] if sensor["battery_alert_pct"] is not None else 20.0)
            armed = bool(sensor["battery_sms_armed"] if sensor["battery_sms_armed"] is not None else 1)
            cooldown_anchor = int(sensor["battery_sms_cooldown_ts"] or 0)

            # Recovery marks battery_sms_armed=1 WITHOUT resetting active battery_sms_cooldown_ts
            if pct >= (bat_thresh + hyst):
                if not armed:
                    self._conn.execute(
                        "UPDATE sensors SET battery_sms_armed = 1 WHERE device_id = ?;",
                        (clean_id,),
                    )
                    self._conn.commit()
                return {
                    "action": "recovered",
                    "battery_alert_pct": bat_thresh,
                    "battery_sms_armed": True,
                    "battery_sms_cooldown_ts": cooldown_anchor,
                }

            if pct <= bat_thresh and sms_enabled and battery_alert_enabled and has_recipients:
                if not in_send_window:
                    return {
                        "action": "outside_window",
                        "battery_alert_pct": bat_thresh,
                        "battery_sms_cooldown_ts": cooldown_anchor,
                    }

                cooldown_elapsed = (cooldown_anchor <= 0) or ((eff_eval_ts - cooldown_anchor) >= float(cooldown_s))
                if not cooldown_elapsed:
                    remaining_s = max(0, int(math.ceil((cooldown_anchor + float(cooldown_s)) - eff_eval_ts)))
                    return {
                        "action": "cooldown_active",
                        "battery_alert_pct": bat_thresh,
                        "battery_sms_cooldown_ts": cooldown_anchor,
                        "remaining_s": remaining_s,
                    }

                self._conn.execute(
                    """
                    UPDATE sensors
                    SET battery_sms_armed = 0, last_battery_sms_ts = ?, battery_sms_cooldown_ts = ?
                    WHERE device_id = ?;
                    """,
                    (eff_eval_ts, eff_eval_ts, clean_id),
                )
                self._conn.commit()
                return {
                    "action": "send",
                    "battery_alert_pct": bat_thresh,
                    "eval_ts": eff_eval_ts,
                    "prev_cooldown_ts": cooldown_anchor,
                }

            return {
                "action": "deadband",
                "battery_alert_pct": bat_thresh,
                "battery_sms_cooldown_ts": cooldown_anchor,
            }

    def query_history(
        self,
        *,
        device_ids: Optional[list[str]] = None,
        hours: float = 24.0,
        limit_per_sensor: int = 900,
        start_ts: Optional[int] = None,
        end_ts: Optional[int] = None,
    ) -> dict[str, list[dict[str, Any]]]:
        now_s = int(time.time())
        eff_end = int(end_ts) if end_ts is not None else now_s
        if start_ts is not None:
            eff_start = min(int(start_ts), eff_end - 60)
        else:
            eff_start = int(eff_end - max(1.0 / 60.0, float(hours)) * 3600)
        limit = max(2, int(limit_per_sensor))
        with self._lock:
            sensor_rows = self._conn.execute(
                "SELECT device_id, active, sleep_minutes, sensor_mode FROM sensors;"
            ).fetchall()
            sensor_meta = {r["device_id"]: dict(r) for r in sensor_rows}
            if device_ids:
                ids = [str(d).strip() for d in device_ids if str(d).strip()]
            else:
                ids = [
                    r["device_id"]
                    for r in sensor_rows
                    if bool(r["active"])
                ]
            out: dict[str, list[dict[str, Any]]] = {}
            for dev_id in ids:
                meta = sensor_meta.get(dev_id, {})
                mode = normalize_sensor_mode(meta.get("sensor_mode"))
                sleep_m = int(meta.get("sleep_minutes") or 30)
                if mode == "none":
                    out[dev_id] = []
                    continue

                latest_rows = self._conn.execute(
                    """
                    SELECT ts, voltage, moisture_pct, level
                    FROM readings
                    WHERE device_id = ?
                    ORDER BY ts DESC, id DESC
                    LIMIT 12;
                    """,
                    (dev_id,),
                ).fetchall()
                latest_asc = [dict(r) for r in reversed(latest_rows)]
                last_lvl = str(latest_asc[-1].get("level") or "").lower() if latest_asc else ""
                fw_present: Optional[bool] = False if last_lvl in ("no_sensor", "no moisture sensor", "no_moisture_sensor") else None
                latest_present, _ = diagnose_sensor_presence(
                    latest_asc,
                    sensor_mode=mode,
                    sleep_minutes=sleep_m,
                    current_sensor_present=fw_present,
                )

                rows = self._conn.execute(
                    """
                    SELECT ts, voltage, moisture_pct, level, rssi_dbm
                    FROM readings
                    WHERE device_id = ? AND ts >= ? AND ts <= ?
                    ORDER BY ts ASC, id ASC;
                    """,
                    (dev_id, eff_start, eff_end),
                ).fetchall()
                if not rows:
                    out[dev_id] = []
                    continue

                raw_pts = [dict(r) for r in rows]
                cleaned = filter_noisy_history_points(
                    raw_pts,
                    sensor_mode=mode,
                    sleep_minutes=sleep_m,
                    latest_present=latest_present,
                )
                if not cleaned:
                    out[dev_id] = []
                    continue

                total = len(cleaned)
                if total <= limit:
                    out[dev_id] = cleaned
                else:
                    step = max(2, math.ceil((total - 1) / (limit - 1)))
                    sampled = [
                        cleaned[i]
                        for i in range(total)
                        if i == 0 or i == total - 1 or (i % step) == 0
                    ]
                    out[dev_id] = sampled
            return out

    def query_battery_history(
        self,
        *,
        device_ids: Optional[list[str]] = None,
        hours: float = 24.0,
        limit_per_sensor: int = 900,
        start_ts: Optional[int] = None,
        end_ts: Optional[int] = None,
    ) -> dict[str, list[dict[str, Any]]]:
        now_s = int(time.time())
        eff_end = int(end_ts) if end_ts is not None else now_s
        if start_ts is not None:
            eff_start = min(int(start_ts), eff_end - 60)
        else:
            eff_start = int(eff_end - max(1.0 / 60.0, float(hours)) * 3600)
        limit = max(2, int(limit_per_sensor))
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
                total = int(
                    self._conn.execute(
                        "SELECT COUNT(*) FROM battery_readings WHERE device_id = ? AND ts >= ? AND ts <= ?;",
                        (dev_id, eff_start, eff_end),
                    ).fetchone()[0]
                )
                if total == 0:
                    out[dev_id] = []
                    continue
                if total <= limit:
                    rows = self._conn.execute(
                        """
                        SELECT ts, battery_pct, battery_v
                        FROM battery_readings
                        WHERE device_id = ? AND ts >= ? AND ts <= ?
                        ORDER BY ts ASC, id ASC;
                        """,
                        (dev_id, eff_start, eff_end),
                    ).fetchall()
                else:
                    step = max(2, math.ceil((total - 1) / (limit - 1)))
                    rows = self._conn.execute(
                        """
                        SELECT ts, battery_pct, battery_v
                        FROM (
                            SELECT
                                ts, battery_pct, battery_v, id,
                                ROW_NUMBER() OVER (ORDER BY ts ASC, id ASC) AS rn
                            FROM battery_readings
                            WHERE device_id = ? AND ts >= ? AND ts <= ?
                        )
                        WHERE rn = 1 OR rn = ? OR ((rn - 1) % ?) = 0
                        ORDER BY ts ASC, id ASC;
                        """,
                        (dev_id, eff_start, eff_end, total, step),
                    ).fetchall()
                out[dev_id] = [dict(r) for r in rows]
            return out

    def query_wifi_history(
        self,
        *,
        device_ids: Optional[list[str]] = None,
        hours: float = 24.0,
        limit_per_sensor: int = 900,
        start_ts: Optional[int] = None,
        end_ts: Optional[int] = None,
    ) -> dict[str, list[dict[str, Any]]]:
        now_s = int(time.time())
        eff_end = int(end_ts) if end_ts is not None else now_s
        if start_ts is not None:
            eff_start = min(int(start_ts), eff_end - 60)
        else:
            eff_start = int(eff_end - max(1.0 / 60.0, float(hours)) * 3600)
        limit = max(2, int(limit_per_sensor))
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
                sig_rows = self._conn.execute(
                    """
                    SELECT ts, rssi_dbm, source
                    FROM signal_readings
                    WHERE device_id = ? AND ts >= ? AND ts <= ?
                    ORDER BY ts ASC, id ASC;
                    """,
                    (dev_id, eff_start, eff_end),
                ).fetchall()
                read_rows = self._conn.execute(
                    """
                    SELECT ts, rssi_dbm, source
                    FROM readings
                    WHERE device_id = ? AND ts >= ? AND ts <= ? AND rssi_dbm IS NOT NULL
                    ORDER BY ts ASC, id ASC;
                    """,
                    (dev_id, eff_start, eff_end),
                ).fetchall()
                if not sig_rows and not read_rows:
                    out[dev_id] = []
                    continue

                by_ts: dict[int, dict[str, Any]] = {}
                for r in read_rows:
                    ts_val = int(r["ts"])
                    by_ts[ts_val] = {
                        "ts": ts_val,
                        "rssi_dbm": int(r["rssi_dbm"]),
                        "source": r["source"],
                    }
                for r in sig_rows:
                    ts_val = int(r["ts"])
                    by_ts[ts_val] = {
                        "ts": ts_val,
                        "rssi_dbm": int(r["rssi_dbm"]),
                        "source": r["source"],
                    }
                merged = [by_ts[k] for k in sorted(by_ts.keys())]
                total = len(merged)
                if total <= limit:
                    out[dev_id] = merged
                else:
                    step = max(2, math.ceil((total - 1) / (limit - 1)))
                    out[dev_id] = [
                        merged[i]
                        for i in range(total)
                        if i == 0 or i == total - 1 or (i % step) == 0
                    ]
            return out

    def query_temperature_history(
        self,
        *,
        device_ids: Optional[list[str]] = None,
        hours: float = 24.0,
        limit_per_sensor: int = 900,
        start_ts: Optional[int] = None,
        end_ts: Optional[int] = None,
    ) -> dict[str, list[dict[str, Any]]]:
        now_s = int(time.time())
        eff_end = int(end_ts) if end_ts is not None else now_s
        if start_ts is not None:
            eff_start = min(int(start_ts), eff_end - 60)
        else:
            eff_start = int(eff_end - max(1.0 / 60.0, float(hours)) * 3600)
        limit = max(2, int(limit_per_sensor))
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
                total = int(
                    self._conn.execute(
                        "SELECT COUNT(*) FROM temperature_readings WHERE device_id = ? AND ts >= ? AND ts <= ?;",
                        (dev_id, eff_start, eff_end),
                    ).fetchone()[0]
                )
                if total == 0:
                    out[dev_id] = []
                    continue
                if total <= limit:
                    rows = self._conn.execute(
                        """
                        SELECT ts, temp_f, temp_c, source
                        FROM temperature_readings
                        WHERE device_id = ? AND ts >= ? AND ts <= ?
                        ORDER BY ts ASC, id ASC;
                        """,
                        (dev_id, eff_start, eff_end),
                    ).fetchall()
                else:
                    step = max(2, math.ceil((total - 1) / (limit - 1)))
                    rows = self._conn.execute(
                        """
                        SELECT ts, temp_f, temp_c, source
                        FROM (
                            SELECT
                                ts, temp_f, temp_c, source, id,
                                ROW_NUMBER() OVER (ORDER BY ts ASC, id ASC) AS rn
                            FROM temperature_readings
                            WHERE device_id = ? AND ts >= ? AND ts <= ?
                        )
                        WHERE rn = 1 OR rn = ? OR ((rn - 1) % ?) = 0
                        ORDER BY ts ASC, id ASC;
                        """,
                        (dev_id, eff_start, eff_end, total, step),
                    ).fetchall()
                out[dev_id] = [dict(r) for r in rows]
            return out

    def insert_alert_log(
        self,
        *,
        device_id: str,
        friendly_name: str = "",
        zone: str = "",
        provider: str,
        status: str,
        is_test: bool = False,
        alert_type: str = "dry_soil",
        moisture_pct: Optional[float] = None,
        dry_alert_pct: Optional[float] = None,
        voltage: Optional[float] = None,
        battery_pct: Optional[float] = None,
        battery_alert_pct: Optional[float] = None,
        battery_v: Optional[float] = None,
        recipients: Optional[list[str]] = None,
        sent: Optional[list[str]] = None,
        errors: Optional[list[str]] = None,
        message_body: str = "",
        ts: Optional[int] = None,
    ) -> int:
        eff_ts = int(ts) if ts and int(ts) > 1_600_000_000 else int(time.time())
        clean_id = str(device_id or "").strip() or "unknown"
        eff_type = "low_battery" if str(alert_type or "").strip().lower() == "low_battery" else "dry_soil"
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO alert_logs (
                    ts, device_id, friendly_name, zone, provider, status, is_test, alert_type,
                    moisture_pct, dry_alert_pct, voltage,
                    battery_pct, battery_alert_pct, battery_v,
                    recipients_json, sent_json, errors_json, message_body
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    eff_ts,
                    clean_id,
                    str(friendly_name or clean_id)[:120],
                    str(zone or "")[:80],
                    str(provider or "twilio")[:32],
                    str(status or "ok")[:24],
                    1 if is_test else 0,
                    eff_type,
                    float(moisture_pct) if moisture_pct is not None else None,
                    float(dry_alert_pct) if dry_alert_pct is not None else None,
                    float(voltage) if voltage is not None else None,
                    float(battery_pct) if battery_pct is not None else None,
                    float(battery_alert_pct) if battery_alert_pct is not None else None,
                    float(battery_v) if battery_v is not None else None,
                    json.dumps(list(recipients or [])),
                    json.dumps(list(sent or [])),
                    json.dumps(list(errors or [])),
                    str(message_body or "")[:2000],
                ),
            )
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def query_alert_logs(
        self,
        *,
        limit: int = 200,
        days: Optional[int] = None,
        device_id: Optional[str] = None,
    ) -> dict[str, Any]:
        eff_limit = max(1, min(1000, int(limit)))
        clauses: list[str] = []
        params: list[Any] = []
        if days is not None and int(days) > 0:
            cutoff = int(time.time() - int(days) * 86400)
            clauses.append("ts >= ?")
            params.append(cutoff)
        if device_id and str(device_id).strip():
            clauses.append("device_id = ?")
            params.append(str(device_id).strip())
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            total_count = int(
                self._conn.execute(
                    f"SELECT COUNT(*) FROM alert_logs {where_sql};",
                    params,
                ).fetchone()[0]
            )
            rows = self._conn.execute(
                f"""
                SELECT
                    id, ts, device_id, friendly_name, zone, provider, status, is_test,
                    alert_type, moisture_pct, dry_alert_pct, voltage,
                    battery_pct, battery_alert_pct, battery_v,
                    recipients_json, sent_json, errors_json, message_body
                FROM alert_logs
                {where_sql}
                ORDER BY ts DESC, id DESC
                LIMIT ?;
                """,
                [*params, eff_limit],
            ).fetchall()

        entries: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["is_test"] = bool(item.get("is_test"))
            item["alert_type"] = str(item.get("alert_type") or "dry_soil")
            for src_key, dst_key in (
                ("recipients_json", "recipients"),
                ("sent_json", "sent"),
                ("errors_json", "errors"),
            ):
                raw_val = item.pop(src_key, "[]")
                try:
                    parsed = json.loads(raw_val) if raw_val else []
                    item[dst_key] = parsed if isinstance(parsed, list) else []
                except Exception:
                    item[dst_key] = []
            entries.append(item)
        return {"entries": entries, "total_count": total_count}

    def prune_alert_logs(self, retention_days: int) -> int:
        cutoff = int(time.time() - max(1, int(retention_days)) * 86400)
        with self._lock:
            cur = self._conn.execute("DELETE FROM alert_logs WHERE ts < ?", (cutoff,))
            self._conn.commit()
            return int(cur.rowcount or 0)

    def clear_alert_logs(self) -> int:
        with self._lock:
            cur = self._conn.execute("DELETE FROM alert_logs;")
            self._conn.commit()
            return int(cur.rowcount or 0)

    def prune_old_readings(
        self,
        retention_days: int,
        alert_log_retention_days: Optional[int] = None,
    ) -> int:
        cutoff = int(time.time() - max(7, int(retention_days)) * 86400)
        with self._lock:
            cur1 = self._conn.execute("DELETE FROM readings WHERE ts < ?", (cutoff,))
            cur2 = self._conn.execute("DELETE FROM battery_readings WHERE ts < ?", (cutoff,))
            cur_sig = self._conn.execute("DELETE FROM signal_readings WHERE ts < ?", (cutoff,))
            cur_temp = self._conn.execute("DELETE FROM temperature_readings WHERE ts < ?", (cutoff,))
            cur3_count = 0
            if alert_log_retention_days is not None:
                alert_cutoff = int(time.time() - max(1, int(alert_log_retention_days)) * 86400)
                cur3 = self._conn.execute("DELETE FROM alert_logs WHERE ts < ?", (alert_cutoff,))
                cur3_count = int(cur3.rowcount or 0)
            self._conn.commit()
            return int((cur1.rowcount or 0) + (cur2.rowcount or 0) + (cur_sig.rowcount or 0) + (cur_temp.rowcount or 0) + cur3_count)

    def db_stats(self) -> dict[str, Any]:
        with self._lock:
            s_cnt = self._conn.execute("SELECT COUNT(*) FROM sensors").fetchone()[0]
            r_cnt = self._conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
            b_cnt = self._conn.execute("SELECT COUNT(*) FROM battery_readings").fetchone()[0]
            sig_cnt = self._conn.execute("SELECT COUNT(*) FROM signal_readings").fetchone()[0]
            t_cnt = self._conn.execute("SELECT COUNT(*) FROM temperature_readings").fetchone()[0]
            a_cnt = self._conn.execute("SELECT COUNT(*) FROM alert_logs").fetchone()[0]
            u_cnt = self._conn.execute("SELECT COUNT(*) FROM discovered_unregistered").fetchone()[0]
        try:
            size_kb = round(self.db_path.stat().st_size / 1024.0, 1)
        except OSError:
            size_kb = 0.0
        return {
            "sensors_count": int(s_cnt),
            "readings_count": int(r_cnt),
            "battery_readings_count": int(b_cnt),
            "signal_readings_count": int(sig_cnt),
            "temperature_readings_count": int(t_cnt),
            "alert_logs_count": int(a_cnt),
            "unregistered_count": int(u_cnt),
            "db_size_kb": size_kb,
            "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        }
