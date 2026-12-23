"""Single-owner event-loop Coordinator for multi-sensor collection, analytics & watchdog.

Mirrors multiStreamRSI's MinuteCoordinator design:
- Single authoritative state owner updated cleanly by isolated async tasks.
- Dispatches batched CPU analytics to a ProcessPoolExecutor without blocking asyncio.
- Runs the StaleWatchdog check on configured sleep_minutes * multiplier + grace.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import socket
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
        self.sms_worker: Any = None
        self.mqtt_worker: Any = None
        self._rssi_waiters: dict[str, list[asyncio.Future[dict[str, Any]]]] = {}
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
                    if self.sms_worker is not None:
                        if res.get("kind") not in ("battery", "signal"):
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
            row["age_seconds"] = (now_ts - int(last_ts)) if last_ts else None
            row["last_rssi_ts"] = int(last_rssi_ts) if last_rssi_ts else None
            row["last_rssi_age_seconds"] = (now_ts - int(last_rssi_ts)) if last_rssi_ts else None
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

    async def request_sensor_rssi(self, device_id: str, timeout_s: float = 4.5) -> dict[str, Any]:
        clean_id = str(device_id or "").strip()
        sensor = await asyncio.to_thread(self.storage.get_sensor, clean_id)
        if sensor is None:
            raise KeyError("Sensor not found.")

        if self.mqtt_worker is None or not self.connected.get("MQTT_INGESTOR"):
            return {
                "status": "error",
                "immediate": False,
                "device_id": clean_id,
                "message": "MQTT broker is disconnected; cannot send Wi-Fi signal request.",
            }

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._rssi_waiters.setdefault(clean_id, []).append(fut)
        req_topic = f"{_cfg.MQTT_TOPIC_PREFIX}/{clean_id}/rssi_request"
        req_payload = json.dumps(
            {"device_id": clean_id, "command": "rssi_request", "ts": int(time.time())}
        )
        try:
            published = await self.mqtt_worker.publish_message(req_topic, req_payload, retain=False)
            if not published:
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
            sensors = await asyncio.to_thread(self.storage.list_sensors, True)
            matched = next((x for x in sensors if x["device_id"] == clean_id), None)
            sleep_m = int(sensor.get("sleep_minutes") or 30)
            return {
                "status": "timeout",
                "immediate": False,
                "device_id": clean_id,
                "sleep_minutes": sleep_m,
                "last_rssi_dbm": matched.get("last_rssi_dbm") if matched else None,
                "last_rssi_ts": matched.get("last_rssi_ts") if matched else None,
                "message": (
                    f"Request sent to {req_topic}, no reply within {timeout_s:.1f}s "
                    f"(node may be in deep sleep — will report on next wake)."
                ),
            }
        finally:
            waiters = self._rssi_waiters.get(clean_id)
            if waiters:
                if fut in waiters:
                    waiters.remove(fut)
                if not waiters:
                    self._rssi_waiters.pop(clean_id, None)
