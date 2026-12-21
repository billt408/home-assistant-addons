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
                    last_dry_sms_ts INTEGER NOT NULL DEFAULT 0,
                    sms_cooldown_ts INTEGER NOT NULL DEFAULT 0,
                    sms_armed INTEGER NOT NULL DEFAULT 1,
                    last_rssi_dbm INTEGER,
                    last_rssi_ts INTEGER,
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
                CREATE TABLE IF NOT EXISTS discovered_unregistered (
                    device_id TEXT PRIMARY KEY,
                    chip TEXT,
                    last_voltage REAL,
                    last_level TEXT,
                    last_rssi_dbm INTEGER,
                    last_battery_pct REAL,
                    last_battery_v REAL,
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
                    moisture_pct REAL,
                    dry_alert_pct REAL,
                    voltage REAL,
                    recipients_json TEXT NOT NULL DEFAULT '[]',
                    sent_json TEXT NOT NULL DEFAULT '[]',
                    errors_json TEXT NOT NULL DEFAULT '[]',
                    message_body TEXT NOT NULL DEFAULT ''
                );
                """
            )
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
                    b.battery_v AS last_battery_v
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
        battery_pct: Optional[float] = None,
        battery_v: Optional[float] = None,
        topic: str = "",
        raw_payload: str = "",
    ) -> dict[str, Any]:
        clean_id = str(device_id or "").strip()
        eff_ts = int(ts) if ts and int(ts) > 1_600_000_000 else int(time.time())
        eff_bat_pct = clamp_battery_pct(battery_pct, battery_v)
        with self._lock:
            sensor = self._conn.execute(
                "SELECT * FROM sensors WHERE device_id = ?", (clean_id,)
            ).fetchone()
            if sensor is None:
                self._conn.execute(
                    """
                    INSERT INTO discovered_unregistered (
                        device_id, chip, last_voltage, last_level, last_rssi_dbm,
                        last_battery_pct, last_battery_v, topic, last_seen_ts, message_count
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                    ON CONFLICT(device_id) DO UPDATE SET
                        chip = excluded.chip,
                        last_voltage = COALESCE(excluded.last_voltage, discovered_unregistered.last_voltage),
                        last_level = excluded.last_level,
                        last_rssi_dbm = COALESCE(excluded.last_rssi_dbm, discovered_unregistered.last_rssi_dbm),
                        last_battery_pct = COALESCE(excluded.last_battery_pct, discovered_unregistered.last_battery_pct),
                        last_battery_v = COALESCE(excluded.last_battery_v, discovered_unregistered.last_battery_v),
                        topic = excluded.topic,
                        last_seen_ts = excluded.last_seen_ts,
                        message_count = discovered_unregistered.message_count + 1;
                    """,
                    (clean_id, chip, voltage, level, rssi_dbm, eff_bat_pct, battery_v, topic, eff_ts),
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
            if rssi_dbm is not None:
                self._conn.execute(
                    "UPDATE sensors SET last_rssi_dbm = ?, last_rssi_ts = ? WHERE device_id = ?;",
                    (int(rssi_dbm), eff_ts, clean_id),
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
            self._conn.commit()
            return {
                "registered": True,
                "device_id": clean_id,
                "friendly_name": sensor["friendly_name"],
                "zone": sensor["zone"],
                "chip": chip,
                "dry_v": float(sensor["dry_v"]),
                "wet_v": float(sensor["wet_v"]),
                "dry_alert_pct": float(sensor["dry_alert_pct"]),
                "active": bool(sensor["active"]),
                "last_dry_sms_ts": int(sensor["last_dry_sms_ts"] or 0),
                "sms_cooldown_ts": int(sensor["sms_cooldown_ts"] or 0),
                "sms_armed": bool(sensor["sms_armed"] if sensor["sms_armed"] is not None else 1),
                "ts": eff_ts,
                "voltage": voltage,
                "moisture_pct": pct,
                "level": eff_level,
                "rssi_dbm": rssi_dbm,
                "battery_pct": eff_bat_pct,
                "battery_v": battery_v,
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
        ts: Optional[int] = None,
        topic: str = "",
        raw_payload: str = "",
    ) -> dict[str, Any]:
        clean_id = str(device_id or "").strip()
        eff_ts = int(ts) if ts and int(ts) > 1_600_000_000 else int(time.time())
        eff_bat_pct = clamp_battery_pct(battery_pct, battery_v)
        if eff_bat_pct is None and battery_v is None:
            return {"registered": False, "device_id": clean_id, "ts": eff_ts, "recorded": False}
        with self._lock:
            sensor = self._conn.execute(
                "SELECT * FROM sensors WHERE device_id = ?", (clean_id,)
            ).fetchone()
            if sensor is None:
                self._conn.execute(
                    """
                    INSERT INTO discovered_unregistered (
                        device_id, chip, last_voltage, last_level, last_rssi_dbm,
                        last_battery_pct, last_battery_v, topic, last_seen_ts, message_count
                    ) VALUES (?, ?, NULL, 'battery', ?, ?, ?, ?, ?, 1)
                    ON CONFLICT(device_id) DO UPDATE SET
                        chip = excluded.chip,
                        last_rssi_dbm = COALESCE(excluded.last_rssi_dbm, discovered_unregistered.last_rssi_dbm),
                        last_battery_pct = COALESCE(excluded.last_battery_pct, discovered_unregistered.last_battery_pct),
                        last_battery_v = COALESCE(excluded.last_battery_v, discovered_unregistered.last_battery_v),
                        topic = excluded.topic,
                        last_seen_ts = excluded.last_seen_ts,
                        message_count = discovered_unregistered.message_count + 1;
                    """,
                    (clean_id, chip, rssi_dbm, eff_bat_pct, battery_v, topic, eff_ts),
                )
                self._conn.commit()
                return {"registered": False, "device_id": clean_id, "ts": eff_ts, "recorded": False}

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
            self._conn.commit()
            return {
                "registered": True,
                "device_id": clean_id,
                "ts": eff_ts,
                "battery_pct": eff_bat_pct,
                "battery_v": battery_v,
                "rssi_dbm": int(rssi_dbm) if rssi_dbm is not None else None,
                "recorded": True,
            }

    def ingest_signal_reading(
        self,
        *,
        device_id: str,
        rssi_dbm: Optional[int],
        chip: str = "XIAO ESP32-S3",
        source: str = "mqtt_signal",
        ts: Optional[int] = None,
        topic: str = "",
        raw_payload: str = "",
    ) -> dict[str, Any]:
        clean_id = str(device_id or "").strip()
        eff_ts = int(ts) if ts and int(ts) > 1_600_000_000 else int(time.time())
        if not clean_id or rssi_dbm is None:
            return {"registered": False, "device_id": clean_id, "ts": eff_ts, "recorded": False}
        eff_rssi = int(rssi_dbm)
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
                    ) VALUES (?, ?, NULL, 'signal', ?, ?, ?, 1)
                    ON CONFLICT(device_id) DO UPDATE SET
                        chip = excluded.chip,
                        last_rssi_dbm = excluded.last_rssi_dbm,
                        topic = excluded.topic,
                        last_seen_ts = excluded.last_seen_ts,
                        message_count = discovered_unregistered.message_count + 1;
                    """,
                    (clean_id, chip, eff_rssi, topic, eff_ts),
                )
                self._conn.commit()
                return {
                    "registered": False,
                    "device_id": clean_id,
                    "ts": eff_ts,
                    "rssi_dbm": eff_rssi,
                    "source": source,
                    "recorded": False,
                }

            self._conn.execute(
                "UPDATE sensors SET last_rssi_dbm = ?, last_rssi_ts = ? WHERE device_id = ?;",
                (eff_rssi, eff_ts, clean_id),
            )
            self._conn.commit()
            return {
                "registered": True,
                "device_id": clean_id,
                "ts": eff_ts,
                "rssi_dbm": eff_rssi,
                "source": source,
                "recorded": True,
            }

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
                        "SELECT COUNT(*) FROM readings WHERE device_id = ? AND ts >= ? AND ts <= ?;",
                        (dev_id, eff_start, eff_end),
                    ).fetchone()[0]
                )
                if total == 0:
                    out[dev_id] = []
                    continue
                if total <= limit:
                    rows = self._conn.execute(
                        """
                        SELECT ts, voltage, moisture_pct, level, rssi_dbm
                        FROM readings
                        WHERE device_id = ? AND ts >= ? AND ts <= ?
                        ORDER BY ts ASC, id ASC;
                        """,
                        (dev_id, eff_start, eff_end),
                    ).fetchall()
                else:
                    step = max(2, math.ceil((total - 1) / (limit - 1)))
                    rows = self._conn.execute(
                        """
                        SELECT ts, voltage, moisture_pct, level, rssi_dbm
                        FROM (
                            SELECT
                                ts, voltage, moisture_pct, level, rssi_dbm, id,
                                ROW_NUMBER() OVER (ORDER BY ts ASC, id ASC) AS rn
                            FROM readings
                            WHERE device_id = ? AND ts >= ? AND ts <= ?
                        )
                        WHERE rn = 1 OR rn = ? OR ((rn - 1) % ?) = 0
                        ORDER BY ts ASC, id ASC;
                        """,
                        (dev_id, eff_start, eff_end, total, step),
                    ).fetchall()
                out[dev_id] = [dict(r) for r in rows]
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

    def insert_alert_log(
        self,
        *,
        device_id: str,
        friendly_name: str = "",
        zone: str = "",
        provider: str,
        status: str,
        is_test: bool = False,
        moisture_pct: Optional[float] = None,
        dry_alert_pct: Optional[float] = None,
        voltage: Optional[float] = None,
        recipients: Optional[list[str]] = None,
        sent: Optional[list[str]] = None,
        errors: Optional[list[str]] = None,
        message_body: str = "",
        ts: Optional[int] = None,
    ) -> int:
        eff_ts = int(ts) if ts and int(ts) > 1_600_000_000 else int(time.time())
        clean_id = str(device_id or "").strip() or "unknown"
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO alert_logs (
                    ts, device_id, friendly_name, zone, provider, status, is_test,
                    moisture_pct, dry_alert_pct, voltage,
                    recipients_json, sent_json, errors_json, message_body
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    eff_ts,
                    clean_id,
                    str(friendly_name or clean_id)[:120],
                    str(zone or "")[:80],
                    str(provider or "twilio")[:32],
                    str(status or "ok")[:24],
                    1 if is_test else 0,
                    float(moisture_pct) if moisture_pct is not None else None,
                    float(dry_alert_pct) if dry_alert_pct is not None else None,
                    float(voltage) if voltage is not None else None,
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
                    moisture_pct, dry_alert_pct, voltage,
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

    def prune_old_readings(
        self,
        retention_days: int,
        alert_log_retention_days: Optional[int] = None,
    ) -> int:
        cutoff = int(time.time() - max(7, int(retention_days)) * 86400)
        with self._lock:
            cur1 = self._conn.execute("DELETE FROM readings WHERE ts < ?", (cutoff,))
            cur2 = self._conn.execute("DELETE FROM battery_readings WHERE ts < ?", (cutoff,))
            cur3_count = 0
            if alert_log_retention_days is not None:
                alert_cutoff = int(time.time() - max(1, int(alert_log_retention_days)) * 86400)
                cur3 = self._conn.execute("DELETE FROM alert_logs WHERE ts < ?", (alert_cutoff,))
                cur3_count = int(cur3.rowcount or 0)
            self._conn.commit()
            return int((cur1.rowcount or 0) + (cur2.rowcount or 0) + cur3_count)

    def db_stats(self) -> dict[str, Any]:
        with self._lock:
            s_cnt = self._conn.execute("SELECT COUNT(*) FROM sensors").fetchone()[0]
            r_cnt = self._conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
            b_cnt = self._conn.execute("SELECT COUNT(*) FROM battery_readings").fetchone()[0]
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
            "alert_logs_count": int(a_cnt),
            "unregistered_count": int(u_cnt),
            "db_size_kb": size_kb,
            "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        }
