"""Async MQTT Ingestor subscribing to uniform tumi/+/moisture JSON payloads."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import time
from typing import Optional

from lib.soilmonitor import config as _cfg
from lib.soilmonitor.storage import normalize_temperature_pair

try:
    import aiomqtt
except ImportError:  # pragma: no cover
    aiomqtt = None  # type: ignore[assignment]


class MqttIngestorWorker:
    """Subscribes to <topic_prefix>/+/(moisture|battery|signal|temperature|climate) and handles outgoing requests."""

    provider = "MQTT_INGESTOR"

    def __init__(self, coordinator):
        self.coordinator = coordinator
        self._active_client = None

    @staticmethod
    def _parse_float(raw: object) -> Optional[float]:
        if raw is None or isinstance(raw, bool):
            return None
        try:
            val = float(raw)
        except (TypeError, ValueError):
            return None
        return val if val == val else None

    @staticmethod
    def _clean_ip(raw: object) -> Optional[str]:
        if raw is None or isinstance(raw, bool):
            return None
        s = str(raw).strip()
        if not s or s.lower() in ("0.0.0.0", "unknown", "none", "null", "nan", "unavailable"):
            return None
        try:
            ip = ipaddress.ip_address(s)
            if ip.is_unspecified or ip.is_multicast:
                return None
            return str(ip)[:64]
        except ValueError:
            return None

    @staticmethod
    def _clean_node_name(raw: object) -> Optional[str]:
        if raw is None or isinstance(raw, bool):
            return None
        s = str(raw).strip()
        if not s or s.lower() in ("unknown", "none", "null", "nan", "unavailable"):
            return None
        return s[:120]

    @staticmethod
    def _clean_firmware_version(raw: object) -> Optional[str]:
        if raw is None or isinstance(raw, bool):
            return None
        s = str(raw).strip()
        if not s or s.lower() in ("unknown", "none", "null", "nan", "unavailable"):
            return None
        return s[:64]

    @classmethod
    def parse_moisture_payload(cls, topic: str, raw_text: str) -> Optional[dict]:
        """Validate & normalize tumi/<id>/(moisture|battery|signal|temperature|climate) payloads."""
        parts = [p for p in str(topic or "").split("/") if p]
        topic_dev = parts[1] if len(parts) >= 2 else ""
        topic_kind = parts[-1].lower() if parts else "moisture"

        data: object
        try:
            data = json.loads(raw_text)
        except Exception:
            if topic_kind == "battery":
                num = cls._parse_float(str(raw_text).strip())
                if num is not None and topic_dev:
                    data = {"device_id": topic_dev, "battery_pct": num}
                else:
                    return None
            elif topic_kind == "signal":
                num = cls._parse_float(str(raw_text).strip())
                if num is not None and topic_dev:
                    data = {"device_id": topic_dev, "rssi_dbm": num}
                else:
                    return None
            elif topic_kind in ("temperature", "climate"):
                num = cls._parse_float(str(raw_text).strip())
                if num is not None and topic_dev:
                    data = {"device_id": topic_dev, "temperature": num}
                else:
                    return None
            else:
                return None

        if not isinstance(data, dict):
            if topic_kind == "battery" and isinstance(data, (int, float)) and topic_dev:
                data = {"device_id": topic_dev, "battery_pct": float(data)}
            elif topic_kind == "signal" and isinstance(data, (int, float)) and topic_dev:
                data = {"device_id": topic_dev, "rssi_dbm": float(data)}
            elif topic_kind in ("temperature", "climate") and isinstance(data, (int, float)) and topic_dev:
                data = {"device_id": topic_dev, "temperature": float(data)}
            else:
                return None

        device_id = str(data.get("device_id") or data.get("node_id") or topic_dev).strip()
        if not device_id:
            return None

        raw_rssi = (
            data.get("rssi_dbm")
            if data.get("rssi_dbm") is not None
            else data.get("rssi")
            if data.get("rssi") is not None
            else data.get("wifi_rssi")
            if data.get("wifi_rssi") is not None
            else data.get("signal_dbm")
        )
        try:
            rssi_dbm = int(round(float(raw_rssi))) if raw_rssi is not None else None
        except (TypeError, ValueError):
            rssi_dbm = None

        raw_ts = data.get("ts")
        try:
            ts = int(float(raw_ts)) if raw_ts is not None and int(float(raw_ts)) > 1_600_000_000 else int(time.time())
        except (TypeError, ValueError):
            ts = int(time.time())

        raw_bat_pct = (
            data.get("battery_pct")
            if data.get("battery_pct") is not None
            else data.get("battery")
            if data.get("battery") is not None
            else data.get("battery_percent")
            if data.get("battery_percent") is not None
            else data.get("batt_pct")
            if data.get("batt_pct") is not None
            else data.get("soc")
        )
        bat_pct = cls._parse_float(raw_bat_pct)
        if bat_pct is None and topic_kind == "battery":
            bat_pct = cls._parse_float(data.get("pct") if data.get("pct") is not None else data.get("percentage"))
        if bat_pct is not None:
            bat_pct = round(max(0.0, min(100.0, bat_pct)), 1)

        raw_bat_v = (
            data.get("battery_v")
            if data.get("battery_v") is not None
            else data.get("vbat")
            if data.get("vbat") is not None
            else data.get("battery_voltage")
        )
        if raw_bat_v is None and topic_kind == "battery":
            raw_bat_v = data.get("voltage")
        bat_v = cls._parse_float(raw_bat_v)
        if bat_v is not None:
            bat_v = round(bat_v, 4)

        ip_address = None
        for ip_key in ("ip_address", "ip", "local_ip", "ipv4", "wifi_ip"):
            ip_address = cls._clean_ip(data.get(ip_key))
            if ip_address:
                break

        node_name = None
        for nn_key in ("node_name", "hostname", "host_name", "host", "device_name", "esphome_name"):
            node_name = cls._clean_node_name(data.get(nn_key))
            if node_name:
                break

        firmware_version = None
        for fw_key in ("firmware_version", "fw_version", "fw", "sw_version", "version"):
            firmware_version = cls._clean_firmware_version(data.get(fw_key))
            if firmware_version:
                break

        raw_temp_f = None
        for tf_key in ("temp_f", "temperature_f", "aht20_temperature_f", "board_temp_f"):
            val = cls._parse_float(data.get(tf_key))
            if val is not None:
                raw_temp_f = val
                break

        raw_temp_c = None
        for tc_key in ("temp_c", "temperature_c", "aht20_temperature_c", "board_temp_c"):
            val = cls._parse_float(data.get(tc_key))
            if val is not None:
                raw_temp_c = val
                break

        if raw_temp_f is None and raw_temp_c is None:
            generic_t = cls._parse_float(
                data.get("temperature") if data.get("temperature") is not None else data.get("temp")
            )
            if generic_t is not None:
                t_unit = str(data.get("temp_unit") or data.get("unit_of_measurement") or data.get("unit") or "").strip().lower()
                if "c" in t_unit and "f" not in t_unit:
                    raw_temp_c = generic_t
                elif "f" in t_unit:
                    raw_temp_f = generic_t
                elif topic_kind in ("temperature", "climate") and generic_t <= 45.0:
                    raw_temp_c = generic_t
                else:
                    raw_temp_f = generic_t

        temp_f, temp_c = normalize_temperature_pair(raw_temp_f, raw_temp_c)

        if topic_kind == "signal":
            if rssi_dbm is None and ip_address is None and node_name is None and firmware_version is None:
                return None
            return {
                "kind": "signal",
                "device_id": device_id,
                "chip": str(data.get("chip") or "XIAO ESP32-S3").strip(),
                "rssi_dbm": rssi_dbm,
                "ip_address": ip_address,
                "node_name": node_name,
                "firmware_version": firmware_version,
                "source": str(data.get("source") or "mqtt_signal").strip(),
                "ts": ts,
                "topic": topic,
                "raw_payload": raw_text,
            }

        if topic_kind == "battery":
            if bat_pct is None and bat_v is None and ip_address is None and node_name is None and firmware_version is None:
                return None
            return {
                "kind": "battery",
                "device_id": device_id,
                "chip": str(data.get("chip") or "XIAO ESP32-S3").strip(),
                "battery_pct": bat_pct,
                "battery_v": bat_v,
                "ip_address": ip_address,
                "node_name": node_name,
                "firmware_version": firmware_version,
                "source": str(data.get("source") or "mqtt_battery").strip(),
                "rssi_dbm": rssi_dbm,
                "ts": ts,
                "topic": topic,
                "raw_payload": raw_text,
            }

        if topic_kind in ("temperature", "climate"):
            if temp_f is None and ip_address is None and node_name is None and firmware_version is None and rssi_dbm is None:
                return None
            return {
                "kind": "temperature",
                "device_id": device_id,
                "chip": str(data.get("chip") or "XIAO ESP32-S3").strip(),
                "temp_f": temp_f,
                "temp_c": temp_c,
                "ip_address": ip_address,
                "node_name": node_name,
                "firmware_version": firmware_version,
                "source": str(data.get("source") or f"mqtt_{topic_kind}").strip(),
                "rssi_dbm": rssi_dbm,
                "ts": ts,
                "topic": topic,
                "raw_payload": raw_text,
            }

        raw_v = data.get("voltage") if data.get("voltage") is not None else data.get("voltage_v")
        voltage = cls._parse_float(raw_v)
        if voltage is not None:
            voltage = round(voltage, 4)

        raw_sp = data.get("sensor_present")
        sensor_present: Optional[bool] = None
        if isinstance(raw_sp, bool):
            sensor_present = raw_sp
        elif isinstance(raw_sp, (int, float)):
            sensor_present = bool(raw_sp)
        elif isinstance(raw_sp, str) and raw_sp.strip():
            low_sp = raw_sp.strip().lower()
            if low_sp in ("false", "0", "no", "none", "absent"):
                sensor_present = False
            elif low_sp in ("true", "1", "yes", "present"):
                sensor_present = True

        return {
            "kind": "moisture",
            "device_id": device_id,
            "chip": str(data.get("chip") or "XIAO ESP32-S3").strip(),
            "voltage": voltage,
            "level": str(data.get("level") or "unknown").strip().lower(),
            "sensor_present": sensor_present,
            "diag_reason": str(data.get("diag_reason") or "").strip()[:160],
            "ip_address": ip_address,
            "node_name": node_name,
            "firmware_version": firmware_version,
            "source": str(data.get("source") or "mqtt").strip(),
            "rssi_dbm": rssi_dbm,
            "battery_pct": bat_pct,
            "battery_v": bat_v,
            "temp_f": temp_f,
            "temp_c": temp_c,
            "ts": ts,
            "topic": topic,
            "raw_payload": raw_text,
        }

    async def publish_message(self, topic: str, payload: str, retain: bool = False) -> bool:
        client = self._active_client
        if client is None or not _cfg.MQTT_ENABLED:
            return False
        try:
            await asyncio.wait_for(
                client.publish(topic, payload=payload, qos=0, retain=retain),
                timeout=3.0,
            )
            return True
        except Exception as exc:
            logging.warning("MQTT_PUBLISH_ERROR topic=%s detail=%s", topic, exc)
            return False

    async def run(self) -> None:
        if not _cfg.MQTT_ENABLED:
            self.coordinator.set_connected(self.provider, False, "Disabled in parms.ini")
            await asyncio.Event().wait()
            return

        if aiomqtt is None:
            self.coordinator.set_connected(self.provider, False, "aiomqtt package missing")
            await asyncio.Event().wait()
            return

        moisture_filter = f"{_cfg.MQTT_TOPIC_PREFIX}/+/moisture"
        battery_filter = f"{_cfg.MQTT_TOPIC_PREFIX}/+/battery"
        signal_filter = f"{_cfg.MQTT_TOPIC_PREFIX}/+/signal"
        temperature_filter = f"{_cfg.MQTT_TOPIC_PREFIX}/+/temperature"
        climate_filter = f"{_cfg.MQTT_TOPIC_PREFIX}/+/climate"
        debug_filter = f"{_cfg.MQTT_TOPIC_PREFIX}/+/debug"
        status_filter = f"{_cfg.MQTT_TOPIC_PREFIX}/+/status"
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
                    self._active_client = client
                    try:
                        await client.subscribe(
                            [
                                (moisture_filter, 0),
                                (battery_filter, 0),
                                (signal_filter, 0),
                                (temperature_filter, 0),
                                (climate_filter, 0),
                                (debug_filter, 0),
                                (status_filter, 0),
                            ]
                        )
                        self.coordinator.set_connected(self.provider, True)
                        backoff = 2.0
                        logging.info(
                            "MQTT_SUBSCRIBED host=%s port=%d topics=%s,%s,%s,%s,%s,%s",
                            _cfg.MQTT_HOST,
                            _cfg.MQTT_PORT,
                            moisture_filter,
                            battery_filter,
                            signal_filter,
                            temperature_filter,
                            climate_filter,
                            debug_filter,
                        )

                        async for message in client.messages:
                            try:
                                topic_str = str(message.topic)
                                parts = [p for p in topic_str.split("/") if p]
                                topic_dev = parts[1] if len(parts) >= 2 else ""
                                topic_kind = parts[-1].lower() if parts else ""
                                payload_str = message.payload.decode("utf-8", errors="replace")
                                if topic_kind == "debug":
                                    if topic_dev:
                                        target_dev = await self.coordinator.resolve_mqtt_device_id(topic_dev)
                                        self.coordinator.record_device_debug_log(target_dev, payload_str)
                                    continue
                                if topic_kind == "status":
                                    if topic_dev:
                                        target_dev = await self.coordinator.resolve_mqtt_device_id(topic_dev)
                                        self.coordinator.notify_device_activity(
                                            target_dev,
                                            kind="status",
                                            meta={"status": payload_str[:120]},
                                        )
                                    continue
                                parsed = self.parse_moisture_payload(topic_str, payload_str)
                                if parsed is not None:
                                    await self.coordinator.enqueue_mqtt_reading(parsed)
                            except Exception as exc:
                                logging.warning("MQTT_MESSAGE_PARSE_ERROR topic=%s detail=%s", message.topic, exc)
                    finally:
                        self._active_client = None
            except asyncio.CancelledError:
                self._active_client = None
                raise
            except Exception as exc:
                self._active_client = None
                self.coordinator.set_connected(
                    self.provider,
                    False,
                    f"{_cfg.MQTT_USER or 'anon'}@{_cfg.MQTT_HOST}:{_cfg.MQTT_PORT} — {exc}",
                )
                logging.warning(
                    "MQTT_RECONNECTING host=%s user=%s backoff_s=%.1f detail=%s",
                    _cfg.MQTT_HOST,
                    _cfg.MQTT_USER,
                    backoff,
                    exc,
                )
                await asyncio.sleep(backoff)
                backoff = min(float(_cfg.MQTT_RECONNECT_MAX_SECONDS), backoff * 1.75)
