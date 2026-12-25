"""Single-owner event-loop Coordinator for multi-sensor collection, analytics & watchdog.

Mirrors multiStreamRSI's MinuteCoordinator design:
- Single authoritative state owner updated cleanly by isolated async tasks.
- Dispatches batched CPU analytics to a ProcessPoolExecutor without blocking asyncio.
- Runs the StaleWatchdog check on configured sleep_minutes * multiplier + grace.
"""

from __future__ import annotations

import asyncio
from collections import deque
import hashlib
import ipaddress
import json
import logging
import math
import os
import posixpath
import re
import socket
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from typing import Any, Optional

import aiohttp

from lib.soilmonitor import config as _cfg
from lib.soilmonitor.analytics import compute_sensor_analytics_batch
from lib.soilmonitor.esphome_flasher import get_webserver_credentials
from lib.soilmonitor.storage import SoilStorage, normalize_sensor_mode

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*(?:\x07|\x1b\\)")


class AppLogRingHandler(logging.Handler):
    """Thread-safe bounded in-memory log ring buffer for Sensor Monitor App Log UI."""

    def __init__(self, maxlen: int = 1000):
        super().__init__(level=logging.INFO)
        self._lock = threading.Lock()
        self._seq = 0
        self._records: deque[dict[str, Any]] = deque(maxlen=max(100, int(maxlen)))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record) if self.formatter else record.getMessage()
            entry = {
                "id": 0,
                "ts": int(record.created or time.time()),
                "level": str(record.levelname or "INFO"),
                "logger": str(record.name or "root"),
                "message": str(msg)[:2000],
            }
            with self._lock:
                self._seq += 1
                entry["id"] = self._seq
                self._records.append(entry)
        except Exception:
            pass

    def install_on_root(self) -> None:
        root = logging.getLogger()
        if self not in root.handlers:
            self.setFormatter(logging.Formatter("%(message)s"))
            root.addHandler(self)

    def get_logs(
        self,
        *,
        limit: int = 300,
        level: str = "",
        device_id: str = "",
        q: str = "",
    ) -> list[dict[str, Any]]:
        eff_limit = max(1, min(1000, int(limit)))
        lvl_filter = str(level or "").strip().upper()
        dev_filter = str(device_id or "").strip().lower()
        q_filter = str(q or "").strip().lower()
        with self._lock:
            snapshot = list(self._records)

        out: list[dict[str, Any]] = []
        for item in reversed(snapshot):
            if lvl_filter and lvl_filter != "ALL":
                rec_lvl = item["level"].upper()
                if lvl_filter == "WARNING":
                    if rec_lvl not in ("WARNING", "ERROR", "CRITICAL"):
                        continue
                elif lvl_filter == "ERROR":
                    if rec_lvl not in ("ERROR", "CRITICAL"):
                        continue
                elif rec_lvl != lvl_filter:
                    continue
            msg_low = item["message"].lower()
            if dev_filter and dev_filter not in msg_low:
                continue
            if q_filter and q_filter not in msg_low and q_filter not in item["level"].lower():
                continue
            out.append(item)
            if len(out) >= eff_limit:
                break
        out.reverse()
        return out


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
        self.sms_worker: Any = None
        self.mqtt_worker: Any = None
        self.app_log_handler = AppLogRingHandler(maxlen=1000)
        self._rssi_waiters: dict[str, list[asyncio.Future[dict[str, Any]]]] = {}
        self._reading_waiters: dict[str, list[asyncio.Future[dict[str, Any]]]] = {}
        self._wake_waiters: dict[str, list[asyncio.Future[dict[str, Any]]]] = {}
        self._device_debug_logs: dict[str, deque[dict[str, Any]]] = {}
        self._last_activity_ts: dict[str, int] = {}
        self._ingest_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=2048)
        self._last_net_probe_ts: float = 0.0

    def attach_sms_worker(self, sms_worker: Any) -> None:
        self.sms_worker = sms_worker

    def attach_mqtt_worker(self, mqtt_worker: Any) -> None:
        self.mqtt_worker = mqtt_worker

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
                        payload = dict(msg)
                        kind = payload.pop("kind", "moisture")
                        if kind == "battery":
                            res = self.storage.ingest_battery_reading(**payload)
                            res["kind"] = "battery"
                        elif kind == "signal":
                            res = self.storage.ingest_signal_reading(**payload)
                            res["kind"] = "signal"
                        elif kind == "temperature":
                            res = self.storage.ingest_temperature_reading(**payload)
                            res["kind"] = "temperature"
                        else:
                            res = self.storage.ingest_reading(**payload)
                            res["kind"] = "moisture"
                        results.append(res)
                    return results

                outcomes = await asyncio.to_thread(_write_batch)
                for res in outcomes:
                    self.messages_ingested += 1
                    self.last_mqtt_ingest_ts = max(self.last_mqtt_ingest_ts or 0, int(res.get("ts") or 0))
                    dev_id = res.get("device_id")
                    if dev_id:
                        self.notify_device_activity(
                            dev_id,
                            kind=str(res.get("kind") or "telemetry"),
                            meta=res,
                        )
                    if dev_id and res.get("rssi_dbm") is not None:
                        waiters = self._rssi_waiters.get(dev_id)
                        if waiters:
                            reply = {
                                "device_id": dev_id,
                                "rssi_dbm": int(res["rssi_dbm"]),
                                "ts": int(res.get("ts") or int(time.time())),
                                "source": str(res.get("source") or res.get("kind") or "mqtt"),
                            }
                            for fut in waiters:
                                if not fut.done():
                                    fut.set_result(reply)
                    if dev_id and res.get("kind") in ("moisture", "battery", "temperature"):
                        r_waiters = self._reading_waiters.get(dev_id)
                        if r_waiters:
                            for fut in r_waiters:
                                if not fut.done():
                                    fut.set_result(dict(res))
                    if self.sms_worker is not None:
                        if res.get("kind") not in ("battery", "signal", "temperature"):
                            try:
                                await self.sms_worker.evaluate_reading(res)
                            except Exception as sms_exc:
                                logging.warning("SMS_EVALUATE_ERROR detail=%s", sms_exc)
                        if res.get("kind") in ("moisture", "battery") and res.get("battery_pct") is not None:
                            try:
                                await self.sms_worker.evaluate_battery_reading(res)
                            except Exception as bat_exc:
                                logging.warning("BATTERY_SMS_EVALUATE_ERROR detail=%s", bat_exc)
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
                    pruned = await asyncio.to_thread(
                        self.storage.prune_old_readings,
                        _cfg.RETENTION_DAYS,
                        _cfg.SMS_ALERT_LOG_RETENTION_DAYS,
                    )
                    if pruned > 0:
                        logging.info(
                            "SQLITE_RETENTION_PRUNED rows=%d reading_days=%d alert_log_days=%d",
                            pruned,
                            _cfg.RETENTION_DAYS,
                            _cfg.SMS_ALERT_LOG_RETENTION_DAYS,
                        )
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

    @staticmethod
    def _lookup_lan_ipv4(host: str) -> Optional[str]:
        try:
            infos = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
            for _fam, _type, _proto, _canon, sockaddr in infos:
                ip_str = str(sockaddr[0])
                ip_obj = ipaddress.ip_address(ip_str)
                if not (ip_obj.is_loopback or ip_obj.is_unspecified or ip_obj.is_multicast):
                    return ip_str
        except Exception:
            return None
        return None

    async def _probe_missing_network_info(self) -> None:
        """Best-effort non-blocking mDNS (.local) fallback when older firmware lacks ip_address in MQTT JSON."""
        sensors = await asyncio.to_thread(self.storage.list_sensors, False)
        unreg = await asyncio.to_thread(self.storage.list_unregistered)
        targets: list[tuple[str, Optional[str], Optional[str], bool]] = [
            (s["device_id"], s.get("ip_address"), s.get("node_name"), False)
            for s in sensors
        ] + [
            (u["device_id"], u.get("ip_address"), u.get("node_name"), True)
            for u in unreg
        ]
        for dev_id, cur_ip, cur_nn, is_unreg in targets:
            if cur_ip and cur_nn:
                continue
            raw_base = (cur_nn or dev_id or "").strip()
            candidates: list[str] = []
            for base in (raw_base, dev_id, dev_id.replace("_", "-")):
                clean = base.strip().rstrip(".")
                if not clean:
                    continue
                if clean.endswith(".local"):
                    if clean not in candidates:
                        candidates.append(clean)
                else:
                    local_name = f"{clean}.local"
                    if local_name not in candidates:
                        candidates.append(local_name)
                    if clean not in candidates:
                        candidates.append(clean)
            resolved_ip: Optional[str] = None
            resolved_host: Optional[str] = None
            for cand in candidates:
                try:
                    ip = await asyncio.wait_for(
                        asyncio.to_thread(self._lookup_lan_ipv4, cand),
                        timeout=0.6,
                    )
                except Exception:
                    ip = None
                if ip:
                    resolved_ip = ip
                    resolved_host = cand.removesuffix(".local")
                    break
            if resolved_ip:
                await asyncio.to_thread(
                    self.storage.update_sensor_network_info,
                    dev_id,
                    ip_address=resolved_ip,
                    node_name=resolved_host or dev_id,
                    unregistered=is_unreg,
                )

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
                now_mono = time.monotonic()
                if now_mono - self._last_net_probe_ts >= 60.0:
                    self._last_net_probe_ts = now_mono
                    await self._probe_missing_network_info()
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
        cooldown_s = max(900, int(round(float(_cfg.SMS_COOLDOWN_HOURS) * 3600.0)))
        bat_cooldown_s = max(900, int(round(float(_cfg.SMS_BATTERY_COOLDOWN_HOURS) * 3600.0)))
        enriched_sensors: list[dict[str, Any]] = []
        for s in sensors:
            dev_id = s["device_id"]
            last_ts = s.get("last_ts")
            sleep_s = max(60, int(s.get("sleep_minutes") or 30) * 60)
            max_age_s = sleep_s * float(_cfg.STALE_MULTIPLIER) + float(_cfg.STALE_GRACE_SECONDS)
            is_stale = bool(s.get("active")) and (last_ts is None or (now_ts - int(last_ts)) > max_age_s)
            last_sms_ts = int(s.get("last_dry_sms_ts") or 0)
            raw_cooldown_ts = s.get("sms_cooldown_ts")
            cooldown_ts = int(raw_cooldown_ts) if raw_cooldown_ts is not None else last_sms_ts
            sms_armed = bool(s.get("sms_armed") if s.get("sms_armed") is not None else 1)
            if cooldown_ts <= 0:
                cooldown_left_s = 0
            else:
                cooldown_left_s = max(0, (cooldown_ts + cooldown_s) - now_ts)
            last_bat_sms_ts = int(s.get("last_battery_sms_ts") or 0)
            raw_bat_cooldown_ts = s.get("battery_sms_cooldown_ts")
            bat_cooldown_ts = int(raw_bat_cooldown_ts) if raw_bat_cooldown_ts is not None else last_bat_sms_ts
            bat_sms_armed = bool(s.get("battery_sms_armed") if s.get("battery_sms_armed") is not None else 1)
            if bat_cooldown_ts <= 0:
                bat_cooldown_left_s = 0
            else:
                bat_cooldown_left_s = max(0, (bat_cooldown_ts + bat_cooldown_s) - now_ts)
            last_rssi_ts = s.get("last_rssi_ts") or (last_ts if s.get("last_rssi_dbm") is not None else None)
            row = dict(s)
            row["active"] = bool(s.get("active"))
            row["is_stale"] = is_stale
            row["sensor_mode"] = str(s.get("sensor_mode") or "auto")
            row["moisture_sensor_present"] = bool(s.get("moisture_sensor_present", True))
            row["diag_reason"] = str(s.get("diag_reason") or "")
            eff_lvl = str(s.get("last_level") or "").strip().lower()
            if eff_lvl == "no_sensor" or not row["moisture_sensor_present"]:
                row["last_level"] = "no_sensor"
                row["state_label"] = "No moisture sensor"
            elif is_stale:
                row["state_label"] = "STALE"
            elif eff_lvl:
                row["state_label"] = eff_lvl.upper()
            else:
                row["state_label"] = "WAIT"
            last_temp_ts = s.get("last_temp_ts")
            row["age_seconds"] = (now_ts - int(last_ts)) if last_ts else None
            row["last_rssi_ts"] = int(last_rssi_ts) if last_rssi_ts else None
            row["last_rssi_age_seconds"] = (now_ts - int(last_rssi_ts)) if last_rssi_ts else None
            row["last_temp_ts"] = int(last_temp_ts) if last_temp_ts else None
            row["last_temp_age_seconds"] = (now_ts - int(last_temp_ts)) if last_temp_ts else None
            row["last_dry_sms_ts"] = last_sms_ts if last_sms_ts > 0 else None
            row["sms_cooldown_ts"] = cooldown_ts if cooldown_ts > 0 else None
            row["sms_armed"] = sms_armed
            row["sms_cooldown_remaining_s"] = cooldown_left_s
            row["battery_alert_pct"] = float(s.get("battery_alert_pct") if s.get("battery_alert_pct") is not None else 20.0)
            row["last_battery_sms_ts"] = last_bat_sms_ts if last_bat_sms_ts > 0 else None
            row["battery_sms_cooldown_ts"] = bat_cooldown_ts if bat_cooldown_ts > 0 else None
            row["battery_sms_armed"] = bat_sms_armed
            row["battery_sms_cooldown_remaining_s"] = bat_cooldown_left_s
            row["ip_address"] = str(s.get("ip_address") or "").strip() or None
            row["node_name"] = str(s.get("node_name") or "").strip() or None
            row["firmware_version"] = str(s.get("firmware_version") or "").strip() or None
            row["keep_awake"] = bool(s.get("keep_awake"))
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
            "sms_alerts": self.sms_worker.status_snapshot() if self.sms_worker is not None else None,
            "db_stats": db_stats,
            "sensors": enriched_sensors,
            "unregistered": unregistered,
        }

    @staticmethod
    def _mqtt_target_ids(sensor: dict[str, Any], clean_id: str) -> list[str]:
        targets = [clean_id]
        nn = str(sensor.get("node_name") or "").strip()
        if nn and nn.lower() != clean_id.lower() and nn not in targets:
            targets.append(nn)
        return targets

    async def resolve_mqtt_device_id(self, candidate: str) -> str:
        clean = str(candidate or "").strip()
        if not clean:
            return ""
        resolved = await asyncio.to_thread(self.storage.resolve_registered_device_id, clean)
        return resolved or clean

    @staticmethod
    def _parse_http_rssi_json(raw_bytes: bytes) -> Optional[int]:
        text = raw_bytes.decode("utf-8", errors="replace").strip()
        if not text:
            return None
        try:
            data = json.loads(text)
        except Exception:
            data = None
        candidates: list[object] = []
        if isinstance(data, dict):
            candidates.extend([data.get("value"), data.get("state")])
        elif isinstance(data, (int, float)):
            candidates.append(data)
        candidates.append(text)
        for cand in candidates:
            if cand is None or isinstance(cand, bool):
                continue
            if isinstance(cand, (int, float)):
                val = float(cand)
                if math.isfinite(val) and -125.0 <= val <= 0.0:
                    return int(round(val))
                continue
            m = re.search(r"(-?\d{2,3}(?:\.\d+)?)\s*(?:dBm)?", str(cand), re.IGNORECASE)
            if m:
                try:
                    val = float(m.group(1))
                    if math.isfinite(val) and -125.0 <= val <= 0.0:
                        return int(round(val))
                except ValueError:
                    continue
        return None

    async def _fetch_node_http_rssi(
        self,
        sensor: dict[str, Any],
        *,
        record_no_sensor_heartbeat: bool = False,
    ) -> Optional[dict[str, Any]]:
        clean_id = str(sensor.get("device_id") or "").strip()
        if not clean_id:
            return None
        ip = await self.resolve_safe_node_ip(sensor)
        if not ip or not await self._tcp_port80_open(ip, timeout_s=1.2):
            return None

        rssi_val: Optional[int] = None
        matched_path: Optional[str] = None
        for subpath in (
            "/sensor/wifi_signal",
            "/sensor/wifi_rssi_dbm",
            "/sensor/wi-fi_signal",
            "/sensor/rssi",
        ):
            try:
                status, _headers, raw, _used_ip = await self.request_node_http(
                    sensor, subpath=subpath, method="GET", timeout_s=2.2
                )
            except Exception:
                continue
            if 200 <= status < 300:
                parsed = self._parse_http_rssi_json(raw)
                if parsed is not None:
                    rssi_val = parsed
                    matched_path = subpath
                    break

        now_ts = int(time.time())
        if rssi_val is None:
            self.notify_device_activity(clean_id, kind="http_probe", meta={"ip_address": ip})
            return {
                "online": True,
                "rssi_dbm": None,
                "ts": now_ts,
                "ip_address": ip,
                "source": "http_probe",
            }

        chip = str(sensor.get("chip") or "XIAO ESP32-S3")
        nn = str(sensor.get("node_name") or "").strip() or None
        fw = str(sensor.get("firmware_version") or "").strip() or None
        mode = normalize_sensor_mode(sensor.get("sensor_mode"))

        if record_no_sensor_heartbeat and mode == "none":
            hb = await asyncio.to_thread(
                self.storage.ingest_reading,
                device_id=clean_id,
                chip=chip,
                voltage=None,
                level="no_sensor",
                source="http_web",
                rssi_dbm=rssi_val,
                ts=now_ts,
                sensor_present=False,
                diag_reason="http_web_check",
                ip_address=ip,
                node_name=nn,
                firmware_version=fw,
            )
            self.notify_device_activity(clean_id, kind="http_web", meta=hb)
            return {
                "online": True,
                "rssi_dbm": rssi_val,
                "ts": int(hb.get("ts") or now_ts),
                "ip_address": ip,
                "source": "http_web",
                "path": matched_path,
                "reading": hb,
            }

        sig = await asyncio.to_thread(
            self.storage.ingest_signal_reading,
            device_id=clean_id,
            rssi_dbm=rssi_val,
            chip=chip,
            source="http_web",
            ip_address=ip,
            node_name=nn,
            firmware_version=fw,
            ts=now_ts,
        )
        self.notify_device_activity(clean_id, kind="http_rssi", meta=sig)
        return {
            "online": True,
            "rssi_dbm": rssi_val,
            "ts": int(sig.get("ts") or now_ts),
            "ip_address": ip,
            "source": "http_web",
            "path": matched_path,
        }

    async def request_sensor_rssi(self, device_id: str, timeout_s: float = 4.5) -> dict[str, Any]:
        clean_id = str(device_id or "").strip()
        sensor = await asyncio.to_thread(self.storage.get_sensor, clean_id)
        if sensor is None:
            raise KeyError("Sensor not found.")

        mqtt_ready = self.mqtt_worker is not None and bool(self.connected.get("MQTT_INGESTOR"))
        if not mqtt_ready:
            http_res = await self._fetch_node_http_rssi(sensor, record_no_sensor_heartbeat=True)
            if http_res and http_res.get("rssi_dbm") is not None:
                return {
                    "status": "ok",
                    "immediate": True,
                    "device_id": clean_id,
                    "rssi_dbm": http_res["rssi_dbm"],
                    "ts": http_res["ts"],
                    "ip_address": http_res.get("ip_address"),
                    "source": "http_web",
                }
            if http_res and http_res.get("online"):
                ip = http_res.get("ip_address") or sensor.get("ip_address") or clean_id
                return {
                    "status": "http_online_no_signal",
                    "immediate": False,
                    "online": True,
                    "device_id": clean_id,
                    "ip_address": ip,
                    "message": (
                        f"{clean_id} is reachable on http://{ip}:80, but MQTT is disconnected and no HTTP "
                        "/sensor/wifi_signal endpoint responded."
                    ),
                }
            return {
                "status": "error",
                "immediate": False,
                "device_id": clean_id,
                "message": "MQTT broker is disconnected and node HTTP port 80 is unreachable.",
            }

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._rssi_waiters.setdefault(clean_id, []).append(fut)
        targets = self._mqtt_target_ids(sensor, clean_id)
        req_topic = f"{_cfg.MQTT_TOPIC_PREFIX}/{clean_id}/rssi_request"
        try:
            any_published = False
            for t_id in targets:
                t_topic = f"{_cfg.MQTT_TOPIC_PREFIX}/{t_id}/rssi_request"
                t_payload = json.dumps(
                    {"device_id": t_id, "command": "rssi_request", "ts": int(time.time())}
                )
                if await self.mqtt_worker.publish_message(t_topic, t_payload, retain=False):
                    any_published = True
            if not any_published:
                http_res = await self._fetch_node_http_rssi(sensor, record_no_sensor_heartbeat=True)
                if http_res and http_res.get("rssi_dbm") is not None:
                    return {
                        "status": "ok",
                        "immediate": True,
                        "device_id": clean_id,
                        "rssi_dbm": http_res["rssi_dbm"],
                        "ts": http_res["ts"],
                        "ip_address": http_res.get("ip_address"),
                        "source": "http_web",
                    }
                return {
                    "status": "error",
                    "immediate": False,
                    "device_id": clean_id,
                    "message": f"Failed to publish MQTT signal request to {req_topic}.",
                }
            reply = await asyncio.wait_for(fut, timeout=timeout_s)
            logging.info(
                "ON_DEMAND_RSSI_REPLY device=%s rssi_dbm=%s source=%s",
                clean_id,
                reply.get("rssi_dbm"),
                reply.get("source"),
            )
            return {
                "status": "ok",
                "immediate": True,
                "device_id": clean_id,
                "rssi_dbm": reply["rssi_dbm"],
                "ts": reply["ts"],
                "source": reply.get("source", "on_demand"),
            }
        except asyncio.TimeoutError:
            http_res = await self._fetch_node_http_rssi(sensor, record_no_sensor_heartbeat=True)
            if http_res and http_res.get("rssi_dbm") is not None:
                logging.info(
                    "HTTP_FALLBACK_RSSI_REPLY device=%s ip=%s rssi_dbm=%s path=%s",
                    clean_id,
                    http_res.get("ip_address"),
                    http_res["rssi_dbm"],
                    http_res.get("path"),
                )
                return {
                    "status": "ok",
                    "immediate": True,
                    "device_id": clean_id,
                    "rssi_dbm": http_res["rssi_dbm"],
                    "ts": http_res["ts"],
                    "ip_address": http_res.get("ip_address"),
                    "source": "http_web",
                }
            if http_res and http_res.get("online"):
                ip = http_res.get("ip_address") or sensor.get("ip_address") or clean_id
                return {
                    "status": "http_online_no_signal",
                    "immediate": False,
                    "online": True,
                    "device_id": clean_id,
                    "ip_address": ip,
                    "message": (
                        f"{clean_id} is online at http://{ip}:80 (not sleeping), but did not answer "
                        f"MQTT {req_topic} and has no HTTP /sensor/wifi_signal endpoint yet. "
                        "Merge & flash the latest firmware template and verify MQTT secrets in secrets.yaml."
                    ),
                }
            sensors = await asyncio.to_thread(self.storage.list_sensors, True)
            matched = next((x for x in sensors if x["device_id"] == clean_id), None)
            last_contact = (
                matched.get("last_ts")
                or matched.get("last_rssi_ts")
                or self._last_activity_ts.get(clean_id)
            ) if matched else self._last_activity_ts.get(clean_id)
            sleep_m = int(sensor.get("sleep_minutes") or 30)
            est_wake = (int(last_contact) + sleep_m * 60) if last_contact else None
            return {
                "status": "timeout",
                "immediate": False,
                "device_id": clean_id,
                "sleep_minutes": sleep_m,
                "last_contact_ts": int(last_contact) if last_contact else None,
                "estimated_next_wake_ts": est_wake,
                "last_rssi_dbm": matched.get("last_rssi_dbm") if matched else None,
                "last_rssi_ts": matched.get("last_rssi_ts") if matched else None,
                "message": (
                    f"Request sent to {req_topic}, no reply within {timeout_s:.1f}s "
                    f"(node may be in deep sleep — waiting for wake)."
                ),
            }
        finally:
            waiters = self._rssi_waiters.get(clean_id)
            if waiters:
                if fut in waiters:
                    waiters.remove(fut)
                if not waiters:
                    self._rssi_waiters.pop(clean_id, None)

    def get_app_logs(
        self,
        *,
        limit: int = 300,
        level: str = "",
        device_id: str = "",
        q: str = "",
    ) -> list[dict[str, Any]]:
        return self.app_log_handler.get_logs(limit=limit, level=level, device_id=device_id, q=q)

    def record_device_debug_log(self, device_id: str, raw_line: str) -> None:
        clean_id = str(device_id or "").strip()
        if not clean_id:
            return
        cleaned = _ANSI_RE.sub("", str(raw_line or "")).strip("\r\n")
        if not cleaned:
            return
        now_ts = int(time.time())
        buf = self._device_debug_logs.get(clean_id)
        if buf is None:
            buf = deque(maxlen=250)
            self._device_debug_logs[clean_id] = buf
        for line in cleaned.splitlines():
            line_str = line.strip("\r\n")
            if not line_str:
                continue
            buf.append({"ts": now_ts, "line": line_str[:1200], "source": "mqtt_debug"})
        self.notify_device_activity(clean_id, kind="debug", meta={"line": cleaned[:200]})

    def get_cached_device_logs(self, device_id: str) -> list[dict[str, Any]]:
        clean_id = str(device_id or "").strip()
        buf = self._device_debug_logs.get(clean_id)
        return list(buf) if buf is not None else []

    def notify_device_activity(self, device_id: str, *, kind: str = "telemetry", meta: Optional[dict[str, Any]] = None) -> None:
        clean_id = str(device_id or "").strip()
        if not clean_id:
            return
        now_ts = int(time.time())
        self._last_activity_ts[clean_id] = now_ts
        waiters = self._wake_waiters.get(clean_id)
        if waiters:
            info = {"device_id": clean_id, "kind": kind, "ts": now_ts, "meta": meta or {}}
            for fut in waiters:
                if not fut.done():
                    fut.set_result(info)

    @staticmethod
    def _validate_safe_lan_ip(raw_ip: Optional[str]) -> Optional[str]:
        if not raw_ip:
            return None
        try:
            ip_obj = ipaddress.ip_address(str(raw_ip).strip())
        except ValueError:
            return None
        if ip_obj.is_loopback or ip_obj.is_unspecified or ip_obj.is_multicast or ip_obj.is_link_local:
            return None
        return str(ip_obj)

    async def resolve_safe_node_ip(self, sensor: dict[str, Any]) -> Optional[str]:
        ip = self._validate_safe_lan_ip(sensor.get("ip_address"))
        if ip:
            return ip
        dev_id = str(sensor.get("device_id") or "").strip()
        nn = str(sensor.get("node_name") or dev_id or "").strip().rstrip(".")
        candidates: list[str] = []
        for base in (nn, dev_id, dev_id.replace("_", "-")):
            clean = str(base or "").strip().rstrip(".")
            if not clean:
                continue
            cand = clean if clean.endswith(".local") else f"{clean}.local"
            if cand not in candidates:
                candidates.append(cand)
        for cand in candidates:
            try:
                found = await asyncio.wait_for(asyncio.to_thread(self._lookup_lan_ipv4, cand), timeout=0.8)
            except Exception:
                found = None
            safe_ip = self._validate_safe_lan_ip(found)
            if safe_ip:
                await asyncio.to_thread(
                    self.storage.update_sensor_network_info,
                    dev_id,
                    ip_address=safe_ip,
                    node_name=cand.removesuffix(".local"),
                    unregistered=False,
                )
                return safe_ip
        return None

    async def _tcp_port80_open(self, ip: str, timeout_s: float = 1.2) -> bool:
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(ip, 80), timeout=timeout_s)
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            _ = reader
            return True
        except Exception:
            return False

    @staticmethod
    def _build_digest_header(www_auth: str, method: str, uri_path: str, username: str, password: str) -> Optional[str]:
        if not www_auth.lower().startswith("digest "):
            return None
        params: dict[str, str] = {}
        for m in re.finditer(r'([a-zA-Z0-9_-]+)\s*=\s*(?:"([^"]*)"|([^,\s]+))', www_auth[7:]):
            params[m.group(1).lower()] = m.group(2) if m.group(2) is not None else (m.group(3) or "")
        realm = params.get("realm", "")
        nonce = params.get("nonce", "")
        qop = params.get("qop", "")
        if not nonce:
            return None
        algo = params.get("algorithm", "MD5").upper()
        hash_fn = hashlib.sha256 if "SHA-256" in algo else hashlib.md5

        def _h(val: str) -> str:
            return hash_fn(val.encode("utf-8")).hexdigest()

        ha1 = _h(f"{username}:{realm}:{password}")
        ha2 = _h(f"{method.upper()}:{uri_path}")
        cnonce = os.urandom(8).hex()
        nc = "00000001"
        if qop:
            qop_val = "auth" if "auth" in qop else qop.split(",")[0].strip()
            resp = _h(f"{ha1}:{nonce}:{nc}:{cnonce}:{qop_val}:{ha2}")
            parts = [
                f'username="{username}"',
                f'realm="{realm}"',
                f'nonce="{nonce}"',
                f'uri="{uri_path}"',
                f'qop={qop_val}',
                f'nc={nc}',
                f'cnonce="{cnonce}"',
                f'response="{resp}"',
            ]
        else:
            resp = _h(f"{ha1}:{nonce}:{ha2}")
            parts = [
                f'username="{username}"',
                f'realm="{realm}"',
                f'nonce="{nonce}"',
                f'uri="{uri_path}"',
                f'response="{resp}"',
            ]
        if params.get("opaque"):
            parts.append(f'opaque="{params["opaque"]}"')
        return "Digest " + ", ".join(parts)

    @staticmethod
    def sanitize_web_subpath(raw_subpath: str) -> str:
        clean = str(raw_subpath or "").strip()
        if not clean:
            return "/"
        if "://" in clean or "@" in clean or "\\" in clean:
            raise ValueError("Invalid proxy subpath.")
        norm = posixpath.normpath("/" + clean.lstrip("/"))
        if norm.startswith("/.."):
            raise ValueError("Invalid proxy subpath.")
        if clean.endswith("/") and not norm.endswith("/"):
            norm += "/"
        return norm

    async def request_node_http(
        self,
        sensor: dict[str, Any],
        *,
        subpath: str = "/",
        method: str = "GET",
        query_string: str = "",
        body: Optional[bytes] = None,
        timeout_s: float = 3.5,
    ) -> tuple[int, dict[str, str], bytes, str]:
        ip = await self.resolve_safe_node_ip(sensor)
        if not ip:
            raise ConnectionError("Node IP address is unknown or unreachable.")
        safe_path = self.sanitize_web_subpath(subpath)
        target_uri = f"{safe_path}?{query_string}" if query_string else safe_path
        url = f"http://{ip}{target_uri}"
        user, pw = await asyncio.to_thread(get_webserver_credentials)
        timeout = aiohttp.ClientTimeout(total=timeout_s, connect=min(2.0, timeout_s))
        async with aiohttp.ClientSession(timeout=timeout) as session:
            auth_obj = aiohttp.BasicAuth(user, pw) if (user or pw) else None
            async with session.request(
                method.upper(),
                url,
                auth=auth_obj,
                data=body,
                allow_redirects=False,
            ) as resp:
                if resp.status == 401:
                    www_auth = resp.headers.get("WWW-Authenticate", "")
                    digest = self._build_digest_header(www_auth, method, target_uri, user, pw)
                    if digest:
                        async with session.request(
                            method.upper(),
                            url,
                            headers={"Authorization": digest},
                            data=body,
                            allow_redirects=False,
                        ) as resp2:
                            raw2 = await resp2.read()
                            return resp2.status, dict(resp2.headers), raw2, ip
                raw = await resp.read()
                return resp.status, dict(resp.headers), raw, ip

    def _build_sleep_meta(self, sensor: Optional[dict[str, Any]], device_id: str) -> dict[str, Any]:
        sleep_m = int((sensor or {}).get("sleep_minutes") or 30)
        last_ts = (sensor or {}).get("last_ts") or (sensor or {}).get("last_rssi_ts")
        mem_ts = self._last_activity_ts.get(device_id)
        candidates = [int(t) for t in (last_ts, mem_ts) if t]
        last_contact_ts = max(candidates) if candidates else None
        est_next_wake = (last_contact_ts + sleep_m * 60) if last_contact_ts else None
        return {
            "sleep_minutes": sleep_m,
            "last_contact_ts": last_contact_ts,
            "estimated_next_wake_ts": est_next_wake,
        }

    async def probe_sensor_online(self, device_id: str, *, since_ts: int = 0) -> dict[str, Any]:
        clean_id = str(device_id or "").strip()
        sensors = await asyncio.to_thread(self.storage.list_sensors, True)
        matched = next((s for s in sensors if s["device_id"] == clean_id), None)
        if matched is None:
            raise KeyError("Sensor not found.")
        meta = self._build_sleep_meta(matched, clean_id)
        now_ts = int(time.time())
        recent_mem = self._last_activity_ts.get(clean_id, 0)
        recent_db = int(matched.get("last_ts") or 0)
        if since_ts > 0 and (recent_mem > since_ts or recent_db > since_ts):
            return {
                "online": True,
                "via": "mqtt",
                "device_id": clean_id,
                "ip_address": matched.get("ip_address"),
                "keep_awake": bool(matched.get("keep_awake")),
                **meta,
            }
        ip = await self.resolve_safe_node_ip(matched)
        if ip and await self._tcp_port80_open(ip, timeout_s=1.2):
            self.notify_device_activity(clean_id, kind="http_probe")
            return {
                "online": True,
                "via": "http",
                "device_id": clean_id,
                "ip_address": ip,
                "keep_awake": bool(matched.get("keep_awake")),
                **meta,
            }
        recent_threshold = max(since_ts, now_ts - 15)
        if recent_mem > recent_threshold:
            return {
                "online": True,
                "via": "mqtt_recent",
                "device_id": clean_id,
                "ip_address": ip or matched.get("ip_address"),
                "keep_awake": bool(matched.get("keep_awake")),
                **meta,
            }
        return {
            "online": False,
            "via": None,
            "device_id": clean_id,
            "ip_address": ip or matched.get("ip_address"),
            "keep_awake": bool(matched.get("keep_awake")),
            **meta,
        }

    async def set_keep_awake(self, device_id: str, keep_awake: bool) -> dict[str, Any]:
        clean_id = str(device_id or "").strip()
        sensor = await asyncio.to_thread(self.storage.get_sensor, clean_id)
        if sensor is None:
            raise KeyError("Sensor not found.")
        updated = await asyncio.to_thread(self.storage.set_sensor_keep_awake, clean_id, bool(keep_awake))
        topic = f"{_cfg.MQTT_TOPIC_PREFIX}/{clean_id}/deep_sleep"
        payload = "OFF" if keep_awake else "ON"
        published = False
        if self.mqtt_worker is not None and self.connected.get("MQTT_INGESTOR"):
            published = await self.mqtt_worker.publish_message(topic, payload, retain=True)
        logging.info(
            "KEEP_AWAKE_SET device=%s keep_awake=%s mqtt_topic=%s payload=%s published=%s",
            clean_id,
            bool(keep_awake),
            topic,
            payload,
            published,
        )
        return {
            "status": "ok",
            "device_id": clean_id,
            "keep_awake": bool(keep_awake),
            "topic": topic,
            "payload": payload,
            "mqtt_published": published,
            "sensor": updated,
        }

    async def send_sleep_now(self, device_id: str) -> dict[str, Any]:
        clean_id = str(device_id or "").strip()
        probe = await self.probe_sensor_online(clean_id)
        await asyncio.to_thread(self.storage.set_sensor_keep_awake, clean_id, False)
        deep_sleep_topic = f"{_cfg.MQTT_TOPIC_PREFIX}/{clean_id}/deep_sleep"
        sleep_now_topic = f"{_cfg.MQTT_TOPIC_PREFIX}/{clean_id}/sleep_now"
        published = False
        if self.mqtt_worker is not None and self.connected.get("MQTT_INGESTOR"):
            await self.mqtt_worker.publish_message(deep_sleep_topic, "ON", retain=True)
            published = await self.mqtt_worker.publish_message(sleep_now_topic, "ON", retain=False)
        logging.info(
            "SLEEP_NOW_SENT device=%s online=%s published=%s",
            clean_id,
            probe["online"],
            published,
        )
        if not probe["online"]:
            return {
                "status": "already_sleeping",
                "device_id": clean_id,
                "keep_awake": False,
                "mqtt_published": published,
                "message": "Node is currently asleep/offline. Keep Awake was cleared (deep_sleep=ON retained) so it continues normal sleep cycles.",
                **probe,
            }
        return {
            "status": "ok",
            "device_id": clean_id,
            "keep_awake": False,
            "mqtt_published": published,
            "message": f"Sent sleep_now=ON to {clean_id}; node is entering deep sleep.",
        }

    async def request_sensor_read_now(self, device_id: str, timeout_s: float = 4.5) -> dict[str, Any]:
        clean_id = str(device_id or "").strip()
        sensors = await asyncio.to_thread(self.storage.list_sensors, True)
        sensor = next((x for x in sensors if x["device_id"] == clean_id), None)
        if sensor is None:
            raise KeyError("Sensor not found.")
        meta = self._build_sleep_meta(sensor, clean_id)

        mqtt_ready = self.mqtt_worker is not None and bool(self.connected.get("MQTT_INGESTOR"))
        if not mqtt_ready:
            http_res = await self._fetch_node_http_rssi(sensor, record_no_sensor_heartbeat=True)
            if http_res and http_res.get("reading"):
                return {
                    "status": "ok",
                    "immediate": True,
                    "device_id": clean_id,
                    "reading": http_res["reading"],
                    "source": "http_web",
                }
            if http_res and http_res.get("online"):
                ip = http_res.get("ip_address") or sensor.get("ip_address") or clean_id
                return {
                    "status": "http_online_no_mqtt",
                    "immediate": False,
                    "online": True,
                    "device_id": clean_id,
                    "ip_address": ip,
                    "message": (
                        f"{clean_id} is online at http://{ip}:80, but MQTT is disconnected so Read Now cannot stream a soil sample."
                    ),
                }
            return {
                "status": "error",
                "device_id": clean_id,
                "message": "MQTT broker is disconnected; cannot send read_now command.",
                **meta,
            }

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._reading_waiters.setdefault(clean_id, []).append(fut)
        targets = self._mqtt_target_ids(sensor, clean_id)
        req_topic = f"{_cfg.MQTT_TOPIC_PREFIX}/{clean_id}/read_now"
        try:
            any_published = False
            for t_id in targets:
                t_topic = f"{_cfg.MQTT_TOPIC_PREFIX}/{t_id}/read_now"
                t_payload = json.dumps({"device_id": t_id, "command": "read_now", "ts": int(time.time())})
                if await self.mqtt_worker.publish_message(t_topic, t_payload, retain=False):
                    any_published = True
            if not any_published:
                return {
                    "status": "error",
                    "device_id": clean_id,
                    "message": f"Failed to publish {req_topic}.",
                    **meta,
                }
            reply = await asyncio.wait_for(fut, timeout=timeout_s)
            logging.info(
                "FORCE_READING_REPLY device=%s voltage=%s pct=%s",
                clean_id,
                reply.get("voltage"),
                reply.get("moisture_pct"),
            )
            return {
                "status": "ok",
                "immediate": True,
                "device_id": clean_id,
                "reading": reply,
            }
        except asyncio.TimeoutError:
            http_res = await self._fetch_node_http_rssi(sensor, record_no_sensor_heartbeat=True)
            if http_res and http_res.get("reading"):
                return {
                    "status": "ok",
                    "immediate": True,
                    "device_id": clean_id,
                    "reading": http_res["reading"],
                    "source": "http_web",
                }
            if http_res and http_res.get("online"):
                ip = http_res.get("ip_address") or sensor.get("ip_address") or clean_id
                return {
                    "status": "http_online_no_mqtt",
                    "immediate": False,
                    "online": True,
                    "device_id": clean_id,
                    "ip_address": ip,
                    "message": (
                        f"{clean_id} is online at http://{ip}:80 (not sleeping), but did not answer MQTT {req_topic}. "
                        "Verify MQTT broker credentials in secrets.yaml and latest firmware flash."
                    ),
                }
            return {
                "status": "sleeping",
                "immediate": False,
                "device_id": clean_id,
                "message": f"No live sample returned within {timeout_s:.1f}s; node may be in deep sleep.",
                **meta,
            }
        finally:
            waiters = self._reading_waiters.get(clean_id)
            if waiters:
                if fut in waiters:
                    waiters.remove(fut)
                if not waiters:
                    self._reading_waiters.pop(clean_id, None)

    async def restart_sensor(self, device_id: str) -> dict[str, Any]:
        clean_id = str(device_id or "").strip()
        sensors = await asyncio.to_thread(self.storage.list_sensors, True)
        sensor = next((x for x in sensors if x["device_id"] == clean_id), None)
        if sensor is None:
            raise KeyError("Sensor not found.")
        meta = self._build_sleep_meta(sensor, clean_id)
        slug_dev = clean_id.replace("-", "_")
        btn_paths = (
            f"/button/{slug_dev}_restart/press",
            "/button/node_restart_btn/press",
            "/button/restart/press",
        )
        for bp in btn_paths:
            try:
                status, _headers, _raw, ip = await self.request_node_http(
                    sensor, subpath=bp, method="POST", timeout_s=2.5
                )
                if 200 <= status < 300:
                    logging.info("DEVICE_RESTART_HTTP device=%s ip=%s path=%s", clean_id, ip, bp)
                    return {
                        "status": "ok",
                        "via": "http",
                        "device_id": clean_id,
                        "ip_address": ip,
                        "message": f"Restart triggered on {clean_id} via {ip} ({bp}).",
                    }
            except Exception:
                continue

        # Fallback: non-retained MQTT restart only if the node is actively awake right now
        probe = await self.probe_sensor_online(clean_id)
        if probe["online"] and self.mqtt_worker is not None and self.connected.get("MQTT_INGESTOR"):
            sent_topics: list[str] = []
            for t_id in self._mqtt_target_ids(sensor, clean_id):
                topic = f"{_cfg.MQTT_TOPIC_PREFIX}/{t_id}/restart"
                if await self.mqtt_worker.publish_message(topic, "ON", retain=False):
                    sent_topics.append(topic)
            if sent_topics:
                logging.info("DEVICE_RESTART_MQTT device=%s topics=%s", clean_id, ",".join(sent_topics))
                return {
                    "status": "ok",
                    "via": "mqtt",
                    "device_id": clean_id,
                    "message": f"Restart command sent to {clean_id} via MQTT ({', '.join(sent_topics)}).",
                }

        return {
            "status": "sleeping",
            "device_id": clean_id,
            "message": f"Node {clean_id} did not respond (possibly in deep sleep).",
            **meta,
        }

    async def fetch_system_logs(self, device_id: str, *, live_seconds: float = 1.4) -> dict[str, Any]:
        clean_id = str(device_id or "").strip()
        sensors = await asyncio.to_thread(self.storage.list_sensors, True)
        sensor = next((x for x in sensors if x["device_id"] == clean_id), None)
        if sensor is None:
            raise KeyError("Sensor not found.")
        meta = self._build_sleep_meta(sensor, clean_id)
        cached = self.get_cached_device_logs(clean_id)
        live_lines: list[dict[str, Any]] = []
        online = False
        ip = await self.resolve_safe_node_ip(sensor)
        if ip and await self._tcp_port80_open(ip, timeout_s=1.2):
            online = True
            user, pw = await asyncio.to_thread(get_webserver_credentials)
            url = f"http://{ip}/events"
            timeout = aiohttp.ClientTimeout(total=live_seconds + 0.8, connect=1.2)
            try:
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    auth_obj = aiohttp.BasicAuth(user, pw) if (user or pw) else None
                    async with session.get(url, auth=auth_obj, allow_redirects=False) as resp:
                        if resp.status == 401:
                            www_auth = resp.headers.get("WWW-Authenticate", "")
                            digest = self._build_digest_header(www_auth, "GET", "/events", user, pw)
                            if digest:
                                async with session.get(
                                    url, headers={"Authorization": digest}, allow_redirects=False
                                ) as resp2:
                                    live_lines = await self._read_sse_log_slice(resp2, max_seconds=live_seconds)
                        elif 200 <= resp.status < 300:
                            live_lines = await self._read_sse_log_slice(resp, max_seconds=live_seconds)
            except Exception:
                pass
        return {
            "status": "ok",
            "device_id": clean_id,
            "online": online,
            "ip_address": ip,
            "keep_awake": bool(sensor.get("keep_awake")),
            "live_lines": live_lines,
            "cached_lines": cached,
            **meta,
        }

    @staticmethod
    async def _read_sse_log_slice(resp: aiohttp.ClientResponse, *, max_seconds: float = 1.4, max_lines: int = 80) -> list[dict[str, Any]]:
        lines: list[dict[str, Any]] = []
        deadline = time.monotonic() + max_seconds
        event_name = "message"
        while len(lines) < max_lines:
            rem = deadline - time.monotonic()
            if rem <= 0:
                break
            try:
                raw_line = await asyncio.wait_for(resp.content.readline(), timeout=rem)
            except asyncio.TimeoutError:
                break
            if not raw_line:
                break
            txt = raw_line.decode("utf-8", errors="replace").strip("\r\n")
            if txt.startswith("event:"):
                event_name = txt[6:].strip()
            elif txt.startswith("data:"):
                data_val = _ANSI_RE.sub("", txt[5:].strip())
                if event_name == "log" and data_val:
                    lines.append({"ts": int(time.time()), "line": data_val[:1200], "source": "esphome_live"})
                elif event_name == "state" and data_val:
                    lines.append({"ts": int(time.time()), "line": f"[STATE] {data_val[:600]}", "source": "esphome_live"})
        return lines
